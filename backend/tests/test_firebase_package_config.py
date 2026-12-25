import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "prepare_firebase", Path(__file__).resolve().parents[2] / "scripts/prepare-firebase-config.py"
)
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


class FirebasePackageConfigTests(unittest.TestCase):
    def test_old_client_cannot_be_relabelled(self):
        legacy = {"client": [{"client_info": {"android_client_info": {
            "package_name": "com.inzyhere.universalvideoextractor"}}}]}
        with self.assertRaises(SystemExit):
            prepare.client(legacy)

    def test_new_template_requires_exact_registered_app_id(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "google-services.json"
            with patch.object(prepare, "ROOT", root), patch.object(prepare, "TARGET", target), patch.dict(
                os.environ, {prepare.NAME: "AIza" + "0" * 35}, clear=True
            ):
                with self.assertRaises(SystemExit):
                    prepare.main()
                self.assertFalse(target.exists())

    def test_registered_new_app_id_written_and_old_template_not_reused(self):
        app_id = "1:481768527782:android:" + "1" * 22
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "google-services.json"
            with patch.object(prepare, "ROOT", root), patch.object(prepare, "TARGET", target), patch.dict(
                os.environ, {prepare.NAME: "AIza" + "0" * 35, prepare.APP_ID: app_id}, clear=True
            ):
                prepare.main()
                data = json.loads(target.read_text())
                client = prepare.client(data)
                self.assertEqual(client["client_info"]["mobilesdk_app_id"], app_id)
                self.assertEqual(client["client_info"]["android_client_info"]["package_name"], "online.mobster")
                prepare.main()
