import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from bench_client import (FIRMWARE, Cancelled, SerialLink, default_profiles, encoder_command, load_profiles,
                          parse_packet, read_recording, save_profiles, settings_command, validate_profile)


class SimulatedSerial:
    def __init__(self, firmware=FIRMWARE):
        self.firmware = firmware
        self.axis = ""
        self.buffer = bytearray(b"fin de trame\n")
        self.condition = threading.Condition()
        self.writes = []
        self.streaming = True
        self.withhold = None
        self.ticks = 0
        self.last_sample = 0
        self.needs_line_break = True

    @property
    def in_waiting(self):
        with self.condition:
            return len(self.buffer)

    def read(self, size):
        with self.condition:
            if not self.buffer:
                self.condition.wait(.02)
                if self.streaming and time.monotonic() - self.last_sample >= .1:
                    self.buffer.extend(json.dumps(self.sample()).encode("ascii") + b"\n")
            data = self.buffer[:size]
            del self.buffer[:size]
            return data

    def sample(self):
        self.last_sample = time.monotonic()
        self.ticks += 100
        axis = {"position_deg": None, "velocity_deg_s": None, "pwm_percent": 0,
                "counts": 0, "valid": False, "observed": False, "zeroed": False, "configured": False}
        return {"type": "sample", "firmware": self.firmware, "t_ms": self.ticks,
                "state": "disarmed", "axis": self.axis, "fault": "", "fault_axis": "",
                "target_deg": None, "goal_deg": None, "palm": axis, "little": axis}

    def write(self, data):
        written = len(data)
        with self.condition:
            self.writes.append(data)
            packets = []
            if self.needs_line_break:
                self.needs_line_break = b'\n' not in data
                _, _, data = data.partition(b'\n')
            for line in data.decode("ascii").splitlines():
                if not line or line == "!":
                    continue
                if line == "ping":
                    if self.streaming:
                        packets.append(self.sample())
                    continue
                request, command, *args = line.split()
                if command == "select":
                    self.axis = args[0]
                if command == self.withhold:
                    continue
                packets.append({"type": "reply", "firmware": self.firmware, "id": int(request),
                                "ok": True, "message": "ok"})
                if self.streaming:
                    packets.append(self.sample())
            for packet in packets:
                self.buffer.extend(json.dumps(packet).encode("ascii") + b"\n")
            self.condition.notify_all()
            return written

    def close(self):
        pass


class ClientTests(unittest.TestCase):
    def test_profiles_round_trip_and_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profiles.json"
            profiles = load_profiles(path)
            self.assertIsNone(profiles["palm"]["min_deg"])
            profiles["palm"].update(min_deg="-1,25", max_deg="21,5", pwm="9,5")
            profiles["little"].update(max_deg=9, min_deg=0, polarity=-1)
            save_profiles(profiles, path)
            saved = load_profiles(path)
            self.assertEqual(saved["palm"]["pwm"], 9.5)
            self.assertEqual(saved["little"]["pwm"], 5)
            self.assertEqual(encoder_command("palm", saved["palm"]), "encoder palm 12 61 1")
            self.assertTrue(settings_command("little", saved["little"]).endswith(" -1"))
            with self.assertRaises(ValueError):
                validate_profile({**saved["palm"], "max_deg": "NaN"})
            with self.assertRaises(ValueError):
                settings_command("palm", default_profiles()["palm"])

    def test_connection_recording_switch_and_stop(self):
        serial = SimulatedSerial()
        with tempfile.TemporaryDirectory() as directory:
            link = SerialLink("test", transport=serial, recording_dir=Path(directory))
            self.addCleanup(link.close)
            link.start("palm")
            self.assertEqual(link.current()["axis"], "palm")
            self.assertEqual(link.command("select little")["axis"], "little")
            link.stop_now()
            self.assertIn(b"\n0 stop\n", serial.writes)
            link.close()
            rows = read_recording(link.recording_path)
            self.assertEqual({row["axis"] for row in rows}, {"PALM", "LITTLE"})
            self.assertTrue(any(row["axis"] == "LITTLE" and row["selected"] == "1" for row in rows))

    def test_wrong_firmware_sends_neither_begin_nor_heartbeat(self):
        serial = SimulatedSerial("stm32-wrist-bench/1")
        link = SerialLink("test", transport=serial, recording_dir=None)
        self.addCleanup(link.close)
        with self.assertRaisesRegex(ConnectionError, "Firmware incorrect"):
            link.start("palm")
        self.assertEqual(serial.writes, [])

    def test_telemetry_loss_stops_host_heartbeat_and_requests_estop(self):
        serial = SimulatedSerial()
        link = SerialLink("test", transport=serial, recording_dir=None)
        self.addCleanup(link.close)
        link.start("palm")
        serial.streaming = False
        self.assertTrue(link.closed.wait(2))
        link.reader.join(timeout=.5)
        self.assertIn(b"!\n", serial.writes)
        before = len(serial.writes)
        time.sleep(.15)
        self.assertEqual(len(serial.writes), before)

    def test_reject_nonzero_pwm_on_unselected_axis(self):
        sample = SimulatedSerial().sample()
        sample["palm"] = {**sample["palm"], "pwm_percent": 2}
        with self.assertRaisesRegex(ValueError, "PWM incohérent"):
            parse_packet(json.dumps(sample))

    def test_full_pwm_range_and_saturation(self):
        defaults = {**default_profiles()["little"], "min_deg": 0, "max_deg": 20}
        for entered, effective in (("0", 0), ("0,05", .05), ("75", 75), ("100", 100), ("120", 100), ("-5", 0)):
            with self.subTest(entered=entered):
                profile = validate_profile({**defaults, "pwm": entered})
                self.assertEqual(profile["pwm"], effective)
                self.assertEqual(float(settings_command("little", profile).split()[4]), effective)
        sample = SimulatedSerial().sample()
        sample["axis"] = "little"
        sample["little"] = {**sample["little"], "pwm_percent": -100}
        self.assertEqual(parse_packet(json.dumps(sample))["little"]["pwm_percent"], -100)

    def test_stop_cancels_an_arm_sequence_while_waiting_for_a_reply(self):
        from concurrent.futures import ThreadPoolExecutor

        serial = SimulatedSerial()
        link = SerialLink("test", transport=serial, recording_dir=None)
        self.addCleanup(link.close)
        link.start("palm")
        serial.withhold = "settings"
        cancel = threading.Event()

        def arm_sequence():
            link.command("settings palm", cancel)
            link.command("arm palm", cancel)

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(arm_sequence)
            deadline = time.monotonic() + .5
            with serial.condition:
                while not any(b" settings palm" in data for data in serial.writes):
                    remaining = deadline - time.monotonic()
                    self.assertGreater(remaining, 0)
                    serial.condition.wait(remaining)
            cancel.set()
            link.stop_now()
            with self.assertRaises(Cancelled):
                future.result(timeout=.5)
        self.assertIn(b"\n0 stop\n", serial.writes)
        self.assertFalse(any(b" arm palm" in data for data in serial.writes))
