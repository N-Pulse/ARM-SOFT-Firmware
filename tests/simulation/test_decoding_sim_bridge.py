"""Offline protocol tests; no ROS, serial device or Bluetooth required."""
from pathlib import Path
import sys
import time
import types
from unittest.mock import patch
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import decoding_sim_bridge as bridge


def transmit_all(receiver, now):
    sent = []
    while receiver.tx:
        item = receiver.tx.popleft()
        sent.append(item)
        receiver.transmitted(item, now)
    return sent


def work():
    receiver = bridge.Receiver()
    receiver.poll(0)
    transmit_all(receiver, 0)
    receiver.receive(bridge.packet(1, 7, bridge.PARAMETERS), 1)
    transmit_all(receiver, 1)
    return receiver


def data(code, seq=0, status=1):
    return bridge.packet(0x10, seq, bytes((status, code)))


class ProtocolTests(unittest.TestCase):
    def test_crc_and_exact_wire_layout(self):
        self.assertEqual(bridge.crc16(bytes.fromhex("000001")), 0xDCBD)
        frame = data(0x20)
        self.assertEqual(frame[:5], bytes.fromhex("1000040120"))
        self.assertEqual(len(frame), 7)
        self.assertEqual(bridge.PARAMETERS, bytes.fromhex("010808A0"))

    def test_handshake_waits_for_tx_completion(self):
        r = bridge.Receiver()
        r.receive(bridge.packet(1, 1, bridge.PARAMETERS), 0)
        self.assertEqual(r.state, "handshake")
        transmit_all(r, 0)
        r.receive(bridge.packet(1, 2, bridge.PARAMETERS), 1)
        self.assertEqual(r.state, "handshake")
        replies = transmit_all(r, 2)
        self.assertEqual(replies[0].wire, bridge.packet(2, 2, bridge.PARAMETERS))
        self.assertEqual(r.state, "work")

    def test_nack_advertises_local_parameters_and_opens_work(self):
        r = bridge.Receiver()
        r.poll(0)
        transmit_all(r, 0)
        r.receive(bridge.packet(1, 9, bytes.fromhex("01080864")), 1)
        sent = transmit_all(r, 2)
        self.assertEqual(sent[0].wire, bridge.packet(3, 9, bridge.PARAMETERS))
        self.assertEqual(r.state, "work")  # Current HW semantics, not generic NACK semantics.

    def test_fragmented_hello_and_data(self):
        r = bridge.Receiver()
        r.poll(0)
        transmit_all(r, 0)
        for i, value in enumerate(bridge.packet(1, 2, bridge.PARAMETERS)):
            r.receive(bytes((value,)), i + 1)
        transmit_all(r, 10)
        for i, value in enumerate(data(0x40)):
            r.receive(bytes((value,)), i + 11)
        self.assertEqual(list(r.commands), [0])

    def test_buffered_pre_handshake_data_discarded(self):
        r = bridge.Receiver()
        r.poll(0)
        transmit_all(r, 0)
        r.receive(bridge.packet(1, 2, bridge.PARAMETERS) + data(0x20), 1)
        transmit_all(r, 2)
        self.assertFalse(r.commands)
        r.receive(data(0x40), 3)
        self.assertEqual(list(r.commands), [0])

    def test_corrupt_crc_cannot_execute_or_refresh_heartbeat(self):
        r = work()
        bad = data(0x20)
        bad = bad[:-1] + bytes((bad[-1] ^ 1,))
        r.receive(bad, 150)
        self.assertFalse(r.commands)
        self.assertEqual(r.last_valid, 1)
        r.poll(161)
        self.assertEqual(r.state, "handshake")
        self.assertEqual(r.parser.counts["bad_crc"], 1)

    def test_bad_length_and_partial_timeout_resynchronize(self):
        r = work()
        r.receive(bytes.fromhex("100005"), 2)
        r.receive(b"\x01", 3)
        r.poll(104)
        r.receive(data(0x06), 105)
        self.assertEqual(list(r.commands), [2])
        self.assertGreater(r.parser.counts["bad_length"], 0)
        self.assertGreater(r.parser.counts["partial_timeout"], 0)

    def test_all_exact_codes_including_non_onehot_pinch_and_neutral_rest(self):
        r = work()
        for i, (code, action) in enumerate(bridge.CLASS_ACTION.items()):
            r.receive(data(code, i), 10 + i * 60)
            self.assertEqual(r.commands.pop(), action)
        self.assertEqual(bridge.CLASS_ACTION[0x80], -2)
        self.assertEqual(bridge.CLASS_ACTION[0x06], 2)

    def test_repeats_and_fifty_ms_preemption_guard(self):
        r = work()
        r.receive(data(0x20), 10)
        r.receive(data(0x20), 20)
        r.receive(data(0x40), 59)
        self.assertEqual(list(r.commands), [1])
        r.poll(60)
        self.assertEqual(list(r.commands), [1])  # Dropped command is not replayed.
        r.receive(data(0x40), 60)
        self.assertEqual(list(r.commands), [1, 0])
        self.assertEqual(r.counts["guard_dropped"], 1)
        self.assertEqual(r.counts["repeated"], 1)

    def test_valid_unknown_class_refreshes_status_but_never_moves(self):
        r = work()
        r.receive(data(0, status=2), 150)
        self.assertEqual(r.last_valid, 150)
        self.assertEqual(r.status, 2)
        self.assertFalse(r.commands)
        r.poll(309)
        self.assertEqual(r.state, "work")
        r.poll(310)
        self.assertEqual(r.state, "handshake")

    def test_no_sequence_replay_filter_is_invented(self):
        r = work()
        r.receive(data(0x20, seq=255), 10)
        r.receive(data(0x40, seq=0), 60)
        self.assertEqual(list(r.commands), [1, 0])

    def test_old_reply_cannot_establish_new_session(self):
        r = bridge.Receiver()
        r.poll(0)
        transmit_all(r, 0)
        r.receive(bridge.packet(1, 1, bridge.PARAMETERS), 1)
        old = r.tx.popleft()
        r._new_handshake()
        r.transmitted(old, 2)
        self.assertEqual(r.state, "handshake")

    def test_sync_retries_and_reconnect(self):
        r = work()
        r.poll(161)
        sent = transmit_all(r, 161)
        self.assertEqual(sent[0].wire, bridge.SYNC)
        r.poll(660)
        self.assertFalse(r.tx)
        r.poll(661)
        self.assertEqual(transmit_all(r, 661)[0].wire, bridge.SYNC)
        r.receive(bridge.packet(1, 10, bridge.PARAMETERS), 662)
        transmit_all(r, 663)
        self.assertEqual(r.state, "work")
        r.receive(data(0x20), 664)
        self.assertEqual(list(r.commands), [1])

    def test_status_values_are_reported_not_used_as_an_invented_motion_gate(self):
        r = work()
        for i, status in enumerate((1, 2, 3)):
            r.receive(data((0x40, 0x20, 0x06)[i], status=status), 10 + i * 60)
        self.assertEqual(list(r.commands), [0, 1, 2])
        self.assertEqual(r.status, 3)

    def test_parser_remains_bounded_on_noise(self):
        parser = bridge.Parser()
        for value in b"\x01\xff\xff\x10\x00\xff" * 10000:
            parser.byte(value, 1)
            self.assertLessEqual(len(parser.buffer), 9)

    def test_socket_byte_stream_demo_handshake_and_movement(self):
        r = bridge.Receiver()
        stream = bridge.DemoStream()
        try:
            actions = []
            for now in range(0, 8100, 5):
                stream.peer_tick(now)
                r.receive(stream.read(), now)
                r.poll(now)
                while r.tx:
                    item = r.tx.popleft()
                    stream.write(item.wire)
                    r.transmitted(item, now)
                actions.extend(r.commands)
                r.commands.clear()
            self.assertEqual(actions, [-2, 0, 1, 2, -2])
            self.assertEqual(r.counts["link_timeout"], 0)
        finally:
            stream.close()


class RosBoundaryTests(unittest.TestCase):
    """Check message construction/interlocks with mocked ROS, not Gazebo physics."""
    def environment(self, automatic=False):
        env = {}
        modules = {name: types.ModuleType(name) for name in (
            "rclpy", "rclpy.node", "rclpy.parameter_client", "rclpy.qos",
            "npulse_sim_control", "npulse_sim_control.msg")}
        ros = modules["rclpy"]
        ros.init = lambda: env.update(ok=True)
        ros.ok = lambda: env.get("ok", True)
        ros.shutdown = lambda: env.update(ok=False)
        ros.spin_until_future_complete = lambda *a, **k: None
        ros.spin_once = lambda node, **kw: env.get("spin", lambda node: None)(node)

        class Publisher:
            def __init__(self):
                self.sent = []
            def get_subscription_count(self):
                return 1
            def publish(self, msg):
                self.sent.append(dict(vars(msg)))

        class Node:
            def __init__(self, name):
                self.name = name
            def create_publisher(self, *a):
                return Publisher()
            def create_subscription(self, *a):
                pass
            def destroy_node(self):
                pass

        class Future:
            def done(self):
                return True
            def result(self):
                return types.SimpleNamespace(values=[types.SimpleNamespace(type=1, bool_value=automatic)])

        class Parameters:
            def __init__(self, *a):
                pass
            def wait_for_services(self, **kw):
                return True
            def get_parameters(self, *a):
                return Future()

        class Message:
            def __init__(self):
                self.sequence = self.revision = 0

        modules["rclpy.node"].Node = Node
        modules["rclpy.parameter_client"].AsyncParameterClient = Parameters
        modules["rclpy.qos"].qos_profile_sensor_data = object()
        modules["npulse_sim_control.msg"].HandCommand = Message
        modules["npulse_sim_control.msg"].HandState = object
        return env, modules

    @staticmethod
    def state(driver, phase=2, sim_ms=1):
        return types.SimpleNamespace(wall_ns=time.monotonic_ns(), sim_ms=sim_ms,
            operator_session=driver.msg.session, operator_run=driver.msg.run,
            phase=phase, armed=phase == 2, enabled_mask=255 if phase == 2 else 0,
            causes=0 if phase == 2 else 2)

    def test_auto_test_refused_before_publishing(self):
        env, modules = self.environment(automatic=True)
        with patch.dict(sys.modules, modules):
            with self.assertRaisesRegex(RuntimeError, "automatic_test: false"):
                bridge.make_ros_driver(15)
            self.assertFalse(env["ok"])

    def test_start_command_and_native_fault_stop(self):
        env, modules = self.environment()
        with patch.dict(sys.modules, modules):
            driver = bridge.make_ros_driver(15)
            driver.receive(self.state(driver, phase=0, sim_ms=0))
            env["spin"] = lambda node: node.receive(self.state(node, sim_ms=node.last_sim + 1))
            driver.start()
            self.assertTrue(driver.ready)
            self.assertEqual(driver.msg.action, -3)
            first_revision = driver.msg.revision
            driver.command(-2)
            self.assertEqual(driver.msg.action, -2)
            self.assertEqual(driver.msg.revision, first_revision + 1)
            driver.command(-2)
            self.assertEqual(driver.msg.revision, first_revision + 1)
            env["spin"] = lambda node: node.receive(self.state(node, phase=3, sim_ms=node.last_sim + 1))
            with self.assertRaisesRegex(RuntimeError, "stopped/faulted"):
                driver.step()
            self.assertFalse(driver.msg.enabled)
            self.assertFalse(driver.pub.sent[-1]["enabled"])
            driver.started = False
            driver.close()

    def test_frozen_physics_cannot_be_kept_alive_by_ros_telemetry(self):
        env, modules = self.environment()
        with patch.dict(sys.modules, modules):
            driver = bridge.make_ros_driver(15)
            driver.started = True
            driver.msg.enabled = True
            driver.receive(self.state(driver))
            driver.progress_at = time.monotonic() - 1
            with self.assertRaisesRegex(RuntimeError, "stale/frozen"):
                driver.step()
            self.assertFalse(driver.msg.enabled)
            driver.started = False
            driver.close()


if __name__ == "__main__":
    unittest.main()
