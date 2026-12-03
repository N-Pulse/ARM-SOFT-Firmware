#!/usr/bin/env python3
"""Interface du banc à un doigt, sur NUCLEO-G474RE et L298N."""
from concurrent.futures import ThreadPoolExecutor
from ctypes import c_float
from datetime import datetime
import math
from pathlib import Path
import queue
import tkinter as tk
from tkinter import filedialog, ttk

import serial
from serial.tools import list_ports

from motor_bench import CSVRecorder, SerialSession, draw_samples, read_csv


RECORDINGS = Path(__file__).resolve().parents[1] / "recordings"
ENCODER_LINES = 4096  # IEP3-4096, par canal et par tour moteur.
GEAR_RATIO = 202.71657754  # Rapport du 14GPT marqué 203:1. Vérifier sur le montage.
POSITION_TOLERANCE_DEG = 3
HOLD_ERROR_MS = 1000
MAX_SPEED_DEG_S = 250
MOTION_SPEED_DEG_S = 20.0
MOTION_ACCEL_DEG_S2 = 10.0
KP_PER_DEG = 15.0  # % PWM par degré d’écart.
KI_PER_DEG = 1.5  # % PWM par degré-seconde d’erreur cumulée.
KD_PER_DEG_S = 0.10  # % PWM par (°/s) de vitesse mesurée.
INTEGRAL_LIMIT_PWM_PERCENT = 25.0  # Contribution maximale du terme intégral, dans chaque sens.

STATES = {
    "disarmed": "Désarmé", "armed": "Armé", "moving": "En déplacement",
    "holding": "Maintien actif", "fault": "Défaut",
}
MESSAGES = {
    "requires_calibration_manual_rotation_and_zero": "Bougez le doigt à la main, revenez à l’ouverture et refaites le zéro.",
    "target_outside_limits": "La consigne dépasse la course configurée.",
    "invalid_profile": "Renseignez une vitesse et une accélération positives pour la rampe.",
    "profile_speed_above_limit": "La vitesse de rampe dépasse le seuil de coupure.",
    "profile_exceeds_move_timeout": "La trajectoire dépasse le délai disponible avec ces réglages.",
    "movement_in_progress": "Attendez la fin du déplacement avant d’envoyer un nouvel angle.",
    "hold_error_in_progress": "Le doigt est trop écarté de sa consigne. Relâchez la charge ou arrêtez.",
    "hold_error": "Écart sous charge trop grand. Le moteur est désarmé.",
    "stall": "Le déplacement a bloqué. Le moteur est désarmé.",
    "motion_timeout": "La consigne n’a pas été atteinte à temps. Le moteur est désarmé.",
    "communication_timeout": "Liaison interrompue. Le moteur est désarmé.",
    "encoder_invalid": "Signal encodeur indisponible. Le moteur est désarmé.",
    "position_limit": "Course dépassée. Le moteur est désarmé.",
    "position_outside_limits": "L’angle mesuré est hors de la course configurée.",
}


def number(text):
    try:
        value = float(text.strip().replace(",", "."))
        if math.isfinite(value):
            return value
    except ValueError:
        pass
    raise ValueError("Saisissez un nombre valide pour chaque angle ou réglage.")


def setup_commands(lower, upper, error, pwm, motion_speed=MOTION_SPEED_DEG_S,
                   motion_acceleration=MOTION_ACCEL_DEG_S2):
    if not -1e6 <= math.radians(lower) <= 0 <= math.radians(upper) <= 1e6 or lower >= upper:
        raise ValueError("Renseignez une course qui inclut le zéro et dont le minimum est inférieur au maximum.")
    if not POSITION_TOLERANCE_DEG <= error <= math.degrees(1000):
        raise ValueError(f"Vérifiez l’écart sous charge. Le minimum est {POSITION_TOLERANCE_DEG:g}°.")
    if not 0.001 <= pwm <= 100:
        raise ValueError("Le plafond PWM doit être compris entre 0,001 et 100 %.")
    if not 0 < motion_speed <= MAX_SPEED_DEG_S or c_float(math.radians(motion_speed)).value == 0:
        raise ValueError(f"La vitesse de rampe doit être positive et au plus {MAX_SPEED_DEG_S:g} °/s.")
    accel_rad = c_float(math.radians(motion_acceleration)).value
    if not 0 < accel_rad < math.inf:
        raise ValueError("Renseignez une accélération positive pour la rampe.")
    # Match the firmware's float subtraction when using the full travel as the step limit.
    minimum, maximum = (c_float(math.radians(angle)).value for angle in (lower, upper))
    span = c_float(maximum - minimum).value
    if span < 1e-7:
        raise ValueError("La course est trop petite pour le banc.")
    speed = math.radians(MAX_SPEED_DEG_S)
    count_limit = math.ceil(ENCODER_LINES * 4 * GEAR_RATIO * MAX_SPEED_DEG_S / 360 * 0.05)
    stall_pwm = min(2, max(0.001, pwm / 2))
    travel_deg = math.degrees(span)
    peak_speed = min(motion_speed, math.sqrt(travel_deg * motion_acceleration))
    travel_s = peak_speed / motion_acceleration + travel_deg / peak_speed
    move_ms = min(60000, max(10000, math.ceil(travel_s * 1000 + 2000)))
    return (
        f"limits {minimum:.9g} {maximum:.9g} {span:.9g} {speed:.9g} {move_ms}",
        f"pid {math.degrees(KP_PER_DEG):.9g} {math.degrees(KI_PER_DEG):.9g} {math.degrees(KD_PER_DEG_S):.9g} "
        f"{min(INTEGRAL_LIMIT_PWM_PERCENT, pwm):.9g} 0.02 {pwm:.9g} {math.radians(POSITION_TOLERANCE_DEG):.9g}",
        f"safety {count_limit} {stall_pwm:.9g} {math.radians(0.05):.9g} 1500 {math.radians(0.5):.9g}",
        f"hold_limits {math.radians(error):.9g} {HOLD_ERROR_MS}",
        "ack wiring",
    )


def open_session(port):
    RECORDINGS.mkdir(exist_ok=True)
    path = RECORDINGS / f"doigt-{datetime.now():%Y%m%d-%H%M%S-%f}.csv"
    recorder = CSVRecorder(path, degrees=True)
    session = None
    try:
        connection = serial.Serial(port, 115200, timeout=0.02, write_timeout=0.2)
        session = SerialSession(connection, recorder)
        session.start()
        status = session.snapshot()
        if (status.get("firmware") != "stm32-motor-bench/1" or "goal_rad" not in status or
                "hold_error_ms" not in status.get("configuration", {})):
            raise RuntimeError("Vérifiez le port ST-LINK et flashez le firmware du banc avec rampe.")
        if status["armed"]:
            session.command("stop")
        session.command("stream on 20")
        return session, path
    except Exception:
        if session:
            session.close(emergency=False)
        recorder.close()
        raise


class FingerCurves:
    def __init__(self, bench):
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
        from matplotlib.figure import Figure

        self.bench = bench
        self.live = True
        self.rendered = None
        self.origin_ms = None
        self.window = tk.Toplevel(bench.root)
        self.window.title("Courbes du banc doigt")
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        bar = ttk.Frame(self.window, padding=6)
        bar.pack(fill="x")
        ttk.Button(bar, text="Direct", command=self.follow).pack(side="left")
        ttk.Button(bar, text="Ouvrir un CSV", command=self.open_csv).pack(side="left", padx=6)
        self.info = tk.StringVar(master=self.window)
        ttk.Label(self.window, textvariable=self.info, padding=(6, 2)).pack(side="bottom", anchor="w")

        figure = Figure(figsize=(8, 6), layout="constrained")
        self.axes = figure.subplots(4, 1, sharex=True)
        self.canvas = FigureCanvasTkAgg(figure, master=self.window)
        NavigationToolbar2Tk(self.canvas, self.window)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.refresh()

    def close(self):
        self.window.after_cancel(self.timer)
        self.window.destroy()
        self.bench.curves = None

    def follow(self):
        self.live = True
        self.rendered = None

    def open_csv(self):
        path = filedialog.askopenfilename(parent=self.window, title="Ouvrir un enregistrement",
                                          initialdir=RECORDINGS if RECORDINGS.is_dir() else None,
                                          filetypes=[("Enregistrements CSV", "*.csv")])
        if not path:
            return
        try:
            samples = read_csv(path)
        except (OSError, TypeError, ValueError) as exc:
            self.info.set(f"Lecture du CSV impossible ({exc}).")
            return
        self.live = False
        self.draw(samples, Path(path).name)

    def show_latest_recording(self):
        for path in sorted(RECORDINGS.glob("doigt-*.csv"), reverse=True):
            try:
                samples = read_csv(path)
            except (OSError, TypeError, ValueError):
                continue
            if samples:
                self.draw(samples, path.name)
                return
        self.draw([], "Aucun enregistrement")

    def refresh(self):
        if self.live:
            session = self.bench.session
            if session:
                samples = session.sample_copy(limit=2400)
                key = (session, samples[-1]["t_ms"] if samples else None)
                if key != self.rendered:
                    same_session = self.rendered is not None and self.rendered[0] is session
                    start_s = 0.0
                    if samples:
                        first_ms = samples[0]["t_ms"]
                        if not same_session or self.origin_ms is None:
                            self.origin_ms = first_ms
                        start_s = ((first_ms - self.origin_ms) & 0xFFFFFFFF) / 1000.0
                    self.draw(samples, "Direct · derniers relevés", keep_view=same_session, start_s=start_s)
                    self.rendered = key
            elif self.rendered != (None, None):
                self.show_latest_recording()
                self.rendered = (None, None)
        self.timer = self.window.after(750, self.refresh)

    def draw(self, samples, label, *, keep_view=False, start_s=0.0):
        # Keep the toolbar's zoom/pan when another batch of live samples arrives.
        xaxis = self.axes[-1]
        xlim = xaxis.get_xlim() if keep_view and not xaxis.get_autoscalex_on() else None
        ylimits = [axis.get_ylim() if keep_view and not axis.get_autoscaley_on() else None for axis in self.axes]
        times = draw_samples(self.axes, samples, degrees=True, start_s=start_s)
        previous_fault, last_fault = "none", ""
        for elapsed, sample in zip(times, samples):
            fault = sample.get("fault") or "none"
            if fault != "none" and fault != previous_fault:
                for axis in self.axes:
                    axis.axvline(elapsed, color="#b42324", linestyle="--", alpha=0.75)
                last_fault = f" · Défaut relevé à {elapsed:.2f} s ({fault})"
            previous_fault = fault
        if xlim is not None:
            xaxis.set_xlim(xlim)
        for axis, ylim in zip(self.axes, ylimits):
            if ylim is not None:
                axis.set_ylim(ylim)
        self.info.set(label + (last_fault if samples else " · Aucune mesure"))
        self.canvas.draw_idle()


class FingerBench:
    def __init__(self, root):
        self.root = root
        self.session = None
        self.work = None
        self.curves = None
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.closing = False
        self.arm_requested = False
        self.profile_loaded = self.zero_ready = False

        root.title("Banc d’essai du doigt")
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=16)
        frame.pack(fill="both", expand=True)
        connection = ttk.Frame(frame)
        connection.pack(fill="x", pady=(0, 10))
        ttk.Label(connection, text="Port ST-LINK").pack(side="left")
        self.ports = ttk.Combobox(connection, state="readonly", width=12, postcommand=self.refresh_ports)
        self.ports.pack(side="left", padx=8)
        self.connect_button = ttk.Button(connection, text="Connecter", command=self.connect)
        self.connect_button.pack(side="left")
        self.state = tk.StringVar(value="Déconnecté")
        ttk.Label(connection, textvariable=self.state, font=("", 11, "bold")).pack(side="right")

        prep = ttk.LabelFrame(frame, text="Préparation", padding=8)
        prep.pack(fill="x")
        self.sign = ttk.Combobox(prep, state="readonly", width=9, values=("Normal", "Inversé"))
        self.sign.set("Normal")
        self.sign.bind("<<ComboboxSelected>>", self.reset_preparation)
        ttk.Label(prep, text="Sens encodeur").grid(row=0, column=0, padx=4)
        self.sign.grid(row=0, column=1, padx=4)
        self.calibrate_button = ttk.Button(prep, text="Charger l’encodeur", command=self.calibrate)
        self.calibrate_button.grid(row=0, column=2, padx=4)
        self.zero_button = ttk.Button(prep, text="Définir 0° doigt ouvert", command=self.zero)
        self.zero_button.grid(row=0, column=3, padx=4)
        self.checked = tk.BooleanVar()
        ttk.Checkbutton(prep, text="Montage vérifié et alimentation limitée en courant",
                        variable=self.checked).grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))

        settings = ttk.LabelFrame(frame, text="Réglages avant armement", padding=8)
        settings.pack(fill="x", pady=8)
        self.settings = []
        for index, (label, default) in enumerate((
            ("Minimum (°)", "-2"), ("Maximum (°)", "120"), ("Écart sous charge (°)", "5"), ("PWM max (%)", "80"),
            ("Vitesse rampe (°/s)", f"{MOTION_SPEED_DEG_S:g}"),
            ("Accélération (°/s²)", f"{MOTION_ACCEL_DEG_S2:g}"),
        )):
            row, column = divmod(index, 4)
            ttk.Label(settings, text=label).grid(row=row * 2, column=column, sticky="w", padx=5, pady=(4, 0))
            entry = ttk.Entry(settings, width=11)
            entry.insert(0, default)
            entry.grid(row=row * 2 + 1, column=column, sticky="w", padx=5, pady=(3, 0))
            self.settings.append(entry)

        controls = ttk.LabelFrame(frame, text="Angle de sortie du réducteur", padding=8)
        controls.pack(fill="x")
        self.readout = tk.StringVar(value="Mesuré —     Consigne —     Écart —     PWM —")
        ttk.Label(controls, textvariable=self.readout, font=("", 11)).pack(anchor="w", pady=(0, 8))
        row = ttk.Frame(controls)
        row.pack(fill="x")
        self.arm_button = ttk.Button(row, text="Armer", command=self.arm)
        self.arm_button.pack(side="left", padx=(0, 8))
        self.angle = ttk.Entry(row, width=8)
        self.angle.insert(0, "0")
        self.angle.pack(side="left")
        ttk.Label(row, text="°").pack(side="left", padx=3)
        self.move_button = ttk.Button(row, text="Aller à l’angle", command=self.move)
        self.move_button.pack(side="left", padx=4)
        self.stop_button = ttk.Button(row, text="Arrêter", command=self.stop)
        self.stop_button.pack(side="left", padx=4)
        self.clear_button = ttk.Button(row, text="Effacer le défaut", command=lambda: self.send("clear_fault"))
        self.clear_button.pack(side="left", padx=4)
        ttk.Button(row, text="Courbes", command=self.show_curves).pack(side="left", padx=4)

        self.message = tk.StringVar(value="Choisissez le port puis cliquez sur Connecter.")
        self.log_path = tk.StringVar()
        ttk.Label(frame, textvariable=self.message, wraplength=520).pack(anchor="w", pady=(10, 4))
        ttk.Label(frame, textvariable=self.log_path).pack(anchor="w")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh_ports()
        self.poll()

    def reset_preparation(self, _event=None):
        self.profile_loaded = self.zero_ready = False

    def refresh_ports(self):
        ports = [port.device for port in list_ports.comports()]
        current = self.ports.get()
        self.ports["values"] = ports
        if current not in ports:
            self.ports.set(ports[0] if ports else "")

    def start(self, action, success):
        self.work = self.worker.submit(action), success
        self.render("busy")

    def commands(self, commands, success):
        session = self.session

        def run():
            for command in commands:
                session.command(command)

        self.start(run, lambda _: success())

    def connect(self):
        if self.session:
            self.disconnect()
        elif self.ports.get():
            self.log_path.set("")
            self.message.set("Connexion au banc…")
            port = self.ports.get()
            self.start(lambda: open_session(port), self.connected)
        else:
            self.message.set("Branchez la Nucleo en USB puis sélectionnez son port ST-LINK.")

    def connected(self, result):
        self.session, path = result
        self.log_path.set(f"CSV  recordings/{path.name}")
        self.reset_preparation()
        self.checked.set(False)
        self.message.set("Puissance moteur coupée, chargez l’encodeur.")

    def disconnect(self):
        session, self.session = self.session, None
        self.reset_preparation()
        self.arm_requested = False

        def release():
            try:
                session.close(emergency=False)
            finally:
                session.recorder.close()

        self.start(release, lambda _: None)

    def calibrate(self):
        self.reset_preparation()
        sign = -1 if self.sign.get() == "Inversé" else 1

        def done():
            self.profile_loaded = True
            self.message.set("Bougez le doigt à la main. Vérifiez le sens, ouvrez le doigt puis définissez 0°.")

        self.commands((f"calibrate {ENCODER_LINES} 4 {GEAR_RATIO:.9g} {sign} motor",), done)

    def zero(self):
        self.zero_ready = False

        def done():
            self.zero_ready = True
            self.message.set("Zéro défini. Renseignez la course, vérifiez le montage puis armez.")

        self.commands(("zero", "verify encoder"), done)

    def arm(self):
        if not self.checked.get():
            self.message.set("Confirmez que le montage et la limitation de courant sont vérifiés.")
            return
        try:
            commands = setup_commands(*(number(entry.get()) for entry in self.settings))
        except ValueError as exc:
            self.message.set(str(exc))
            return
        self.arm_requested = True

        def done():
            if self.arm_requested:
                self.send("arm")
            self.arm_requested = False

        self.commands(commands, done)

    def send(self, command):
        try:
            self.session.send(command)
        except OSError as exc:
            self.message.set(str(exc))

    def move(self):
        try:
            angle = number(self.angle.get())
            speed, acceleration = (number(entry.get()) for entry in self.settings[-2:])
        except ValueError as exc:
            self.message.set(str(exc))
            return
        self.send(f"hold {math.radians(angle):.9g} {math.radians(speed):.9g} {math.radians(acceleration):.9g}")

    def stop(self):
        self.arm_requested = False
        if self.session:
            self.send("stop")

    def show_curves(self):
        if self.curves:
            self.curves.window.lift()
            return
        try:
            self.curves = FingerCurves(self)
        except ImportError:
            self.message.set("Installez Matplotlib dans l’environnement Python du banc pour afficher les courbes.")

    def close(self):
        self.closing = True
        self.stop()
        if self.curves:
            self.curves.close()

    def poll(self):
        if self.work and self.work[0].done():
            job, success = self.work
            self.work = None
            try:
                success(job.result())
            except Exception as exc:
                self.arm_requested = False
                self.message.set(MESSAGES.get(str(exc), str(exc)))
        if self.closing and self.work is None:
            if self.session:
                self.disconnect()
            else:
                self.worker.shutdown(wait=False)
                self.root.destroy()
                return
        state = "disconnected"
        if self.session:
            self.read_events()
            sample, _ = self.session.current()
            if sample:
                state = sample["state"]
                values = [f"{math.degrees(sample[key]):.2f}°" if sample[key] is not None else "—"
                          for key in ("position_rad", "target_rad", "error_rad")]
                self.readout.set(f"Mesuré {values[0]}     Consigne {values[1]}     Écart {values[2]}"
                                 f"     PWM {sample['pwm_percent']:.1f} %")
            if self.session.stop_event.is_set() and self.work is None:
                self.message.set(f"Liaison interrompue. {self.session.failure or ''}")
                self.disconnect()
                state = "disconnected"
        self.render(state)
        self.root.after(75, self.poll)

    def read_events(self):
        while True:
            try:
                event = self.session.events.get_nowait()
            except queue.Empty:
                return
            if event["type"] == "fault":
                self.arm_requested = False
                self.reset_preparation()
                self.checked.set(False)
                self.message.set(MESSAGES.get(event["message"], f"Défaut {event['message']}"))
            elif event["type"] == "reply":
                command = event["command"]
                if not event["ok"]:
                    self.message.set(MESSAGES.get(event["message"], event["message"]))
                elif command == "arm":
                    self.message.set("Armé. Saisissez l’angle à atteindre et à maintenir.")
                elif command == "stop":
                    self.message.set("Moteur désarmé.")
                elif command == "hold":
                    self.message.set("Consigne envoyée. Le moteur restera armé en position.")
                elif command == "clear_fault":
                    self.message.set("Défaut effacé. Rechargez l’encodeur et refaites le zéro.")

    def render(self, state):
        connected = self.session is not None
        disarmed = state == "disarmed"
        ready = self.work is None and not self.closing
        self.connect_button.configure(text="Déconnecter" if connected else "Connecter")
        self.ports.configure(state="readonly" if ready and not connected else "disabled")
        self.sign.configure(state="readonly" if ready and disarmed else "disabled")
        for entry in self.settings:
            entry.configure(state="normal" if ready and (disarmed or not connected) else "disabled")
        for button, enabled in (
            (self.connect_button, ready), (self.calibrate_button, ready and disarmed),
            (self.zero_button, ready and disarmed and self.profile_loaded),
            (self.arm_button, ready and disarmed and self.zero_ready),
            (self.move_button, ready and state in ("armed", "holding")),
            (self.stop_button, connected and not self.closing),
            (self.clear_button, ready and state == "fault"),
        ):
            button.configure(state="normal" if enabled else "disabled")
        self.state.set(STATES.get(state, "Déconnecté" if not connected else "Connecté"))
        if not connected:
            self.readout.set("Mesuré —     Consigne —     Écart —     PWM —")


if __name__ == "__main__":
    window = tk.Tk()
    FingerBench(window)
    window.mainloop()
