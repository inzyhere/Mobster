import unittest
from types import SimpleNamespace

from mobster.scanner_resources import (
    MIN_RAM_BYTES, MIN_DISK_BYTES, scanner_resources_ready,
)


class ScannerResourceTests(unittest.TestCase):
    def ready(self, ram, disk):
        return scanner_resources_ready(memory_reader=lambda: ram,
            disk_reader=lambda _: SimpleNamespace(free=disk))

    def test_render_free_memory_rejected(self):
        self.assertFalse(self.ready(512*1024**2, MIN_DISK_BYTES))

    def test_unknown_memory_rejected(self):
        self.assertFalse(self.ready(None, MIN_DISK_BYTES))

    def test_insufficient_scratch_rejected(self):
        self.assertFalse(self.ready(MIN_RAM_BYTES, MIN_DISK_BYTES-1))

    def test_resource_floor_passes(self):
        self.assertTrue(self.ready(MIN_RAM_BYTES, MIN_DISK_BYTES))

    def test_disk_probe_failure_rejected(self):
        def fail(_):
            raise OSError("unavailable")
        self.assertFalse(scanner_resources_ready(memory_reader=lambda: MIN_RAM_BYTES,
            disk_reader=fail))
