#!/usr/bin/env python3
"""Example external ROS operator for the native whole-hand simulation (same VM)."""
import math
import time

import rclpy
from rclpy.node import Node
from rclpy.parameter_client import AsyncParameterClient
from rclpy.qos import qos_profile_sensor_data
from npulse_sim_control.msg import HandCommand, HandState

ACTIONS = {
    "open": 0, "close": 1, "pinch": 2,
    "wrist_right": 3, "wrist_left": 4,
    "thumb_open": 5, "thumb_close": 6,
    "index_open": 7, "index_close": 8,
    "middle_open": 9, "middle_close": 10,
    "ring_open": 11, "ring_close": 12,
    "little_open": 13, "little_close": 14,
    "wrist_palm": 15, "wrist_dorsi": 16,
}
MOTORS = ("thumb", "index", "middle", "ring", "little", "wrist_x", "wrist_y", "palm")


class HandTest(Node):
    def __init__(self):
        super().__init__("npulse_custom_hand_test")
        self.pub = self.create_publisher(HandCommand, "/fw_hand_controller/hand_command", 1)
        self.create_subscription(HandState, "/fw_hand_controller/hand_state",
                                 self.receive, qos_profile_sensor_data)
        self.state = None
        self.progress_at = time.monotonic()
        self.last_sim_ms = None
        self.error = None
        self.running = False
        self.was_active = False
        self.last_send = None
        self.msg = HandCommand()
        self.msg.session = time.time_ns()
        self.msg.limit = 15
        self.msg.action = -3
        self.msg.target_mask = 255
        self.msg.targets = [0.0] * 8
        self.create_timer(0.05, self.heartbeat)

    def receive(self, state):
        if self.running and self.last_sim_ms is not None and state.sim_ms < self.last_sim_ms:
            self.error = "Simulation reset; restart the test explicitly."
        if state.sim_ms != self.last_sim_ms:
            self.progress_at = time.monotonic()
        self.last_sim_ms = state.sim_ms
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

    def heartbeat(self):
        if not self.running:
            return
        if not self.fresh():
            self.error = "Missing/stale/frozen telemetry."
        if self.last_send is not None and time.monotonic() - self.last_send >= 0.3:
            self.error = "Operator scheduling gap; explicit restart required."
        if self.error:
            self.msg.enabled = False
        self.publish()

    def spin(self):
        rclpy.spin_once(self, timeout_sec=0.02)
        if self.error:
            raise RuntimeError(self.error)

    def connect(self):
        parameters = AsyncParameterClient(self, "/fw_hand_controller")
        if not parameters.wait_for_services(timeout_sec=5):
            raise RuntimeError("Controller parameter service unavailable.")
        future = parameters.get_parameters(["automatic_test"])
        rclpy.spin_until_future_complete(self, future, timeout_sec=5)
        if not future.done() or future.result() is None:
            raise RuntimeError("Cannot verify automatic_test.")
        values = future.result().values
        if len(values) != 1 or values[0].type != 1 or values[0].bool_value:
            raise RuntimeError("Set automatic_test: false in the controller YAML, rebuild and restart.")
        deadline = time.monotonic() + 5
        while not (self.fresh() and self.pub.get_subscription_count()):
            if time.monotonic() > deadline:
                raise RuntimeError("No fresh controller state/subscriber; Gazebo must be playing.")
            self.spin()

    def wait_reached(self, label):
        wall_deadline = time.monotonic() + 40
        sim_start = self.state.sim_ms
        settled = None
        while time.monotonic() < wall_deadline:
            self.spin()
            if not self.fresh():
                raise RuntimeError("Missing/stale/frozen telemetry.")
            s = self.state
            if s.sim_ms - sim_start > 15000:
                break
            matching = (s.operator_session == self.msg.session and s.operator_run == self.msg.run)
            if matching and (s.phase == 3 or (self.was_active and s.phase == 0)):
                raise RuntimeError(f"Firmware stopped/faulted: causes={s.causes}.")
            active = matching and s.phase == 2 and s.armed and s.enabled_mask == 255 and s.causes == 0
            self.was_active = self.was_active or active
            acknowledged = active and s.revision == self.msg.revision
            if not all(math.isfinite(v) for values in (s.target, s.position, s.velocity) for v in values):
                raise RuntimeError("Nonfinite controller telemetry.")
            error = max(abs(a - b) for a, b in zip(s.target, s.position))
            speed = max(abs(v) for v in s.velocity)
            if acknowledged and math.isfinite(error) and math.isfinite(speed) and error < math.radians(2) and speed < 0.05:
                if settled is None:
                    settled = s.sim_ms
                if s.sim_ms - settled >= 500:
                    print(f"PASS {label}: all motor errors <2 deg and speed <0.05 rad/s for 0.5 sim s")
                    return
            else:
                settled = None
        raise RuntimeError(f"No convergence/acknowledgement for {label} within the test deadline.")

    def start(self):
        self.msg.run += 1
        self.msg.enabled = True
        self.msg.action = -3  # Capture and hold the current measured pose.
        self.msg.revision += 1
        self.running = True
        self.publish()
        self.wait_reached("START / HOLD_CURRENT")

    def move(self, name):
        self.msg.action = ACTIONS[name]
        self.msg.target_mask = 255
        self.msg.targets = [0.0] * 8
        self.msg.revision += 1
        self.publish()
        self.wait_reached(name)

    def motor(self, name, degrees, limit=15):
        angle = math.radians(degrees)
        if not math.isfinite(angle) or abs(angle) > 2 or not 1 <= limit <= 100:
            raise ValueError("Finite angle +/-2 rad and command limit 1..100 required.")
        index = MOTORS.index(name)
        self.msg.action = -1
        self.msg.target_mask = 1 << index
        self.msg.targets = [0.0] * 8
        self.msg.targets[index] = angle
        self.msg.limit = limit
        self.msg.revision += 1
        self.publish()
        self.wait_reached(f"{name} {degrees} deg")

    def stop(self):
        if not self.running:
            return
        self.running = False
        self.msg.enabled = False
        deadline = time.monotonic() + 0.2
        while rclpy.ok() and time.monotonic() < deadline:
            self.publish()
            rclpy.spin_once(self, timeout_sec=0.02)


def main():
    rclpy.init()
    hand = HandTest()
    try:
        hand.connect()
        hand.start()
        # EDIT YOUR TEST SEQUENCE HERE. Each call waits for sampled convergence.
        hand.motor("index", 20)
        hand.motor("index", 0)
        hand.move("open")
        hand.move("close")
        print("TEST COMPLETE")
    except (RuntimeError, ValueError, KeyError) as exc:
        raise SystemExit(f"TEST FAILED: {exc}")
    except KeyboardInterrupt:
        print("Interrupted; STOP requested.")
    finally:
        hand.stop()
        hand.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
