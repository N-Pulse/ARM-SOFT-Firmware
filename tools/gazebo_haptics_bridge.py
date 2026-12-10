#!/usr/bin/env python3
"""Publish Gazebo force and wrist feedback to the haptics Arduino over BLE."""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import struct
import time

from decoding_link import SYNC, crc16, packet

SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
DATA_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a8"
COMMAND_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a9"

DEFAULT_PARAMETERS = bytes((1, 1, 8, 100))
DATA_PERIOD_S = 0.007
SAMPLE_TIMEOUT_S = 0.2
FORCE_INVALID = 0xFFFF
FLEX_INVALID = 0x7FFF
FINGERS = ("thumb", "index", "middle")
WRIST_X, WRIST_Y = 5, 6  # HandState.position uses motor order.


def force_millivolts(force_n):
    # Invert the documented kg = 1.1937 * V + 0.0064 fit for a virtual sensor.
    max_force_n = 9.80665 * (1.1937 * (FORCE_INVALID / 1000.0) + 0.0064)
    if type(force_n) not in (int, float) or not 0 <= force_n < max_force_n:
        return FORCE_INVALID
    volts = max(0.0, (force_n / 9.80665 - 0.0064) / 1.1937)
    encoded = math.floor(volts * 1000.0 + 0.5)
    return encoded if encoded < FORCE_INVALID else FORCE_INVALID


def flex_degrees(wrist_x, wrist_y):
    degrees = math.degrees(0.5 * wrist_x - 0.5 * wrist_y)
    if not math.isfinite(degrees) or abs(degrees) >= 60.5:
        return FLEX_INVALID
    # Match roundf() on the MCU, including negative half degrees.
    return int(math.copysign(math.floor(abs(degrees) + 0.5), degrees))


class Feedback:
    """Keep only the latest simulation samples and expire them in wall time."""

    def __init__(self):
        self.forces = {}
        self.wrist = None
        self.last_sim_ms = None

    def set_forces(self, data, now):
        try:
            report = json.loads(data)
        except (ValueError, TypeError):
            report = None
        self.forces = {}
        if not isinstance(report, dict) or report.get("version") != 1 or report.get("units") != "N":
            return
        channels = report.get("channels")
        if not isinstance(channels, dict):
            return
        for finger in FINGERS:
            channel = channels.get(finger)
            if not isinstance(channel, dict) or channel.get("valid") is not True:
                continue
            age_ms = channel.get("age_ms")
            if type(age_ms) in (int, float) and 0 <= age_ms < SAMPLE_TIMEOUT_S * 1000:
                value = force_millivolts(channel.get("filtered_N"))
                self.forces[finger] = (value, now - age_ms / 1000.0)

    def set_wrist(self, state, now):
        # The controller can re-publish the last HandState while Gazebo is paused.
        if state.sim_ms == self.last_sim_ms:
            return
        self.last_sim_ms = state.sim_ms
        age_ms = max(state.feedback_age_ms[WRIST_X], state.feedback_age_ms[WRIST_Y])
        flex = flex_degrees(state.position[WRIST_X], state.position[WRIST_Y])
        self.wrist = (flex, now - age_ms / 1000.0, bool(state.causes))

    def payload(self, status_len, now):
        forces = []
        for finger in FINGERS:
            value, stamp = self.forces.get(finger, (FORCE_INVALID, -math.inf))
            forces.append(value if now - stamp < SAMPLE_TIMEOUT_S else FORCE_INVALID)
        status = 1
        flex = FLEX_INVALID
        if self.wrist is not None:
            value, stamp, fault = self.wrist
            if now - stamp < SAMPLE_TIMEOUT_S:
                status = int(fault)
                flex = value
        return bytes((status,)) + bytes(status_len - 1) + struct.pack("<HHHh", *forces, flex)


class HapticsSession:
    """One Arduino peer that polls data and writes whole GATT command frames."""

    def __init__(self, feedback):
        self.feedback = feedback
        self.hello_sequence = 0
        self.heartbeat = None
        self.state = "idle"
        self.frame = b""

    def offer(self, parameters):
        self.parameters = parameters
        self.hello_sequence = (self.hello_sequence + 1) % 256
        self.frame = packet(1, self.hello_sequence, parameters)
        self.state = "hello"
        self.heartbeat = None

    def expire(self, now):
        if self.state == "streaming" and now - self.last_peer_time > 3 * self.parameters[3] / 1000.0:
            self.state = "idle"
            self.frame = b""
            self.heartbeat = None

    def receive(self, wire, now):
        self.expire(now)
        if wire == SYNC:
            if self.state != "hello":
                self.offer(DEFAULT_PARAMETERS)
            return
        if (len(wire) < 5 or len(wire) != wire[2] + 3
                or crc16(wire[:-2]) != int.from_bytes(wire[-2:], "little")):
            return
        kind, sequence = wire[:2]
        payload = wire[3:-2]
        if self.state == "hello" and sequence == self.hello_sequence and len(payload) == 4:
            if kind == 2 and payload == self.parameters:
                self.state = "streaming"
                self.data_sequence = 0
                self.next_data = now
                self.last_peer_time = now
            elif kind == 3:
                version, status_len, data_len, heartbeat_ms = payload
                if version == 1 and 1 <= status_len <= 8 and data_len == 8 and 20 <= heartbeat_ms <= 200:
                    self.offer(payload)
                else:
                    self.state = "idle"
                    self.frame = b""
        elif self.state == "streaming" and kind == 0x10 and len(payload) == sum(self.parameters[1:3]):
            self.last_peer_time = now
            self.heartbeat = bool(payload[0] & 1)

    def read(self, now):
        self.expire(now)
        if self.state == "streaming" and now >= self.next_data:
            self.frame = packet(0x10, self.data_sequence, self.feedback.payload(self.parameters[1], now))
            self.data_sequence = (self.data_sequence + 1) % 256
            self.next_data = now + DATA_PERIOD_S
        return self.frame


async def start_ble(session, name):
    from bless import BlessServer, GATTAttributePermissions, GATTCharacteristicProperties

    server = BlessServer(name=name, loop=asyncio.get_running_loop())
    server.read_request_func = lambda characteristic, **_: bytearray(session.read(time.monotonic()))
    server.write_request_func = lambda characteristic, value, **_: session.receive(bytes(value), time.monotonic())
    await server.add_new_service(SERVICE_UUID)
    await server.add_new_characteristic(
        SERVICE_UUID, DATA_UUID, GATTCharacteristicProperties.read,
        bytearray(), GATTAttributePermissions.readable,
    )
    await server.add_new_characteristic(
        SERVICE_UUID, COMMAND_UUID, GATTCharacteristicProperties.write_without_response,
        bytearray(), GATTAttributePermissions.writeable,
    )
    await server.start()
    return server


async def run(name):
    import rclpy
    from npulse_sim_control.msg import HandState
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from rclpy.signals import SignalHandlerOptions
    from std_msgs.msg import String

    rclpy.init(args=[], signal_handler_options=SignalHandlerOptions.NO)
    node = rclpy.create_node("gazebo_haptics_bridge")
    try:
        feedback = Feedback()
        node.create_subscription(
            String, "/haptics/contact_forces",
            lambda msg: feedback.set_forces(msg.data, time.monotonic()), 1,
        )
        node.create_subscription(
            HandState, "/fw_hand_controller/hand_state",
            lambda state: feedback.set_wrist(state, time.monotonic()),
            QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT),
        )
        server = await start_ble(HapticsSession(feedback), name)
        try:
            node.get_logger().info(f"Advertising {name} for the haptics receiver")
            while rclpy.ok():
                rclpy.spin_once(node, timeout_sec=0)
                await asyncio.sleep(0.002)
        finally:
            await server.stop()
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="N-Pulse SIM", help="Advertised BLE device name")
    args = parser.parse_args()
    try:
        asyncio.run(run(args.name))
    except KeyboardInterrupt:
        pass
    except ImportError as error:
        parser.exit(1, f"{error}. Source the ROS workspace and install bless==0.3.0.\n")


if __name__ == "__main__":
    main()
