import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from mobster.dependency_circuit import DependencyCircuit, CircuitUnavailable
from mobster import comment_gifs


class ProviderFailure(Exception):
    pass


def fail():
    raise ProviderFailure("unavailable")


class CircuitTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.circuit = DependencyCircuit(threshold=2, cooldown=30, max_inflight=2,
                                         clock=lambda: self.now)

    def call(self, operation):
        return self.circuit.call(operation, failure=ProviderFailure)

    def test_open_half_open_recovery_and_failed_probe(self):
        for _ in range(2):
            with self.assertRaises(ProviderFailure):
                self.call(fail)
        with self.assertRaises(CircuitUnavailable):
            self.call(lambda: self.fail("open circuit dispatched"))
        self.now = 30
        with self.assertRaises(ProviderFailure):
            self.call(fail)
        self.now = 59
        with self.assertRaises(CircuitUnavailable):
            self.call(lambda: None)
        self.now = 60
        self.assertEqual(self.call(lambda: 42), 42)
        self.assertEqual(self.call(lambda: 43), 43)

    def test_success_resets_and_unexpected_error_does_not_trip(self):
        with self.assertRaises(ProviderFailure):
            self.call(fail)
        self.call(lambda: {})
        with self.assertRaises(ValueError):
            self.call(lambda: int("not a number"))
        with self.assertRaises(ProviderFailure):
            self.call(fail)
        self.assertEqual(self.call(lambda: 42), 42)

    def test_concurrency_and_late_completion_fence(self):
        entered, release = threading.Event(), threading.Event()
        def old():
            entered.set()
            if not release.wait(3):
                raise AssertionError("test release")
            return 1
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.call, old)
            try:
                self.assertTrue(entered.wait(3))
                for _ in range(2):
                    with self.assertRaises(ProviderFailure):
                        self.call(fail)
                self.now = 30
                def probe():
                    with self.assertRaises(CircuitUnavailable):
                        self.call(lambda: self.fail("duplicate probe"))
                    return 2
                self.assertEqual(self.call(probe), 2)
                # New-generation failure followed by old-generation success
                # must not reset the failure streak.
                with self.assertRaises(ProviderFailure):
                    self.call(fail)
            finally:
                release.set()
            self.assertEqual(future.result(timeout=3), 1)
        with self.assertRaises(ProviderFailure):
            self.call(fail)
        with self.assertRaises(CircuitUnavailable):
            self.call(lambda: None)

    def test_busy_limit_and_half_open_single_probe(self):
        entered, release = threading.Event(), threading.Event()
        circuit = DependencyCircuit(threshold=1, cooldown=30, max_inflight=1, clock=lambda: self.now)
        with ThreadPoolExecutor(max_workers=1) as pool:
            def slow():
                entered.set()
                if not release.wait(3):
                    raise AssertionError("test release")
                return 1
            future = pool.submit(circuit.call, slow, failure=ProviderFailure)
            try:
                self.assertTrue(entered.wait(3))
                with self.assertRaises(CircuitUnavailable):
                    circuit.call(lambda: self.fail("busy call dispatched"), failure=ProviderFailure)
            finally:
                release.set()
            self.assertEqual(future.result(timeout=3), 1)

    def test_half_open_probe_is_unique_even_with_spare_slots(self):
        circuit = DependencyCircuit(threshold=1, cooldown=30, max_inflight=4, clock=lambda: self.now)
        with self.assertRaises(ProviderFailure):
            circuit.call(fail, failure=ProviderFailure)
        self.now = 30
        def probe():
            with self.assertRaises(CircuitUnavailable):
                circuit.call(lambda: self.fail("second probe admitted"), failure=ProviderFailure)
            return 1
        self.assertEqual(circuit.call(probe, failure=ProviderFailure), 1)
        self.assertEqual(circuit.call(lambda: 2, failure=ProviderFailure), 2)

    @patch.dict("os.environ", {"MOBSTER_GIFS_SO_KEY": "test", "MOBSTER_GIFS_SO_CIRCUIT_ENABLED": "1"}, clear=True)
    def test_adapter_only_optional_provider_and_existing_error_contract(self):
        circuit = DependencyCircuit(threshold=1, clock=lambda: self.now)
        with patch.object(comment_gifs, "_gifs_so_circuit", circuit), patch.object(
            comment_gifs, "_read", side_effect=comment_gifs.GifProviderUnavailable("provider error")
        ) as read:
            for _ in range(2):
                with self.assertRaises(comment_gifs.GifProviderUnavailable):
                    comment_gifs.search("gifs_so", "clap")
            read.assert_called_once()
            with self.assertRaises(comment_gifs.GifProviderUnavailable):
                comment_gifs.search("klipy", "clap")
            read.assert_called_once()

    @patch.dict("os.environ", {"MOBSTER_GIFS_SO_KEY": "test"}, clear=True)
    def test_default_off_and_missing_item_not_failure(self):
        with patch.object(comment_gifs, "_read", return_value={}) as read:
            self.assertIsNone(comment_gifs.lookup("gifs_so", "missing"))
            self.assertIsNone(comment_gifs.lookup("gifs_so", "missing"))
            self.assertEqual(read.call_count, 2)
        with patch.object(comment_gifs, "_read", return_value={}) as read, patch.dict(
            "os.environ", {"MOBSTER_GIFS_SO_CIRCUIT_ENABLED": "1"}
        ), patch.object(comment_gifs, "_gifs_so_circuit", DependencyCircuit(threshold=1)):
            self.assertIsNone(comment_gifs.lookup("gifs_so", "missing"))
            self.assertIsNone(comment_gifs.lookup("gifs_so", "missing"))
            self.assertEqual(read.call_count, 2)
