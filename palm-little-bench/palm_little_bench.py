"""Interface du banc PALM/LITTLE pour la NUCLEO-G474RE et le L298N."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from serial.tools import list_ports

from bench_client import (AXES, BASIC_FIELDS, FIELDS, Cancelled, SerialLink, default_profiles,
                          encoder_command, load_profiles, number, read_recording, save_profiles,
                          settings_command, validate_profile)


AXIS_DISPLAY_ORDER = ("little", "palm")
STATE = {"disarmed": "Désarmé", "armed": "Armé", "moving": "En mouvement",
         "holding": "Maintien actif", "fault": "Défaut"}
MESSAGE = {
    "estop": "Arrêt d’urgence mémorisé. Vérifiez le montage avant d’effacer le défaut.",
    "stall": "Progression insuffisante. Le moteur a été libéré.",
    "hold_error": "Écart trop grand en maintien. Le moteur a été libéré.",
    "motion_timeout": "Délai de déplacement dépassé. Le moteur a été libéré.",
    "position_limit": "La position mesurée a dépassé la course configurée.",
    "communication_timeout": "Liaison PC interrompue. Les sorties ont été coupées.",
    "encoder_invalid": "Retour encodeur invalide. Vérifiez le câblage et refaites le zéro.",
    "clear_fault_first": "Effacez le défaut avant de reprendre la préparation.",
    "verify_encoder_first": "Le firmware installé exige encore un mouvement. Flashez la version actuelle du banc.",
    "zero_required": "Définissez le zéro du doigt avant d’armer.",
    "load_encoder_first": "Chargez le profil encodeur du doigt.",
    "apply_settings_first": "Appliquez les réglages du doigt avant de l’armer.",
    "requires_disarmed": "Arrêtez le moteur avant de modifier les réglages.",
    "requires_arm": "Armez le doigt avant de lui envoyer un angle.",
    "wrong_axis": "La commande ne correspond pas au doigt sélectionné sur le STM32.",
    "movement_in_progress": "Attendez l’arrivée ou cliquez sur Arrêter.",
    "hold_error_in_progress": "Le doigt est écarté de sa consigne. Relâchez la charge ou arrêtez.",
    "target_outside_travel": "La cible est hors de la course configurée.",
    "position_outside_travel": "La position actuelle est hors de la course configurée.",
    "profile_exceeds_move_timeout": "La rampe dépasse le délai de déplacement réglé.",
    "invalid_travel": "La course doit inclure le zéro et l’angle min doit être inférieur à l’angle max.",
    "invalid_settings": "Le STM32 a refusé les réglages. Vérifiez les valeurs avancées.",
    "hardware_not_ready": "La carte n’a pas pu activer le driver. Vérifiez la liaison et les encodeurs.",
    "pending_hardware_fault": "Le défaut matériel vient de se produire. Vérifiez sa cause et réessayez.",
}


def display(value, suffix="", precision=2):
    return "—" if value is None else f"{value:.{precision}f}{suffix}".replace(".", ",")


def field_text(value):
    return "" if value is None else format(value, ".9g").replace(".", ",")


class Curves:
    def __init__(self, root, history, axis):
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure

        self.window = tk.Toplevel(root)
        self.window.title("Courbes PALM / LITTLE")
        self.window.geometry("860x610")
        self.history = history
        self.offline = None
        self.axis = tk.StringVar(self.window, value=axis.upper())
        self.source = tk.StringVar(self.window, value="Mesures de la session")
        header = ttk.Frame(self.window, padding=8)
        header.pack(fill="x")
        ttk.Combobox(header, textvariable=self.axis, values=[axis.upper() for axis in AXIS_DISPLAY_ORDER],
                     state="readonly", width=9).pack(side="left")
        ttk.Button(header, text="Ouvrir un CSV", command=self.open_csv).pack(side="left", padx=6)
        ttk.Button(header, text="Session", command=self.live).pack(side="left")
        ttk.Label(header, textvariable=self.source).pack(side="left", padx=10)
        figure = Figure(figsize=(8, 5), dpi=100, layout="constrained")
        self.position, self.pwm = figure.subplots(2, 1, sharex=True, height_ratios=(2, 1))
        self.canvas = FigureCanvasTkAgg(figure, master=self.window)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.last_frame = None
        self.timer = self.window.after(0, self.refresh)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

    def close(self):
        self.window.after_cancel(self.timer)
        self.window.destroy()

    def open_csv(self):
        path = filedialog.askopenfilename(parent=self.window, filetypes=[("Mesures CSV", "*.csv")])
        if path:
            try:
                self.offline = read_recording(path)
            except (OSError, ValueError) as error:
                messagebox.showerror("Courbes", str(error), parent=self.window)
                return
            self.source.set(Path(path).name)
            self.last_frame = None

    def live(self):
        self.offline = None
        self.source.set("Mesures de la session")
        self.last_frame = None

    def refresh(self):
        rows = self.offline if self.offline is not None else self.history()
        data = [row for row in rows if row["axis"] == self.axis.get() and row["elapsed_s"] is not None]
        frame = (self.axis.get(), len(data), data[-1]["elapsed_s"] if data else None)
        if frame != self.last_frame:
            self.last_frame = frame
            self.position.clear()
            self.pwm.clear()
            times = [row["elapsed_s"] for row in data]
            for key, label, color in (("position_deg", "Angle mesuré", "#185ca4"),
                                       ("target_deg", "Consigne", "#a25111"),
                                       ("goal_deg", "Destination", "#637084")):
                self.position.plot(times, [row[key] for row in data], label=label, color=color)
            self.pwm.plot(times, [row["pwm_percent"] for row in data], color="#25745b")
            last_fault = ""
            for row in data:
                fault = row.get("fault", "") if row.get("fault_axis") == self.axis.get() else ""
                if fault and fault != last_fault:
                    for axes in (self.position, self.pwm):
                        axes.axvline(row["elapsed_s"], color="#b52234", linestyle=":", alpha=.75)
                last_fault = fault
            self.position.set_ylabel("Angle (°)")
            self.position.legend(loc="upper left")
            self.pwm.set_ylabel("PWM (%)")
            self.pwm.set_xlabel("Temps (s)")
            for axes in (self.position, self.pwm):
                axes.grid(alpha=.2)
            self.canvas.draw_idle()
        self.timer = self.window.after(500, self.refresh)


class App:
    def __init__(self, root, port=None):
        self.root = root
        self.link = None
        self.pending = None
        self.last_history = []
        self.advanced = None
        self.curves = None
        self.closing = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="palm-little-command")
        self.axis = AXIS_DISPLAY_ORDER[0]
        self.axis_choice = tk.StringVar(root, value=self.axis)
        self.port = tk.StringVar(root, value=port or "")
        self.status = tk.StringVar(root, value="Choisissez le port USB ST-LINK.")
        self.feedback = tk.StringVar(root, value="")
        self.recording = tk.StringVar(root, value="")
        self.angle = tk.StringVar(root, value="0")
        self.supply_checked = tk.BooleanVar(root, value=False)
        self.live = {axis: tk.StringVar(root) for axis in AXES}
        self.fields = {key: tk.StringVar(root) for key in FIELDS}
        self.drafts = {}
        try:
            self.saved_profiles = load_profiles()
        except (OSError, ValueError) as error:
            self.saved_profiles = default_profiles()
            self.feedback.set(f"Profils illisibles · valeurs initiales chargées. {error}")
        self.basic_entries = []
        self.axis_buttons = []
        self.build()
        self.set_axis(self.axis)
        self.refresh_ports()
        self.poll()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def build(self):
        self.root.title("Banc PALM / LITTLE")
        self.root.minsize(820, 590)
        style = ttk.Style(self.root)
        style.configure("Title.TLabel", font=("TkDefaultFont", 20, "bold"))
        style.configure("Axis.TRadiobutton", padding=(16, 7), font=("TkDefaultFont", 11, "bold"))
        style.configure("Emergency.TButton", foreground="#a41c2d")
        page = ttk.Frame(self.root, padding=14)
        page.pack(fill="both", expand=True)
        ttk.Label(page, text="Banc PALM / LITTLE", style="Title.TLabel").pack(anchor="w", pady=(0, 8))

        connection = ttk.Frame(page)
        connection.pack(fill="x", pady=(0, 10))
        ttk.Label(connection, text="Port ST-LINK").pack(side="left")
        self.ports = ttk.Combobox(connection, textvariable=self.port, width=19, state="readonly")
        self.ports.pack(side="left", padx=6)
        self.refresh_button = ttk.Button(connection, text="Actualiser", command=self.refresh_ports)
        self.refresh_button.pack(side="left")
        self.connect_button = ttk.Button(connection, text="Connecter", command=self.connect)
        self.connect_button.pack(side="left", padx=6)
        ttk.Button(connection, text="Courbes / CSV", command=self.show_curves).pack(side="right")

        live = ttk.Frame(page)
        live.pack(fill="x", pady=(0, 8))
        for i, axis in enumerate(AXIS_DISPLAY_ORDER):
            card = ttk.LabelFrame(live, text=axis.upper(), padding=8)
            card.grid(row=0, column=i, sticky="ew", padx=(0, 6) if i == 0 else (6, 0))
            live.columnconfigure(i, weight=1, uniform="axis")
            ttk.Label(card, textvariable=self.live[axis], justify="left").pack(anchor="w")

        controls = ttk.Frame(page)
        controls.pack(fill="x", pady=(0, 8))
        ttk.Label(controls, text="Commander").pack(side="left", padx=(0, 8))
        for axis in AXIS_DISPLAY_ORDER:
            button = ttk.Radiobutton(controls, text=axis.upper(), value=axis, variable=self.axis_choice,
                                     command=self.switch, style="Axis.TRadiobutton")
            button.pack(side="left", padx=(0, 4))
            self.axis_buttons.append(button)
        self.emergency_button = ttk.Button(controls, text="ARRÊT D’URGENCE", style="Emergency.TButton",
                                           command=lambda: self.stop(True))
        self.emergency_button.pack(side="right")
        self.stop_button = ttk.Button(controls, text="Arrêter", command=self.stop)
        self.stop_button.pack(side="right", padx=8)

        self.profile_box = ttk.LabelFrame(page, padding=8)
        self.profile_box.pack(fill="x", pady=(0, 8))
        for column, key in enumerate(BASIC_FIELDS):
            self.profile_box.columnconfigure(column, weight=1, uniform="basic")
            ttk.Label(self.profile_box, text=FIELDS[key][0]).grid(row=0, column=column, sticky="w", padx=4)
            entry = ttk.Entry(self.profile_box, textvariable=self.fields[key], width=12)
            entry.grid(row=1, column=column, sticky="ew", padx=4, pady=(3, 4))
            self.basic_entries.append(entry)
        self.capture_buttons = []
        for column, key in ((1, "min_deg"), (2, "max_deg")):
            button = ttk.Button(self.profile_box, text="Relever l’angle", command=lambda k=key: self.capture(k))
            button.grid(row=2, column=column, sticky="w", padx=4)
            self.capture_buttons.append(button)
        self.advanced_button = ttk.Button(self.profile_box, text="Réglages avancés", command=self.show_advanced)
        self.advanced_button.grid(row=3, column=0, columnspan=2, sticky="w", padx=4, pady=(5, 0))
        self.save_button = ttk.Button(self.profile_box, text="Enregistrer et appliquer", command=self.save)
        self.save_button.grid(row=3, column=2, columnspan=3, sticky="e", padx=4, pady=(5, 0))

        prepare = ttk.Frame(page)
        prepare.pack(fill="x", pady=(0, 8))
        self.encoder_button = ttk.Button(prepare, text="Charger l’encodeur", command=self.load_encoder)
        self.encoder_button.pack(side="left")
        self.zero_button = ttk.Button(prepare, text="Définir 0° doigt ouvert", command=self.zero)
        self.zero_button.pack(side="left", padx=5)
        self.clear_button = ttk.Button(prepare, text="Effacer le défaut", command=self.clear_fault)
        self.clear_button.pack(side="right")

        motion = ttk.Frame(page)
        motion.pack(fill="x", pady=(0, 8))
        self.check_button = ttk.Checkbutton(motion, text="Câblage et alimentation vérifiés", variable=self.supply_checked,
                                            command=self.refresh_state)
        self.check_button.pack(side="left", padx=(0, 6))
        self.arm_button = ttk.Button(motion, text="Armer", command=self.arm)
        self.arm_button.pack(side="left", padx=(0, 16))
        self.target_entry = ttk.Entry(motion, textvariable=self.angle, width=9)
        self.target_entry.pack(side="left")
        ttk.Label(motion, text="°").pack(side="left", padx=3)
        self.move_button = ttk.Button(motion, text="Aller à l’angle", command=self.move)
        self.move_button.pack(side="left", padx=3)
        self.home_button = ttk.Button(motion, text="Retour à 0°", command=lambda: self.move(0))
        self.home_button.pack(side="left", padx=3)

        ttk.Separator(page).pack(fill="x", pady=(0, 7))
        ttk.Label(page, textvariable=self.status, wraplength=780).pack(anchor="w")
        ttk.Label(page, textvariable=self.feedback, foreground="#a23d1d", wraplength=780).pack(anchor="w")
        ttk.Label(page, textvariable=self.recording, foreground="#53637a").pack(anchor="w")

    def refresh_ports(self):
        ports = sorted(list_ports.comports(), key=lambda port: (port.vid != 0x0483, port.device))
        devices = [port.device for port in ports]
        if self.port.get() and self.port.get() not in devices:
            devices.append(self.port.get())
        self.ports.configure(values=devices)
        if not self.port.get() and devices:
            self.port.set(devices[0])

    def submit(self, task, success):
        if self.pending or self.closing:
            return
        self.feedback.set("")
        cancel = threading.Event()
        self.pending = self.executor.submit(task, cancel), cancel, success
        self.refresh_state()

    def connect(self):
        if self.link:
            self.disconnect()
            return
        port, axis = self.port.get(), self.axis
        if not port:
            self.feedback.set("Choisissez le port ST-LINK.")
            return
        self.status.set(f"Connexion à {port}…")

        def task(cancel):
            link = SerialLink(port)
            try:
                link.start(axis, cancel)
                return link
            except Exception:
                link.close()
                raise

        def ready(link):
            self.link = link
            self.supply_checked.set(False)
            self.recording.set(f"CSV  ·  {link.recording_path}")
        self.submit(task, ready)

    def disconnect(self, preserve_feedback=False):
        if self.pending:
            self.pending[1].set()
        if self.link:
            self.last_history = self.link.history()
            self.link.close()
            self.link = None
        self.supply_checked.set(False)
        self.status.set("Déconnecté · sélectionnez le port ST-LINK pour reprendre.")
        if not preserve_feedback:
            self.feedback.set("")

    def set_axis(self, axis):
        self.axis = axis
        self.axis_choice.set(axis)
        values = self.drafts.get(axis)
        if values is None:
            values = {key: field_text(value) for key, value in self.saved_profiles[axis].items()}
        for key, variable in self.fields.items():
            variable.set(values[key])
        self.profile_box.configure(text=f"Réglages {axis.upper()} · sortie du réducteur")
        self.angle.set("0")

    def switch(self):
        requested = self.axis_choice.get()
        self.axis_choice.set(self.axis)
        if requested == self.axis or self.pending:
            return
        self.close_advanced()
        if self.link:
            self.send((f"select {requested}",), success=lambda: self.adopt_axis(requested))
        else:
            self.adopt_axis(requested)
            self.refresh_state()

    def adopt_axis(self, axis):
        self.drafts[self.axis] = {key: variable.get() for key, variable in self.fields.items()}
        self.close_advanced()
        self.set_axis(axis)

    def profile(self):
        values = {key: variable.get() for key, variable in self.fields.items()}
        profile = validate_profile(values)
        if profile["pwm"] != number(values["pwm"]):
            self.fields["pwm"].set(field_text(profile["pwm"]))
        return profile

    def send(self, commands, *, message="", success=None):
        link = self.link
        if not link:
            return

        def task(cancel):
            for command in commands:
                link.command(command, cancel)

        def complete(_):
            self.feedback.set(message)
            if success is not None:
                success()

        self.submit(task, complete)

    def save(self):
        try:
            profile = self.profile()
        except ValueError as error:
            self.feedback.set(str(error))
            return
        axis, link = self.axis, self.link
        profiles = {**self.saved_profiles, axis: profile}
        commands = [encoder_command(axis, profile)]
        complete_travel = all(profile[key] is not None for key in ("min_deg", "max_deg"))
        if complete_travel:
            commands.append(settings_command(axis, profile))

        def task(cancel):
            if link:
                for command in commands:
                    link.command(command, cancel)
            if cancel.is_set():
                raise Cancelled()
            save_profiles(profiles)

        def complete(_):
            self.saved_profiles = profiles
            self.feedback.set(f"Profil {axis.upper()} enregistré." +
                              (" Réglages appliqués." if link and complete_travel else ""))

        self.submit(task, complete)

    def load_encoder(self):
        try:
            command = encoder_command(self.axis, self.profile())
        except ValueError as error:
            self.feedback.set(str(error))
            return
        self.send((command,), message="Encodeur chargé. Définissez le zéro lorsque le doigt est ouvert.")

    def zero(self):
        self.send((f"zero {self.axis}",), message=f"Le zéro {self.axis.upper()} est défini.")

    def capture(self, key):
        sample = self.link.current() if self.link else None
        if not sample or sample["state"] != "disarmed" or sample["axis"] != self.axis:
            return
        value = sample[self.axis]["position_deg"]
        if value is None:
            return
        # Round inward, so the rounded value does not extend past the measured position.
        bound = math.ceil(value * 100) if key == "min_deg" else math.floor(value * 100)
        if (key == "min_deg" and bound > 0) or (key == "max_deg" and bound < 0):
            self.feedback.set("La course doit inclure le zéro. Vérifiez le sens et le repère du doigt.")
            return
        self.fields[key].set(field_text(bound / 100))
        self.feedback.set("Angle relevé. Ajustez la limite pour conserver une marge mécanique.")

    def arm(self):
        if not self.supply_checked.get():
            return
        try:
            profile = self.profile()
            commands = (encoder_command(self.axis, profile), settings_command(self.axis, profile), f"arm {self.axis}")
        except ValueError as error:
            self.feedback.set(str(error))
            return
        self.close_advanced()
        self.send(commands)

    def move(self, angle=None):
        try:
            target = number(self.angle.get()) if angle is None else angle
        except ValueError as error:
            self.feedback.set(str(error))
            return
        self.send((f"move {self.axis} {target:.9g}",))

    def stop(self, emergency=False):
        if self.pending:
            self.pending[1].set()
        if self.link:
            self.link.stop_now(emergency)
        self.feedback.set("Arrêt d’urgence demandé." if emergency else "Arrêt demandé.")

    def clear_fault(self):
        self.send(("clear",), message="Défaut effacé. Rechargez l’encodeur et refaites le zéro.")

    def show_advanced(self):
        if self.advanced:
            self.advanced.lift()
            return
        self.advanced = window = tk.Toplevel(self.root)
        window.title(f"Réglages avancés · {self.axis.upper()}")
        window.transient(self.root)
        window.protocol("WM_DELETE_WINDOW", self.close_advanced)
        content = ttk.Frame(window, padding=12)
        content.pack(fill="both", expand=True)
        keys = [key for key in FIELDS if key not in BASIC_FIELDS]
        rows = (len(keys) + 1) // 2
        for index, key in enumerate(keys):
            column, row = divmod(index, rows)
            ttk.Label(content, text=FIELDS[key][0]).grid(row=row, column=column * 2, sticky="w", padx=5, pady=3)
            ttk.Entry(content, textvariable=self.fields[key], width=10).grid(row=row, column=column * 2 + 1, padx=5)
        ttk.Button(content, text="Retour aux réglages", command=self.close_advanced).grid(row=rows, columnspan=4, pady=8)

    def close_advanced(self):
        if self.advanced:
            self.advanced.destroy()
            self.advanced = None

    def history(self):
        return self.link.history() if self.link else self.last_history

    def show_curves(self):
        if self.curves and self.curves.window.winfo_exists():
            self.curves.window.lift()
            return
        try:
            self.curves = Curves(self.root, self.history, self.axis)
        except ImportError:
            self.feedback.set("Installez Matplotlib avec pip install -r requirements.txt.")

    def refresh_state(self):
        sample = self.link.current() if self.link else None
        state = sample["state"] if sample else "disarmed"
        busy = self.pending is not None
        selected = bool(sample and sample["axis"] == self.axis)
        feedback = sample[self.axis] if selected else {}
        editable = not busy and state in ("disarmed", "fault")
        ready = not busy and selected and state == "disarmed"
        can_move = not busy and selected and state in ("armed", "holding")
        try:
            minimum = number(self.fields["min_deg"].get())
            maximum = number(self.fields["max_deg"].get())
            travel = -36000 <= minimum <= 0 <= maximum <= 36000 and minimum < maximum
        except ValueError:
            travel = False
        checks = {
            self.ports: not busy and not self.link, self.refresh_button: not busy and not self.link,
            self.connect_button: bool(self.link or not busy), self.advanced_button: editable,
            self.save_button: not busy and state == "disarmed", self.encoder_button: ready,
            self.zero_button: ready and feedback.get("valid"),
            self.arm_button: (ready and travel and feedback.get("zeroed") and feedback.get("valid")
                              and self.supply_checked.get()),
            self.check_button: bool(sample and state == "disarmed"),
            self.clear_button: bool(not busy and sample and state == "fault"),
            self.stop_button: bool(self.link), self.emergency_button: bool(self.link),
            self.target_entry: can_move, self.move_button: can_move, self.home_button: can_move,
        }
        checks.update(dict.fromkeys(self.basic_entries, editable))
        checks.update(dict.fromkeys(self.axis_buttons, not busy))
        checks.update(dict.fromkeys(self.capture_buttons, ready and feedback.get("position_deg") is not None))
        for widget, enabled in checks.items():
            widget.state(["!disabled" if enabled else "disabled"])
        self.connect_button.configure(text="Déconnecter" if self.link else "Connecter")
        for axis in AXES:
            motor = sample[axis] if sample else {}
            position = display(motor.get("position_deg"), "°")
            pwm = display(motor.get("pwm_percent"), " %", 1)
            counts = motor.get("counts", "—")
            target = sample["target_deg"] if sample and sample["axis"] == axis else None
            goal = sample["goal_deg"] if sample and sample["axis"] == axis else None
            self.live[axis].set(f"Angle {position}    PWM {pwm}    Comptes {counts}\n"
                                f"Consigne {display(target, '°')}    Cible {display(goal, '°')}")
        if sample:
            if state == "fault":
                axis = sample["fault_axis"].upper()
                fault = sample["fault"]
                self.status.set(f"Défaut {axis} · {MESSAGE.get(fault, fault)}")
            elif busy:
                self.status.set(f"{self.axis.upper()} · Commande en cours…")
            elif ready and feedback.get("zeroed") and not travel:
                self.status.set(f"{self.axis.upper()} · Renseignez la course du doigt avant d’armer.")
            else:
                self.status.set(f"{self.axis.upper()} · {STATE[state]}")

    def poll(self):
        if self.pending and self.pending[0].done():
            future, cancel, complete = self.pending
            self.pending = None
            try:
                result = future.result()
                if cancel.is_set() or self.closing:
                    if isinstance(result, SerialLink):
                        result.close()
                else:
                    complete(result)
            except Cancelled:
                pass
            except Exception as error:
                self.feedback.set(MESSAGE.get(str(error), str(error)))
                if not self.link:
                    self.status.set("Déconnecté")
        if self.link and self.link.closed.is_set():
            self.feedback.set(self.link.failure or "Port série fermé.")
            self.disconnect(preserve_feedback=True)
        if self.link and self.pending is None:
            sample = self.link.current()
            if sample and sample["axis"] in AXES and sample["axis"] != self.axis:
                self.adopt_axis(sample["axis"])
        if self.closing and self.pending is None:
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.root.destroy()
            return
        self.refresh_state()
        self.root.after(100, self.poll)

    def close(self):
        self.closing = True
        self.disconnect()
        if self.curves and self.curves.window.winfo_exists():
            self.curves.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Port série ST-LINK")
    parser.add_argument("--list", action="store_true", help="Lister les ports série")
    args = parser.parse_args(argv)
    if args.list:
        for port in list_ports.comports():
            print(f"{port.device}\t{port.description}")
        return
    try:
        root = tk.Tk()
    except tk.TclError as error:
        parser.exit(2, f"Tkinter est indisponible pour cet interpréteur. Vérifiez avec python -m tkinter.\n{error}\n")
    App(root, args.port)
    root.mainloop()


if __name__ == "__main__":
    main()
