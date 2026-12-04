#!/usr/bin/env python3
"""Decoding protocol receiver -> existing native ROS hand controller.

Protocol baseline: integration/sim-new 6c6bc34. No physical BLE/GATT support is
assumed. Use a byte-stream serial interface, or the local demonstration.
"""
from __future__ import annotations

import argparse
import binascii
from collections import Counter, deque
from dataclasses import dataclass
import json
import math
import socket
import time

SYNC = bytes.fromhex("00 00 01 DC BD")
PARAMETERS = bytes.fromhex("01 08 08 A0")
CLASS_ACTION = {0x80: -2, 0x40: 0, 0x20: 1, 0x10: 4, 0x08: 3, 0x06: 2}
ACTION_NAME = {-2: "REST -> NEUTRAL", 0: "OPEN_HAND", 1: "CLOSE_HAND",
               2: "PINCH", 3: "ROTATE_WRIST_R", 4: "ROTATE_WRIST_L"}
HB_MS, SYNC_MS, INTENT_MS = 160, 500, 50


def crc16(data: bytes) -> int:
    return binascii.crc_hqx(data, 0xFFFF)


def packet(kind: int, sequence: int, payload: bytes) -> bytes:
    head = bytes((kind, sequence & 255, len(payload) + 2)) + payload
    return head + crc16(head).to_bytes(2, "little")


@dataclass(frozen=True)
class Transmission:
    wire: bytes
    kind: str
    generation: int


class Parser:
    """Bounded receiver for HELLO (9 bytes) and DATA (7 bytes)."""
    def __init__(self):
        self.buffer = bytearray()
        self.stamps = []
        self.counts = Counter()

    def reset(self):
        self.buffer.clear()
        self.stamps.clear()

    def poll(self, now):
        if self.buffer and (now - self.stamps[-1] > 50 or now - self.stamps[0] > 100):
            self.counts["partial_timeout"] += 1
            self.reset()

    def byte(self, value, now):
        self.poll(now)
        self.buffer.append(value)
        self.stamps.append(now)
        while self.buffer:
            kind = self.buffer[0]
            if kind not in (1, 0x10):
                self._consume(1)
                continue
            if len(self.buffer) < 3:
                return None
            size = 9 if kind == 1 else 7
            if self.buffer[2] != size - 3:
                self.counts["bad_length"] += 1
                self._consume(1)
                continue
            if len(self.buffer) < size:
                return None
            wire = bytes(self.buffer[:size])
            if int.from_bytes(wire[-2:], "little") != crc16(wire[:-2]):
                self.counts["bad_crc"] += 1
                self._consume(1)
                continue
            self._consume(size)
            return wire
        return None

    def _consume(self, length):
        del self.buffer[:length]
        del self.stamps[:length]


class Receiver:
    """Pure protocol state machine. TX completion is explicit, never assumed."""
    def __init__(self):
        self.parser = Parser()
        self.state = "handshake"
        self.generation = 0
        self.sync_sent = False
        self.last_sync = None
        self.last_valid = None
        self.pending_reply = False
        self.current_action = None
        self.intent_started = None
        self.status = None
        self.events = deque()
        self.tx = deque()
        self.commands = deque()
        self.counts = Counter()

    def poll(self, now):
        self.parser.poll(now)
        if getattr(self, "no_handshake", False):
            self.state = "work"
            if self.last_valid is None:
                self.last_valid = now
            elif now - self.last_valid >= HB_MS:
                self.counts["link_timeout"] += 1
                self.events.append(("LINK_TIMEOUT", {"limit_ms": HB_MS}))
                self.last_valid = now
                self.current_action = None
                self.intent_started = None
            return
        if self.state == "work" and now - self.last_valid >= HB_MS:
            self.counts["link_timeout"] += 1
            self.events.append(("LINK_TIMEOUT", {"limit_ms": HB_MS}))
            self._new_handshake()
        if self.state == "handshake" and not self.pending_reply:
            if self.last_sync is None or now - self.last_sync >= SYNC_MS:
                if not any(t.kind == "sync" for t in self.tx):
                    self.tx.append(Transmission(SYNC, "sync", self.generation))
                    self.last_sync = now

    def _new_handshake(self):
        self.state = "handshake"
        self.generation += 1
        self.sync_sent = False
        self.last_sync = None
        self.last_valid = None
        self.pending_reply = False
        self.current_action = None
        self.intent_started = None
        self.status = None
        self.tx.clear()
        self.commands.clear()
        self.parser.reset()

    def receive(self, data, now):
        self.poll(now)
        # All bytes in this batch were received before any queued reply was sent.
        for value in data:
            frame = self.parser.byte(value, now)
            if frame is None:
                continue
            if frame[0] == 1:
                if self.pending_reply or not self.sync_sent:
                    self.counts["hello_not_ready"] += 1
                    continue
                matches = frame[3:7] == PARAMETERS
                self.pending_reply = True
                self.tx.append(Transmission(packet(2 if matches else 3, frame[1], PARAMETERS),
                                            "reply", self.generation))
                self.events.append(("HELLO_RX", {"matches": matches,
                                                "parameters_hex": frame[3:7].hex()}))
                if self.state == "work":
                    self.last_valid = now
                # Do not execute DATA buffered before handshake TX completion.
                self.parser.reset()
                break
            if self.state != "work" or self.pending_reply:
                self.counts["data_before_work"] += 1
                continue
            self.last_valid = now  # Valid Status refreshes HW activity even for unknown classes.
            if self.status != frame[3]:
                self.status = frame[3]
                self.events.append(("STATUS", {"value": self.status}))
            action = CLASS_ACTION.get(frame[4])
            if action is None:
                self.counts["unknown_class"] += 1
                continue
            self.counts["valid_data"] += 1
            if action == self.current_action:
                self.counts["repeated"] += 1
                continue
            if self.intent_started is not None and now - self.intent_started < INTENT_MS:
                self.counts["guard_dropped"] += 1
                continue  # Permanently dropped, not replayed later.
            self.current_action = action
            self.intent_started = now
            self.commands.append(action)
            self.events.append(("ACTION", {"name": ACTION_NAME[action], "code": hex(frame[4])}))

    def transmitted(self, item, now):
        if item.generation != self.generation:
            return
        if item.kind == "sync":
            self.sync_sent = True
            self.events.append(("SYNC_TX", {}))
        else:
            if not self.pending_reply:
                return
            self.pending_reply = False
            if self.state == "handshake":
                self.state = "work"
                self.last_valid = now
                self.current_action = None
                self.intent_started = None
                self.parser.reset()
            self.events.append(("ACK_TX" if item.wire[0] == 2 else "NACK_TX", {}))


class SerialStream:
    def __init__(self, port, baud):
        try:
            import serial
        except ImportError as exc:
            raise RuntimeError("Install python3-serial for a real serial port.") from exc
        self.port = serial.Serial(port, baud, timeout=0, write_timeout=0.02)

    def read(self):
        return self.port.read(min(self.port.in_waiting, 256))

    def write(self, data):
        if self.port.write(data) != len(data):
            raise RuntimeError("Partial serial write; handshake cannot be confirmed.")

    def discard_pending_input(self):
        self.port.reset_input_buffer()

    def close(self):
        self.port.close()


class DemoStream:
    """Socket byte stream + decoding peer; not a Bluetooth or MCU test."""
    def __init__(self):
        self.local, self.remote = socket.socketpair()
        self.local.setblocking(False)
        self.remote.setblocking(False)
        self.buffer = bytearray()
        self.active = False
        self.hello_sequence = 0
        self.active_since = None
        self.next_data = 0
        self.sequence = 0

    @staticmethod
    def _read(sock):
        try:
            data = sock.recv(256)
            if not data:
                raise RuntimeError("Byte-stream peer disconnected.")
            return data
        except BlockingIOError:
            return b""

    def read(self):
        return self._read(self.local)

    def write(self, data):
        if self.local.send(data) != len(data):
            raise RuntimeError("Partial demo write.")

    def discard_pending_input(self):
        while self._read(self.local):
            pass

    def peer_tick(self, now):
        self.buffer.extend(self._read(self.remote))
        while self.buffer:
            kind = self.buffer[0]
            if kind not in (0, 2, 3):
                del self.buffer[0]
                continue
            size = 5 if kind == 0 else 9
            if len(self.buffer) < size:
                break
            frame = bytes(self.buffer[:size])
            del self.buffer[:size]
            if kind == 0:
                if frame != SYNC:
                    continue
                self.active = False
                self.hello_sequence = (self.hello_sequence + 1) & 255
                self.remote.sendall(packet(1, self.hello_sequence, PARAMETERS))
            elif (frame[1] == self.hello_sequence and frame[3:7] == PARAMETERS
                  and int.from_bytes(frame[-2:], "little") == crc16(frame[:-2])):
                self.active = True
                self.active_since = now
                self.next_data = now
        if self.active and now >= self.next_data:
            codes = (0x80, 0x40, 0x20, 0x06, 0x80, 0x10, 0x80, 0x08, 0x20, 0x40)
            index = min(int((now - self.active_since) / 2000), len(codes) - 1)
            self.remote.sendall(packet(0x10, self.sequence, bytes((1, codes[index]))))
            self.sequence = (self.sequence + 1) & 255
            self.next_data = now + 40

    def close(self):
        self.local.close()
        self.remote.close()


class DryDriver:
    def __init__(self, limit):
        self.action = -3
        self.commands = []
        self.ready = True

    def start(self):
        pass

    def step(self):
        pass

    def command(self, action):
        self.action = action
        self.commands.append(action)
        print("DRY ROS command:", ACTION_NAME[action], flush=True)

    def stop(self):
        print("DRY ROS STOP", flush=True)

    def close(self):
        pass


def make_ros_driver(limit):
    # Import ROS only for actual actuation, never for offline protocol tests.
    import rclpy
    from rclpy.node import Node
    from rclpy.parameter_client import AsyncParameterClient
    from rclpy.qos import qos_profile_sensor_data
    from npulse_sim_control.msg import HandCommand, HandState

    class RosDriver(Node):
        def __init__(self):
            super().__init__("npulse_decoding_sim_bridge")
            self.pub = self.create_publisher(HandCommand, "/fw_hand_controller/hand_command", 1)
            self.create_subscription(HandState, "/fw_hand_controller/hand_state",
                                     self.receive, qos_profile_sensor_data)
            self.state = None
            self.progress_at = time.monotonic()
            self.last_sim = None
            self.started = False
            self.ready = False
            self.error = None
            self.last_send = None
            self.msg = HandCommand()
            self.msg.session = time.time_ns()
            self.msg.run = 1
            self.msg.limit = limit
            self.msg.action = -3
            self.msg.target_mask = 255
            self.msg.targets = [0.0] * 8
            parameters = AsyncParameterClient(self, "/fw_hand_controller")
            if not parameters.wait_for_services(timeout_sec=5):
                raise RuntimeError("No controller service; launch Gazebo first.")
            future = parameters.get_parameters(["automatic_test"])
            rclpy.spin_until_future_complete(self, future, timeout_sec=5)
            if not future.done() or future.result() is None:
                raise RuntimeError("Cannot verify automatic_test.")
            values = future.result().values
            if len(values) != 1 or values[0].type != 1 or values[0].bool_value:
                raise RuntimeError("Set automatic_test: false in the YAML, rebuild and restart.")

        def receive(self, state):
            if self.started and self.last_sim is not None and state.sim_ms < self.last_sim:
                self.error = "Simulation reset; explicit restart required."
            if state.sim_ms != self.last_sim:
                self.progress_at = time.monotonic()
            self.last_sim = state.sim_ms
            self.state = state

        def fresh(self):
            return (self.state is not None
                    and 0 <= time.monotonic_ns() - self.state.wall_ns < 500_000_000
                    and time.monotonic() - self.progress_at < 0.5)

        def publish(self):
            self.msg.sequence += 1
            self.msg.wall_ns = time.monotonic_ns()
            self.pub.publish(self.msg)
            self.last_send = time.monotonic()

        def step(self):
            rclpy.spin_once(self, timeout_sec=0)
            if not self.started:
                return
            if not self.fresh():
                self.error = "Missing/stale/frozen Gazebo telemetry."
            if self.last_send is not None and time.monotonic() - self.last_send >= 0.3:
                self.error = "Local operator scheduling gap; explicit restart required."
            s = self.state
            if s is not None:
                matching = s.operator_session == self.msg.session and s.operator_run == self.msg.run
                if matching and (s.phase == 3 or (self.ready and s.phase == 0)):
                    self.error = f"Native firmware stopped/faulted: causes={s.causes}."
                if matching and s.phase == 2 and s.armed and s.enabled_mask == 255 and not s.causes:
                    self.ready = True
            if self.error:
                self.msg.enabled = False
                self.publish()
                raise RuntimeError(self.error)
            if self.last_send is None or time.monotonic() - self.last_send >= 0.05:
                self.publish()

        def start(self):
            deadline = time.monotonic() + 5
            while not (self.fresh() and self.pub.get_subscription_count()):
                if time.monotonic() > deadline:
                    raise RuntimeError("No advancing physics state or controller subscription.")
                rclpy.spin_once(self, timeout_sec=0.02)
            self.started = True
            self.msg.enabled = True
            self.msg.revision += 1
            self.publish()
            deadline = time.monotonic() + 5
            while not self.ready:
                if time.monotonic() > deadline:
                    raise RuntimeError("Native firmware did not arm; inspect controller logs.")
                self.step()
                time.sleep(0.005)

        def command(self, action):
            if action == self.msg.action:
                return
            self.msg.action = action
            self.msg.revision += 1
            self.publish()
            print("ROS requested:", ACTION_NAME[action], "(not convergence confirmation)", flush=True)

        def stop(self):
            if not self.started:
                return
            self.started = False
            self.msg.enabled = False
            deadline = time.monotonic() + 0.15
            while rclpy.ok() and time.monotonic() < deadline:
                self.publish()
                rclpy.spin_once(self, timeout_sec=0.01)

        def close(self):
            self.destroy_node()
            if rclpy.ok():
                rclpy.shutdown()

    rclpy.init()
    try:
        return RosDriver()
    except Exception:
        if rclpy.ok():
            rclpy.shutdown()
        raise


def run(args):
    receiver = Receiver()
    receiver.no_handshake = args.no_handshake
    if args.no_handshake:
        print("TEST MODE: DATA only; no handshake or serial replies.", flush=True)
    stream = driver = None
    started = time.monotonic()
    try:
        stream = DemoStream() if args.demo else SerialStream(args.port, args.baud)
        driver = DryDriver(args.limit) if args.dry_run else make_ros_driver(args.limit)
        driver.start()  # Explicit --arm authorization; start in HOLD_CURRENT.
        print("READY:", "DRY RUN" if args.dry_run else "native C armed; HOLD_CURRENT",
              "; link-loss policy =", args.link_loss, flush=True)
        started = time.monotonic()
        while args.duration is None or time.monotonic() - started < args.duration:
            now = int(time.monotonic() * 1000)
            driver.step()
            receiver.poll(now)
            if args.demo:
                stream.peer_tick(now)
            data = stream.read()
            if data:
                receiver.receive(data, now)
            # Complete every queued frame before opening the protocol session.
            while receiver.tx:
                item = receiver.tx.popleft()
                opening = item.kind == "reply" and receiver.state == "handshake"
                if opening:
                    stream.discard_pending_input()
                stream.write(item.wire)
                if opening:
                    # Conservatively drop input already buffered at the reply boundary.
                    # A very fast peer's first fresh packet may be dropped too; periodic
                    # DATA repeats recover it. This is not a timestamped MCU UART ISR.
                    stream.discard_pending_input()
                receiver.transmitted(item, int(time.monotonic() * 1000))
            while receiver.events:
                kind, detail = receiver.events.popleft()
                print(kind, json.dumps(detail), flush=True)
                if kind == "LINK_TIMEOUT" and args.link_loss == "stop":
                    raise RuntimeError("Decoding lease expired; STOP policy selected. Restart explicitly.")
            while receiver.commands:
                driver.command(receiver.commands.popleft())
            time.sleep(0.005)
    finally:
        try:
            if driver is not None:
                driver.stop()
        finally:
            if driver is not None:
                driver.close()
            if stream is not None:
                stream.close()
        print("COUNTERS", json.dumps(dict(receiver.counts + receiver.parser.counts)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--port", help="VM serial byte stream, e.g. /dev/ttyUSB0; not a BLE address")
    source.add_argument("--demo", action="store_true", help="Local decoding peer over a socket byte stream")
    parser.add_argument("--no-handshake", action="store_true",
                        help="Integration test: accept DATA without handshake; no serial replies")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--dry-run", action="store_true", help="Protocol only: no ROS imports or actuation")
    parser.add_argument("--arm", action="store_true", help="Explicitly authorize native simulation actuation")
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument("--duration", type=float, help="Optional wall-clock duration in seconds")
    parser.add_argument("--link-loss", choices=("hold", "stop"), default="hold",
                        help="hold matches current HW reconnect/retained targets; stop ends the run")
    args = parser.parse_args()
    if not 1 <= args.limit <= 100 or args.baud <= 0:
        parser.error("limit must be 1..100 and baud positive")
    if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
        parser.error("duration must be finite and positive")
    if not args.dry_run and not args.arm:
        parser.error("Actual ROS operation requires explicit --arm; otherwise use --dry-run")
    try:
        run(args)
    except KeyboardInterrupt:
        print("Interrupted; STOP requested.")
    except Exception as exc:
        raise SystemExit(f"BRIDGE STOPPED: {exc}") from exc


if __name__ == "__main__":
    main()
