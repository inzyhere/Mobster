"""Gunicorn lifecycle, without production databases or provider traffic."""
import importlib.util
import logging
from pathlib import Path
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.mobster.video_demand import Discovery


def load_config():
    path = Path(__file__).resolve().parents[1] / "gunicorn.conf.py"
    spec = importlib.util.spec_from_file_location("worker_config_test", path)
    config = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(config)
    return config


class LifecycleTests(unittest.TestCase):
    def test_disabled_gateway_does_not_start_and_enabled_boot_resumes(self):
        config = load_config()
        service = Mock()
        module = SimpleNamespace(search_api=SimpleNamespace(enabled=False),
                                 discovery=service)
        worker = SimpleNamespace(log=Mock())
        with patch.dict(sys.modules, {"wsgi": module}):
            config.post_worker_init(worker)
            service.start.assert_not_called()
            module.search_api.enabled = True
            config.post_worker_init(worker)
            service.start.assert_called_once_with()
            config.worker_exit(None, worker)
            service.request_stop.assert_called_once_with()

    def test_startup_failure_does_not_break_serving_or_log_sensitive_exception(self):
        config = load_config()
        service = Mock()
        service.start.side_effect = RuntimeError("secret")
        module = SimpleNamespace(search_api=SimpleNamespace(enabled=True),
                                 discovery=service)
        worker = SimpleNamespace(log=Mock())
        with patch.dict(sys.modules, {"wsgi": module}):
            config.post_worker_init(worker)
        worker.log.warning.assert_called_once_with(
            "Video maintenance startup deferred=%s", "RuntimeError")
        self.assertNotIn("secret", repr(worker.log.mock_calls))

    def test_stop_is_idempotent_and_prevents_lazy_restart(self):
        service = Discovery(None, b'x'*32, [])
        try:
            pending = service._watch_change
            service.request_stop()
            service.request_stop()
            service.start()
            self.assertTrue(service.stopping.is_set())
            self.assertTrue(service.wake.is_set())
            self.assertTrue(pending.done())
            self.assertIsNone(service.worker)
        finally:
            service.close()

    def test_stop_unblocks_dispatcher_when_all_three_watch_slots_busy(self):
        service = Discovery(None, b'x'*32, [])
        permits = threading.Event()
        started = threading.Event()
        lock = threading.Lock()
        arrivals = []
        def blocked(*args, **kwargs):
            with lock:
                arrivals.append(1)
                if len(arrivals) == 3:
                    started.set()
            permits.wait(10)
            return False
        try:
            with patch.object(service, 'scan'), patch(
                    'backend.mobster.video_demand.run_one', side_effect=blocked):
                service.start()
                self.assertTrue(started.wait(3))
                service.request_stop()
                service.worker.join(2)
                self.assertFalse(service.worker.is_alive())
                self.assertEqual(len(arrivals), 3)
        finally:
            permits.set()
            service.close()


if __name__ == "__main__":
    unittest.main()
