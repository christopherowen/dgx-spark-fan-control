# SPDX-License-Identifier: GPL-2.0-only
"""Failure-path checks without touching the host's thermal interfaces."""

import errno
import math
import re
from threading import Event
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_fan_control_contract import CONTROL, ROOT


class UserlandFailureTests(unittest.TestCase):
    def test_invalid_temperatures_are_rejected(self):
        for temperature in (0, -1, math.nan, math.inf, -math.inf):
            with self.subTest(temperature=temperature):
                with self.assertRaises(ValueError):
                    CONTROL.curve_state(temperature)

    def test_missing_and_duplicate_devices_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(RuntimeError):
                CONTROL.find_cooling_device(root)
            for index in range(2):
                device = root / f"cooling_device{index}"
                device.mkdir()
                (device / "type").write_text(CONTROL.COOLING_DEVICE_TYPE)
            with self.assertRaises(RuntimeError):
                CONTROL.find_cooling_device(root)

    def test_bad_sensor_values_do_not_hide_valid_hottest_sensor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index, value in enumerate(("bad", "0", "200001", "61000", "72000")):
                zone = root / f"thermal_zone{index}"
                zone.mkdir()
                (zone / "temp").write_text(value)
            self.assertEqual(CONTROL.read_hottest_temperature_c(root), 72)
            for path in root.glob("thermal_zone*/temp"):
                path.write_text("bad")
            with self.assertRaises(RuntimeError):
                CONTROL.read_hottest_temperature_c(root)

    def test_write_detects_readback_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            device = Path(directory)
            with patch.object(CONTROL, "read_state", return_value=0):
                with self.assertRaisesRegex(RuntimeError, "readback mismatch"):
                    CONTROL.write_state(device, 3)

    def test_sensor_loss_requests_maximum_then_signal_restores_automatic(self):
        # Deliver a real daemon stop callback at its first sleep boundary.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            device = root / "cooling_device0"
            device.mkdir()
            for name, value in (("type", CONTROL.COOLING_DEVICE_TYPE),
                                ("cur_state", "0"), ("max_state", "12")):
                (device / name).write_text(value)
            handlers = {}
            observed = []
            stop = Event()

            def register(signum, callback):
                handlers[signum] = callback

            def interrupt_sleep(seconds):
                observed.append(CONTROL.read_state(device))
                handlers[CONTROL.signal.SIGTERM](CONTROL.signal.SIGTERM, None)

            with patch.object(CONTROL.signal, "signal", side_effect=register), \
                 patch.object(CONTROL, "Event", return_value=stop), \
                 patch.object(stop, "wait", side_effect=interrupt_sleep), \
                 self.assertLogs(CONTROL.LOG, level="ERROR"):
                self.assertEqual(CONTROL.run_daemon(root, 2), 0)
            self.assertEqual(observed, [12])
            self.assertEqual(CONTROL.read_state(device), 0)

    def test_transient_read_failure_recovers_without_exiting(self):
        stop = Event()
        states = iter((OSError(errno.EBUSY, "busy"), 0))
        waits = []

        def read(device):
            result = next(states)
            if isinstance(result, Exception):
                raise result
            return result

        def wait(delay):
            waits.append(delay)
            if len(waits) == 2:
                stop.set()

        with patch.object(CONTROL, "find_cooling_device"), \
             patch.object(CONTROL, "Event", return_value=stop), \
             patch.object(CONTROL.signal, "signal"), \
             patch.object(CONTROL, "read_state", side_effect=read), \
             patch.object(CONTROL, "read_hottest_temperature_c", return_value=70), \
             patch.object(CONTROL, "write_state") as write, \
             patch.object(stop, "wait", side_effect=wait), \
             self.assertLogs(CONTROL.LOG, level="INFO") as logs:
            self.assertEqual(CONTROL.run_daemon(Path("unused"), 2), 0)
        self.assertEqual([call.args[1] for call in write.call_args_list], [2, 0])
        self.assertTrue(any("recovered" in line for line in logs.output))

    def test_persistent_failure_stops_and_preserves_original_error(self):
        stop = Event()
        clock = [100.0]
        original = OSError(errno.ETIMEDOUT, "initial timeout")

        def read(device):
            clock[0] += 1.0  # About what the driver polls before it reports a hang.
            raise original

        def wait(delay):
            clock[0] += delay

        with patch.object(CONTROL, "find_cooling_device"), \
             patch.object(CONTROL.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(CONTROL, "Event", return_value=stop), \
             patch.object(CONTROL.signal, "signal"), \
             patch.object(CONTROL, "read_state", side_effect=read) as reads, \
             patch.object(CONTROL, "write_state", side_effect=OSError(errno.EBUSY, "cleanup busy")), \
             patch.object(stop, "wait", side_effect=wait) as waits, \
             self.assertLogs(CONTROL.LOG, level="WARNING") as logs:
            with self.assertRaises(OSError) as raised:
                CONTROL.run_daemon(Path("unused"), 2)
        self.assertIs(raised.exception, original)
        self.assertEqual([call.args[0] for call in waits.call_args_list], [2] + [4] * 20)
        self.assertEqual(reads.call_count, 22)
        self.assertLess(clock[0] - 100.0, CONTROL.TRANSPORT_FAILURE_SECONDS + 6)
        self.assertTrue(any("initial timeout" in line for line in logs.output))
        self.assertTrue(any("cleanup busy" in line for line in logs.output))

    def test_hang_inside_the_drivers_cooldown_is_waited_out(self):
        # The driver recovered, hung again, and refuses to recover until its cooldown
        # has passed. The first read after that succeeds.
        source = (ROOT / "kernel/dgx_ec_fan_control.c").read_text()
        cooldown = int(re.search(
            r"#define DGX_EC_RECOVERY_COOLDOWN_MS\s+(\d+)U", source
        ).group(1)) / 1000
        self.assertGreater(CONTROL.TRANSPORT_FAILURE_SECONDS, 3 * cooldown)
        # Before zero: a second and a third pause follow before a read gets through.
        for since_recovery in (-2 * cooldown, -cooldown, 0.0, 10.0, 29.9):
            with self.subTest(since_recovery=since_recovery):
                stop = Event()
                clock = [since_recovery]
                recovered = []

                def read(device):
                    clock[0] += 1.1
                    if clock[0] < cooldown + 1.1:
                        raise OSError(errno.ETIMEDOUT, "timeout")
                    recovered.append(clock[0])
                    return 5

                def wait(delay):
                    clock[0] += delay
                    if recovered:
                        stop.set()

                with patch.object(CONTROL, "find_cooling_device"), \
                     patch.object(CONTROL.time, "monotonic", side_effect=lambda: clock[0]), \
                     patch.object(CONTROL, "Event", return_value=stop), \
                     patch.object(CONTROL.signal, "signal"), \
                     patch.object(CONTROL, "read_state", side_effect=read), \
                     patch.object(CONTROL, "read_hottest_temperature_c", return_value=70), \
                     patch.object(CONTROL, "write_state") as write, \
                     patch.object(stop, "wait", side_effect=wait), \
                     self.assertLogs(CONTROL.LOG, level="INFO") as logs:
                    self.assertEqual(CONTROL.run_daemon(Path("unused"), 2), 0)
                self.assertEqual([call.args[1] for call in write.call_args_list], [7, 0])
                self.assertLess(recovered[0] - cooldown, 7)
                self.assertTrue(any("recovered after" in line for line in logs.output))

    def test_each_failure_streak_gets_the_full_time(self):
        stop = Event()
        clock = [0.0]
        reads = []

        def read(device):
            reads.append(clock[0])
            clock[0] += 1.1
            if len(reads) in (15, 30):
                return 0
            raise OSError(errno.ETIMEDOUT, "timeout")

        def wait(delay):
            clock[0] += delay
            if len(reads) == 30:
                stop.set()

        with patch.object(CONTROL, "find_cooling_device"), \
             patch.object(CONTROL.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(CONTROL, "Event", return_value=stop), \
             patch.object(CONTROL.signal, "signal"), \
             patch.object(CONTROL, "read_state", side_effect=read), \
             patch.object(CONTROL, "read_hottest_temperature_c", return_value=40), \
             patch.object(CONTROL, "write_state"), \
             patch.object(stop, "wait", side_effect=wait), \
             self.assertLogs(CONTROL.LOG, level="INFO"):
            self.assertEqual(CONTROL.run_daemon(Path("unused"), 2), 0)
        self.assertGreater(clock[0], CONTROL.TRANSPORT_FAILURE_SECONDS)

    def test_foreign_floor_is_not_retried(self):
        stop = Event()
        with patch.object(CONTROL, "find_cooling_device"), \
             patch.object(CONTROL, "Event", return_value=stop), \
             patch.object(CONTROL.signal, "signal"), \
             patch.object(CONTROL, "read_state", side_effect=OSError(errno.ESTALE, "foreign floor")) as read, \
             patch.object(CONTROL, "write_state"), \
             patch.object(stop, "wait") as wait, \
             self.assertLogs(CONTROL.LOG, level="ERROR"):
            with self.assertRaises(OSError):
                CONTROL.run_daemon(Path("unused"), 2)
        self.assertEqual(read.call_count, 1)
        wait.assert_not_called()

    def test_state_is_resynchronized_after_kernel_restores_automatic(self):
        stop = Event()
        actual = [12]
        observations = []
        writes = []

        def write(device, state):
            writes.append(state)
            actual[0] = state

        def wait(delay):
            observations.append(actual[0])
            if len(observations) == 1:
                actual[0] = 0
            else:
                stop.set()

        with patch.object(CONTROL, "find_cooling_device"), \
             patch.object(CONTROL, "Event", return_value=stop), \
             patch.object(CONTROL.signal, "signal"), \
             patch.object(CONTROL, "read_state", side_effect=lambda device: actual[0]), \
             patch.object(CONTROL, "read_hottest_temperature_c", return_value=70), \
             patch.object(CONTROL, "write_state", side_effect=write), \
             patch.object(stop, "wait", side_effect=wait):
            self.assertEqual(CONTROL.run_daemon(Path("unused"), 2), 0)
        self.assertEqual(observations, [12, 2])
        self.assertEqual(writes, [2, 0])

    def test_stop_interrupts_backoff_and_cleans_up(self):
        stop = Event()
        handlers = {}
        def register(sig, callback):
            handlers[sig] = callback
        with patch.object(CONTROL, "find_cooling_device"), \
             patch.object(CONTROL, "Event", return_value=stop), \
             patch.object(CONTROL.signal, "signal", side_effect=register), \
             patch.object(CONTROL, "read_state", side_effect=OSError(errno.EBUSY, "busy")) as read, \
             patch.object(CONTROL, "write_state") as write, \
             patch.object(stop, "wait", side_effect=lambda delay: handlers[CONTROL.signal.SIGTERM](0, None)), \
             self.assertLogs(CONTROL.LOG, level="WARNING"):
            self.assertEqual(CONTROL.run_daemon(Path("unused"), 2), 0)
        self.assertEqual(read.call_count, 1)
        self.assertEqual(write.call_args.args[1], 0)

    def test_expected_daemon_error_uses_nonrestart_exit_status(self):
        with patch.object(CONTROL, "run_daemon", side_effect=OSError(errno.ETIMEDOUT, "timeout")), \
             self.assertLogs(CONTROL.LOG, level="ERROR"):
            self.assertEqual(CONTROL.main(["daemon"]), 69)


if __name__ == "__main__":
    unittest.main()
