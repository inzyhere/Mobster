import hashlib
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock

from backend.mobster.video_thumbnail import download_bounded, poster_key, resolve_poster


class VideoPosterTests(unittest.TestCase):
    def test_key_is_derived_from_verified_identity(self):
        cid = str(uuid.uuid4())
        self.assertEqual(poster_key(cid,"a"*64),
                         "private/mobster/video-posters/"+cid+"/"+"a"*64)
        with self.assertRaises(ValueError):
            poster_key(cid,"../foreign")

    def test_download_requires_exact_bytes_and_hash(self):
        storage = Mock()
        body = Mock()
        body.iter_chunks.return_value = [b"abc",b"def"]
        storage.client.get_object.return_value = {"Body":body,"ContentLength":6}
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)/"source"
            download_bounded(storage,"key",dest,6,hashlib.sha256(b"abcdef").hexdigest())
            self.assertEqual(dest.read_bytes(),b"abcdef")
            with self.assertRaises(ValueError):
                download_bounded(storage,"key",dest,6,"a"*64)
            body.iter_chunks.return_value = [b"1234567"]
            with self.assertRaises(ValueError):
                download_bounded(storage,"key",dest,6,"a"*64)
        body.close.assert_called()

    def test_changed_poster_not_granted(self):
        from unittest.mock import MagicMock
        db, storage = MagicMock(), Mock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value = ("a"*64,"recorded")
        storage.get_object_version.return_value = "changed"
        self.assertIsNone(resolve_poster(db,storage,str(uuid.uuid4()),"b"*64,300))
        storage.create_media_url.assert_not_called()
