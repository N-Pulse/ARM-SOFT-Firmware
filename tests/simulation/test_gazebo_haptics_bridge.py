"""Offline wire and adapter tests for the Gazebo haptics BLE bridge."""
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import gazebo_haptics_bridge as bridge


def wrist(sim_ms, flex=-30, age=0, causes=0):
    position = [0.0] * 8
    angle = math.radians(flex)
    position[5:7] = [0.2 + angle, 0.2 - angle]
    return SimpleNamespace(sim_ms=sim_ms, position=position, feedback_age_ms=[age] * 8, causes=causes)


def forces(age=0):
    return json.dumps({"version": 1, "units": "N", "channels": {
        "thumb": {"valid": True, "age_ms": age, "filtered_N": 9.80665 * (1.1937 * 0.1 + 0.0064)},
        "index": {"valid": False, "age_ms": None, "filtered_N": None},
        "middle": {"valid": True, "age_ms": age, "filtered_N": 0.0},
    }})


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.feedback = bridge.Feedback()
        self.session = bridge.HapticsSession(self.feedback)

    def test_handshake_data_and_heartbeat(self):
        self.session.receive(bytes.fromhex("00 00 01 DC BD"), 0)
        hello = self.session.read(0)
        self.assertEqual(hello[:7], bytes.fromhex("01 01 06 01 01 08 64"))
        self.session.receive(bridge.SYNC, 0.1)
        self.assertEqual(self.session.read(0.1), hello)
        self.session.receive(bridge.packet(2, hello[1], hello[3:-2]), 0.101)
        self.feedback.set_forces(forces(), 0.101)
        self.feedback.set_wrist(wrist(1), 0.101)
        frame = self.session.read(0.101)
        self.assertEqual(frame[:-2], bytes.fromhex("10 00 0B 00 64 00 FF FF 00 00 E2 FF"))
        self.assertEqual(frame[-2:], bridge.crc16(frame[:-2]).to_bytes(2, "little"))
        self.assertEqual(self.session.read(0.105), frame)
        self.assertEqual(self.session.read(0.110)[1], 1)
        heartbeat = bridge.packet(0x10, 0, b"\x01" + bytes(8))
        self.session.receive(heartbeat[:-1] + bytes((heartbeat[-1] ^ 1,)), 0.2)
        self.session.receive(bridge.packet(0x10, 0, b"\x01"), 0.2)
        self.assertIsNone(self.session.heartbeat)
        self.session.receive(heartbeat, 0.2)
        self.assertTrue(self.session.heartbeat)
        self.session.receive(bridge.packet(0x10, 1, bytes(9)), 0.21)
        self.assertFalse(self.session.heartbeat)
        self.session.receive(heartbeat, 0.52)
        self.assertIsNone(self.session.heartbeat)
        self.assertEqual(self.session.read(0.52), b"")
        self.session.receive(bridge.SYNC, 0.53)
        self.assertEqual(self.session.read(0.53)[0], 1)

    def test_nack_requires_new_matching_ack(self):
        self.session.receive(bridge.SYNC, 0)
        params = bytes((1, 2, 8, 50))
        self.session.receive(bridge.packet(3, 1, params), 0.01)
        offer = self.session.read(0.01)
        self.assertEqual(offer[1:7], bytes((2, 6)) + params)
        self.session.receive(bridge.packet(2, 1, params), 0.02)
        self.assertEqual(self.session.read(0.02), offer)
        self.session.receive(bridge.packet(2, 2, params), 0.03)
        self.assertEqual(len(self.session.read(0.03)), 15)

    def test_stale_invalid_and_paused_feedback(self):
        self.feedback.set_forces(forces(age=190), 1)
        self.feedback.set_wrist(wrist(1, flex=-1, causes=2), 1)
        self.assertEqual(self.feedback.payload(1, 1), bytes.fromhex("01 64 00 FF FF 00 00 FF FF"))
        self.feedback.set_wrist(wrist(1, flex=30), 1.19)
        self.assertEqual(self.feedback.payload(1, 1.21), b"\x01" + b"\xff" * 6 + b"\xff\x7f")
        self.feedback.set_wrist(wrist(2, flex=60), 1.22)
        self.assertEqual(self.feedback.payload(1, 1.22)[-2:], b"\x3c\x00")
        self.feedback.set_wrist(wrist(3, flex=-61), 1.23)
        self.assertEqual(self.feedback.payload(1, 1.23)[-2:], b"\xff\x7f")
        self.feedback.set_forces("{bad JSON", 1.24)
        self.assertEqual(self.feedback.payload(1, 1.24)[1:7], b"\xff" * 6)


class GattTests(unittest.IsolatedAsyncioTestCase):
    async def test_gatt_configuration_and_callbacks(self):
        class Server:
            def __init__(self, **kwargs):
                self.services = []
                self.characteristics = []

            async def add_new_service(self, uuid):
                self.services.append(uuid)

            async def add_new_characteristic(self, service, uuid, flag, value, permission):
                self.characteristics.append((service, uuid, flag, permission))

            async def start(self):
                pass

        fake_bless = SimpleNamespace(
            BlessServer=Server,
            GATTCharacteristicProperties=SimpleNamespace(read=2, write_without_response=4),
            GATTAttributePermissions=SimpleNamespace(readable=1, writeable=2),
        )
        with patch.dict(sys.modules, {"bless": fake_bless}):
            server = await bridge.start_ble(bridge.HapticsSession(bridge.Feedback()), "test")
        self.assertEqual(server.services, [bridge.SERVICE_UUID])
        self.assertEqual(server.characteristics, [
            (bridge.SERVICE_UUID, bridge.DATA_UUID, 2, 1),
            (bridge.SERVICE_UUID, bridge.COMMAND_UUID, 4, 2),
        ])
        server.write_request_func(None, bytes.fromhex("00 00 01 DC BD"))
        self.assertEqual(server.read_request_func(None)[0], 1)
