import unittest
from unittest.mock import patch

from mobster.neon_object_storage import NeonObjectStorage
from mobster.optional_storage import optional_upload_storage


class OptionalStorageTests(unittest.TestCase):
    def test_partial_configuration_does_not_disable_api(self):
        with patch.dict("os.environ", {"MOBSTER_STORAGE_BUCKET": "private"}, clear=True):
            with self.assertRaises(RuntimeError):
                NeonObjectStorage.from_environment()
            with self.assertLogs("mobster.optional_storage", level="ERROR"):
                self.assertIsNone(optional_upload_storage())

    def test_unconfigured_storage_stays_disabled(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(optional_upload_storage())

    def test_configured_provider_is_preserved(self):
        with patch.object(NeonObjectStorage, "from_environment") as factory:
            self.assertIs(optional_upload_storage(), factory.return_value)

    def test_invalid_provider_initialization_is_isolated(self):
        with patch.object(NeonObjectStorage, "from_environment", side_effect=ValueError("invalid")):
            with self.assertLogs("mobster.optional_storage", level="ERROR"):
                self.assertIsNone(optional_upload_storage())

    def test_unexpected_programming_error_is_not_hidden(self):
        with patch.object(NeonObjectStorage, "from_environment", side_effect=TypeError("bug")):
            with self.assertRaises(TypeError):
                optional_upload_storage()
