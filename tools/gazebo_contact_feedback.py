#!/usr/bin/env python3
"""Observe external fingertip contact forces; no motor or BLE commands.

Silence from an event-only contact sensor is ambiguous: it is reported as
NO_RECENT_CONTACT, not as a validated zero measurement.
"""
import argparse
import csv
import json
from pathlib import Path
import math
import threading
import time


def normal_force(message, other_model):
    total, points, invalid = 0.0, 0, 0
    for contact in message.contact:
        names = (contact.collision1.name, contact.collision2.name)
        if not any(n.startswith("prosthesis::") for n in names):
            continue
        if not any(n.startswith(other_model + "::") for n in names):
            continue
        if len(contact.normal) != len(contact.wrench):
            invalid += 1
            continue
        for normal, wrench in zip(contact.normal, contact.wrench):
            # Both vectors use the Gazebo contact message's common frame.
            # Use one body only: the opposite body's force is not added again.
            force = wrench.body_1_wrench.force
            values = (normal.x, normal.y, normal.z, force.x, force.y, force.z)
            length = math.sqrt(normal.x**2 + normal.y**2 + normal.z**2)
            if not all(math.isfinite(v) for v in values) or length < 1e-12:
                invalid += 1
                continue
            total += abs((normal.x*force.x + normal.y*force.y + normal.z*force.z)/length)
            points += 1
    return total, points, invalid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--finger", choices=("all", "index", "thumb", "middle"), default="all")
    parser.add_argument("--object", default="contact_test_block", help="Exact external model name")
    parser.add_argument("--timeout", type=float, default=0.2)
    parser.add_argument("--csv", type=Path, help="Optional force recording")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout must be positive and finite")
    from gz.transport13 import Node
    from gz.msgs10.contacts_pb2 import Contacts
    from gz.msgs10.clock_pb2 import Clock
    import rclpy
    from std_msgs.msg import String

    fingers = ("thumb", "index", "middle") if args.finger == "all" else (args.finger,)
    lock = threading.Lock()
    clock = dict(stamp=None, changed=None)
    def empty():
        return dict(last=None, raw=0., smooth=0., stamp=None, points=0, invalid=0, samples=0)
    states = {finger: empty() for finger in fingers}

    def clock_cb(msg):
        stamp = msg.sim.sec*1_000_000_000 + msg.sim.nsec
        with lock:
            if stamp != clock["stamp"]:
                if clock["stamp"] is not None and stamp < clock["stamp"]:
                    for finger in fingers:
                        states[finger] = empty()
                clock.update(stamp=stamp, changed=time.monotonic())

    def callback_for(finger):
        def callback(msg):
            raw, points, invalid = normal_force(msg, args.object)
            stamp = msg.header.stamp.sec*1_000_000_000 + msg.header.stamp.nsec
            now = time.monotonic()
            with lock:
                s = states[finger]
                if s["stamp"] == stamp:
                    return
                reset = (s["stamp"] is None or stamp < s["stamp"] or s["last"] is None
                         or now-s["last"] > args.timeout or s["invalid"])
                dt = 0. if reset else (stamp-s["stamp"])/1e9
                alpha = 1. if reset else -math.expm1(-dt/0.05)
                smooth = raw if reset else s["smooth"]+alpha*(raw-s["smooth"])
                s.update(last=now, stamp=stamp, raw=raw, smooth=smooth,
                         points=points, invalid=invalid, samples=s["samples"]+1)
        return callback

    rclpy.init()
    ros = rclpy.create_node("gazebo_contact_feedback")
    publisher = ros.create_publisher(String, "/haptics/contact_forces", 10)
    gz = Node()
    callbacks = []
    recording = None
    try:
        for finger in fingers:
            cb = callback_for(finger)
            callbacks.append(cb)
            if not gz.subscribe(Contacts, f"/prosthesis/sensor/{finger}_fsr", cb):
                raise RuntimeError("Cannot subscribe to " + finger)
        if not gz.subscribe(Clock, "/clock", clock_cb):
            raise RuntimeError("Cannot subscribe to /clock")
        if args.csv:
            args.csv.parent.mkdir(parents=True, exist_ok=True)
            recording = args.csv.open("x", newline="")
            writer = csv.writer(recording)
            writer.writerow(("wall_monotonic_s", "sim_ns", "finger", "status",
                             "source_sim_ns", "age_ms", "raw_N", "filtered_N", "points"))
        print("ROS /haptics/contact_forces: JSON, normal force in N, 50 wall-Hz.")
        print("No motor commands, no BLE. Unavailable force = null, never a measured zero.")
        next_log = 0.
        while rclpy.ok():
            now = time.monotonic()
            with lock:
                snapshots = {f: s.copy() for f, s in states.items()}
                clk = clock.copy()
            running = clk["changed"] is not None and now-clk["changed"] < 0.5
            channels = {}
            for finger, s in snapshots.items():
                age = None if s["last"] is None else max(0., 1000*(now-s["last"]))
                if not running:
                    status = "PAUSED_OR_NO_CLOCK"
                elif age is None or age > args.timeout*1000:
                    status = "NO_RECENT_CONTACT"
                elif s["invalid"]:
                    status = "INVALID_FORCE_DATA"
                else:
                    status = "FRESH"
                valid = status == "FRESH"
                raw, filtered = (s["raw"], s["smooth"]) if valid else (None, None)
                channels[finger] = dict(status=status, valid=valid, source_sim_ns=s["stamp"],
                                       age_ms=age, raw_N=raw, filtered_N=filtered,
                                       points=s["points"] if valid else 0, samples=s["samples"])
                if recording:
                    writer.writerow((now, clk["stamp"], finger, status, s["stamp"], age,
                                     raw, filtered, s["points"] if valid else 0))
            payload = dict(version=1, wall_monotonic_s=now, sim_ns=clk["stamp"],
                           object=args.object, units="N", channels=channels)
            publisher.publish(String(data=json.dumps(payload, allow_nan=False)))
            if now >= next_log:
                print(" | ".join(f"{f}: " + (f"raw={c['raw_N']:.4f} filtered={c['filtered_N']:.4f} N"
                      if c["valid"] else c["status"]) for f, c in channels.items()), flush=True)
                if recording:
                    recording.flush()
                next_log = now+0.5
            rclpy.spin_once(ros, timeout_sec=0)
            time.sleep(0.02)
    except KeyboardInterrupt:
        pass
    finally:
        # No shutdown packet is relied upon: downstream consumers need a receive watchdog.
        for finger in fingers:
            gz.unsubscribe(f"/prosthesis/sensor/{finger}_fsr")
        gz.unsubscribe("/clock")
        if recording:
            recording.close()
        ros.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
        print("Reader stopped; downstream consumers must expire old messages.")


if __name__ == "__main__":
    main()
