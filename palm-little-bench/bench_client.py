"""Profiles, serial link and recordings for the PALM/LITTLE bench."""
import csv
from collections import deque
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import secrets
import tempfile
import threading
import time

import serial

ROOT = Path(__file__).resolve().parent
FIRMWARE = "stm32-palm-little-bench/1"
AXES = ("palm", "little")
STATES = ("disarmed", "armed", "moving", "holding", "fault")
PROFILE_FILE = ROOT / "profiles.json"
RECORDINGS = ROOT / "recordings"
PWM_MAX_PERCENT = 100

# Label, initial value and range. Empty limits require a measurement on the bench.
FIELDS = {
    "pwm": ("PWM max (%)", 5, 0, PWM_MAX_PERCENT),
    "min_deg": ("Angle min (°)", None, -36000, 0),
    "max_deg": ("Angle max (°)", None, 0, 36000),
    "speed": ("Vitesse (°/s)", 18, .01, 1000),
    "acceleration": ("Accélération (°/s²)", 9, .01, 10000),
    "ppr": ("Périodes par tour moteur", 12, 1, 10000),
    "ratio": ("Rapport de réduction", 61, 1, 1000),
    "encoder_sign": ("Sens encodeur (+1 / −1)", 1, -1, 1),
    "polarity": ("Sens moteur (+1 / −1)", 1, -1, 1),
    "kp": ("Kp (%/°)", 4, 0, 1000),
    "ki": ("Ki (%/(°·s))", 0, 0, 1000),
    "kd": ("Kd (%·s/°)", 0, 0, 1000),
    "integral_limit": ("Limite intégrale (% PWM)", 2, 0, 50),
    "derivative_tau": ("Filtre de dérivée (s)", .02, 0, 10),
    "tolerance": ("Tolérance d’arrivée (°)", .5, 0, 1000),
    "hold_error": ("Écart max en maintien (°)", 3, 0, 1000),
    "hold_ms": ("Délai d’écart en maintien (ms)", 1000, 50, 60000),
    "stall_distance": ("Progression min (°)", .25, 0, 1000),
    "stall_ms": ("Délai de blocage (ms)", 1500, 50, 60000),
    "move_ms": ("Délai de déplacement (ms)", 30000, 1000, 120000),
}
BASIC_FIELDS = ("pwm", "min_deg", "max_deg", "speed", "acceleration")
INTEGER_FIELDS = ("ppr", "encoder_sign", "polarity", "hold_ms", "stall_ms", "move_ms")
SETTINGS_ORDER = ("min_deg", "max_deg", "pwm", "speed", "acceleration", "kp", "ki", "kd",
                  "integral_limit", "derivative_tau", "tolerance", "hold_error", "stall_distance",
                  "hold_ms", "stall_ms", "move_ms", "polarity")
CSV_FIELDS = ("host_utc", "elapsed_s", "t_ms", "axis", "selected", "state", "fault", "fault_axis",
              "counts", "position_deg", "velocity_deg_s", "target_deg", "goal_deg", "pwm_percent")


def number(value):
    try:
        result = float(str(value).strip().replace(",", "."))
        if math.isfinite(result):
            return result
    except (TypeError, ValueError):
        pass
    raise ValueError("Saisissez un nombre fini.")


def default_profiles():
    return {axis: {key: field[1] for key, field in FIELDS.items()} for axis in AXES}


def validate_profile(values):
    profile = {}
    for key, (label, default, lower, upper) in FIELDS.items():
        value = values.get(key, default)
        if default is None and (value is None or (isinstance(value, str) and not value.strip())):
            profile[key] = None
            continue
        try:
            value = number(value)
        except ValueError:
            raise ValueError(f"{label} doit être un nombre fini.") from None
        if key in INTEGER_FIELDS:
            if value != int(value):
                raise ValueError(f"{label} doit être un entier.")
            value = int(value)
        if key == "pwm":
            value = min(upper, max(lower, value))
        elif not lower <= value <= upper:
            raise ValueError(f"{label} doit être compris entre {lower:g} et {upper:g}.")
        profile[key] = value
    for key in ("encoder_sign", "polarity"):
        if profile[key] not in (-1, 1):
            raise ValueError(f"{FIELDS[key][0]} doit valoir +1 ou −1.")
    minimum, maximum = profile["min_deg"], profile["max_deg"]
    if minimum is not None and maximum is not None and minimum >= maximum:
        raise ValueError("L’angle min doit être inférieur à l’angle max.")
    if profile["kp"] + profile["ki"] + profile["kd"] <= 0:
        raise ValueError("Au moins un gain PID doit être positif.")
    resolution = 360 / (4 * profile["ppr"] * profile["ratio"])
    if min(profile["tolerance"], profile["stall_distance"]) < resolution:
        raise ValueError(f"La tolérance et la progression min doivent atteindre un compte ({resolution:.4g}°).")
    if profile["hold_error"] < profile["tolerance"]:
        raise ValueError("L’écart max en maintien doit atteindre la tolérance d’arrivée.")
    return profile


def load_profiles(path=PROFILE_FILE):
    try:
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return default_profiles()
    if not isinstance(data, dict) or any(not isinstance(data.get(axis), dict) for axis in AXES):
        raise ValueError("Le fichier doit contenir les profils PALM et LITTLE.")
    profiles = {}
    for axis in AXES:
        try:
            profiles[axis] = validate_profile(data[axis])
        except ValueError as error:
            raise ValueError(f"{axis.upper()} · {error}") from error
    return profiles


def save_profiles(profiles, path=PROFILE_FILE):
    data = {axis: validate_profile(profiles[axis]) for axis in AXES}
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".profiles-", suffix=".tmp",
                                         mode="w", encoding="utf-8", delete=False) as handle:
            tmp = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def encoder_command(axis, profile):
    return f"encoder {axis} {profile['ppr']} {profile['ratio']:.9g} {profile['encoder_sign']}"


def settings_command(axis, profile):
    if any(profile[key] is None for key in ("min_deg", "max_deg")):
        raise ValueError("Renseignez les deux limites de course.")
    values = " ".join(format(profile[key], ".9f" if key == "pwm" else ".9g") for key in SETTINGS_ORDER)
    return f"settings {axis} {values}"


def parse_packet(line):
    packet = json.loads(line)
    if not isinstance(packet, dict) or packet.get("firmware") != FIRMWARE:
        raise ValueError("Firmware incorrect. Utilisez palm-little-bench.elf.")
    if packet.get("type") == "reply":
        if (type(packet.get("id")) is not int or not 0 <= packet["id"] <= 0xffffffff
                or type(packet.get("ok")) is not bool or not isinstance(packet.get("message"), str)):
            raise ValueError("Accusé de réception invalide.")
        return packet
    if (packet.get("type") != "sample" or packet.get("axis") not in ("", *AXES)
            or packet.get("state") not in STATES or type(packet.get("t_ms")) is not int
            or not 0 <= packet["t_ms"] <= 0xffffffff or not isinstance(packet.get("fault"), str)
            or packet.get("fault_axis") not in ("", *AXES)):
        raise ValueError("Trame de mesures invalide.")

    def validate_number(obj, key, optional=False):
        value = obj[key]
        if optional and value is None:
            return
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"Mesure invalide ({key}).")

    for key in ("target_deg", "goal_deg"):
        validate_number(packet, key, optional=packet["state"] not in ("moving", "holding"))
    for axis in AXES:
        motor = packet.get(axis)
        if (not isinstance(motor, dict) or type(motor.get("counts")) is not int
                or any(type(motor.get(key)) is not bool for key in ("valid", "observed", "zeroed", "configured"))):
            raise ValueError("Mesures encodeur invalides.")
        validate_number(motor, "position_deg", optional=not (motor["valid"] and motor["zeroed"]))
        validate_number(motor, "velocity_deg_s", optional=not motor["valid"])
        validate_number(motor, "pwm_percent")
        if (abs(motor["pwm_percent"]) > PWM_MAX_PERCENT
                or (axis != packet["axis"] and motor["pwm_percent"] != 0)):
            raise ValueError("PWM incohérent avec l’axe actif.")
    if packet["state"] in ("armed", "moving", "holding"):
        if not packet["axis"] or packet["fault"] or not packet[packet["axis"]]["zeroed"]:
            raise ValueError("État d’armement incohérent.")
    return packet


class CommandRejected(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


class SerialLink:
    """One reader, numbered replies and a dead-man heartbeat tied to telemetry."""
    def __init__(self, port, *, transport=None, recording_dir=RECORDINGS):
        self.port = transport if transport is not None else serial.Serial(
            port, 115200, timeout=.03, write_timeout=.15)
        self.recording_dir = recording_dir
        self.recording_path = None
        self.closed = threading.Event()
        self.heartbeat = threading.Event()
        self.lock = threading.Lock()
        self.condition = threading.Condition()
        self.command_lock = threading.Lock()
        self.counter = 1 + secrets.randbelow(1 << 30)
        self.waiting = None
        self.reply = None
        self.latest = None
        self.samples = deque(maxlen=2400)
        self.sample_index = 0
        self.failure = None
        self.verified = False
        self.recording = None
        self.origin = time.monotonic()
        self.reader = threading.Thread(target=self._run, name="palm-little-serial", daemon=True)

    def start(self, axis, cancel=None):
        self.reader.start()
        self._wait_sample(0, cancel)
        # Release the firmware's discard mode after a framing error during
        # USB enumeration. Wait for a clean telemetry interval before hello.
        self._write(b"\n\n", cancel)
        with self.condition:
            previous = self.sample_index
        self._wait_sample(previous, cancel)
        self.command("hello", cancel)
        self.verified = True
        self.command("begin", cancel)
        self.heartbeat.set()
        self.command(f"select {axis}", cancel)
        if self.recording_dir is not None:
            self.recording_dir.mkdir(parents=True, exist_ok=True)
            path = self.recording_dir / f"palm_little_{datetime.now():%Y%m%d_%H%M%S_%f}.csv"
            with self.condition:
                self._check(cancel)
                self.recording = path.open("x", encoding="utf-8", newline="")
                self.recording_path = path
                self.writer = csv.DictWriter(self.recording, fieldnames=CSV_FIELDS)
                self.writer.writeheader()

    def _check(self, cancel=None):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        if self.closed.is_set():
            raise ConnectionError(self.failure or "Port série fermé.")

    def _wait_sample(self, previous, cancel):
        deadline = time.monotonic() + 1.5
        with self.condition:
            while self.sample_index <= previous:
                self._check(cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Aucune trame du banc reçue. Vérifiez le port ST-LINK.")
                self.condition.wait(min(.05, remaining))

    def _write(self, data, cancel=None):
        with self.lock:
            self._check(cancel)
            if self.port.write(data) != len(data):
                raise ConnectionError("Écriture série incomplète.")

    def _fail(self, reason):
        with self.lock:
            if not self.closed.is_set():
                self.failure = str(reason)
                self.closed.set()
                if self.verified:
                    try:
                        self.port.write(b"!\n")
                    except OSError:
                        pass
        with self.condition:
            self.condition.notify_all()

    def command(self, text, cancel=None):
        if not text or not text.isascii() or any(char in text for char in "\n\r!"):
            raise ValueError("Commande série invalide.")
        with self.command_lock:
            with self.condition:
                self.counter = self.counter % 0xffffffff + 1
                self.waiting, self.reply = self.counter, None
            line = f"{self.counter} {text}\n".encode("ascii")
            if len(line) > 256:
                raise ValueError("Commande série trop longue.")
            deadline = time.monotonic() + 1.5
            try:
                self._write(line, cancel)
                with self.condition:
                    while True:
                        self._check(cancel)
                        if self.reply:
                            reply, index = self.reply
                            if not reply["ok"]:
                                raise CommandRejected(reply["message"])
                            if self.sample_index > index:
                                return self.latest
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError(f"Réponse expirée ({text.split()[0]}).")
                        self.condition.wait(min(.05, remaining))
            except OSError as error:
                self._fail(error)
                raise
            finally:
                with self.condition:
                    self.waiting = None
                    self.reply = None

    def stop_now(self, emergency=False):
        if self.verified and not self.closed.is_set():
            try:
                self._write(b"!\n" if emergency else b"\n0 stop\n")
            except OSError as error:
                self._fail(error)

    def current(self):
        with self.condition:
            return self.latest

    def history(self):
        with self.condition:
            return list(self.samples)

    def _accept(self, packet):
        with self.condition:
            if packet["type"] == "reply":
                if self.waiting == packet["id"]:
                    self.reply = packet, self.sample_index
            else:
                self.latest = packet
                self.sample_index += 1
                timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
                elapsed = time.monotonic() - self.origin
                for axis in AXES:
                    selected = axis == packet["axis"]
                    row = {key: packet[axis][key] for key in ("counts", "position_deg", "velocity_deg_s", "pwm_percent")}
                    row.update(host_utc=timestamp, elapsed_s=round(elapsed, 3), t_ms=packet["t_ms"],
                               axis=axis.upper(), selected=int(selected), state=packet["state"],
                               fault=packet["fault"], fault_axis=packet["fault_axis"].upper(),
                               target_deg=packet["target_deg"] if selected else None,
                               goal_deg=packet["goal_deg"] if selected else None)
                    self.samples.append(row)
                    if self.recording is not None:
                        self.writer.writerow(row)
                if self.recording is not None:
                    self.recording.flush()
            self.condition.notify_all()

    def _run(self):
        buffer = bytearray()
        first = True
        last_sample = time.monotonic()
        next_ping = last_sample
        try:
            while not self.closed.is_set():
                now = time.monotonic()
                if self.heartbeat.is_set():
                    if now - last_sample > .7:
                        raise ConnectionError("Télémétrie interrompue.")
                    if now >= next_ping:
                        self._write(b"ping\n")
                        next_ping = now + .1
                data = self.port.read(max(1, min(2048, self.port.in_waiting)))
                for index, piece in enumerate(data.split(b"\n")):
                    if index:
                        if buffer:
                            if not first or buffer.lstrip().startswith(b"{"):
                                packet = parse_packet(buffer)
                                self._accept(packet)
                                if packet["type"] == "sample":
                                    last_sample = time.monotonic()
                            first = False
                        buffer.clear()
                    buffer.extend(piece)
                    if len(buffer) > 1024:
                        raise ValueError("Trame série trop longue.")
        except (OSError, ValueError, KeyError, OverflowError) as error:
            self._fail(error)
        finally:
            with self.condition:
                if self.recording is not None:
                    self.recording.close()
                    self.recording = None
                self.condition.notify_all()

    def close(self):
        self.stop_now()
        self.closed.set()
        if self.reader.ident is not None:
            self.reader.join(timeout=.4)
        self.port.close()


def read_recording(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = ("axis", "elapsed_s", "position_deg", "target_deg", "goal_deg", "pwm_percent")
        if not reader.fieldnames or not set(fields).issubset(reader.fieldnames):
            raise ValueError("Ce CSV ne correspond pas au format PALM/LITTLE.")
        rows = []
        for row in reader:
            if row["axis"] not in ("PALM", "LITTLE"):
                raise ValueError("Axe inconnu dans le CSV.")
            rows.append({**row, **{field: number(row[field]) if row[field] else None for field in fields[1:]}})
        return rows
