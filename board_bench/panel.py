"""Pupitre UART du banc de réception STM32G474."""
import tkinter as tk
from tkinter import ttk

import serial
from serial.tools import list_ports


STATES = {
    "IDLE": ("Au repos", "#245f54"),
    "ARMED": ("Armé · choisir un sens", "#995715"),
    "RUNNING": ("Impulsion en cours", "#17558b"),
    "FAULT": ("Défaut du driver · vérifier puis appuyer sur Arrêt", "#a63232"),
}


def exchange(port, command):
    port.write((command + "\n").encode("ascii"))
    line = port.read_until(b"\n", 64)
    if not line.endswith(b"\n"):
        raise ValueError("Réponse série incomplète ou absente")
    return line[:-1].decode("ascii").rstrip("\r")


class Panel:
    def __init__(self, root):
        self.root = root
        self.port = None
        root.title("N-Pulse · Banc de réception")
        frame = ttk.Frame(root, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Test moteur · PWM7", font=("Segoe UI", 17)).pack(anchor="w")
        ttk.Label(frame, text="STM32G474   /   UART4   /   115 200 bauds").pack(anchor="w")
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=12)
        self.ports = ttk.Combobox(row, width=14, postcommand=self.refresh)
        self.ports.pack(side="left")
        self.refresh()
        self.connect_button = ttk.Button(row, text="Connecter", command=self.connect)
        self.connect_button.pack(side="left", padx=6)
        self.badge = ttk.Label(frame, font=("Segoe UI", 13))
        self.badge.pack(anchor="w")
        ttk.Label(frame, text="Une impulsion par armement · 5 % PWM pendant 200 ms").pack(anchor="w", pady=6)
        controls = ttk.Frame(frame)
        controls.pack(fill="x")
        self.buttons = {}
        for key, label in [("ARM", "Armer"), ("FWD", "Sens A"), ("REV", "Sens B"), ("STOP", "Arrêt")]:
            button = ttk.Button(controls, text=label, command=lambda c=key: self.send(c))
            button.pack(side="left", padx=2)
            self.buttons[key] = button
        self.message = ttk.Label(frame, wraplength=410)
        self.message.pack(anchor="w", pady=(10, 0))
        self.display(None)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(300, self.poll)

    def refresh(self):
        devices = [port.device for port in list_ports.comports()]
        self.ports.configure(values=devices)
        if devices and not self.ports.get():
            self.ports.set(devices[0])

    def display(self, state):
        label, color = STATES.get(state, ("Déconnecté", "#555555"))
        self.badge.configure(text=label, foreground=color)
        allowed = {"ARM": state == "IDLE", "FWD": state == "ARMED",
                   "REV": state == "ARMED", "STOP": self.port is not None}
        for key, button in self.buttons.items():
            button.configure(state="normal" if allowed[key] else "disabled")

    def disconnect(self, message=""):
        if self.port is not None:
            self.port.close()
            self.port = None
        self.connect_button.configure(text="Connecter")
        self.ports.configure(state="normal")
        self.message.configure(text=message)
        self.display(None)

    def connect(self):
        if self.port is not None:
            self.send("STOP")
            self.disconnect()
            return
        try:
            self.port = serial.Serial(self.ports.get(), 115200, timeout=0.25, write_timeout=0.25)
            self.port.reset_input_buffer()
            if exchange(self.port, "HELLO") != "NPULSE-BENCH/1":
                raise ValueError("Ce port ne répond pas avec l’identité du banc.")
            self.connect_button.configure(text="Déconnecter")
            self.ports.configure(state="disabled")
            self.message.configure(text="Firmware du banc identifié.")
            self.send("STATUS")
        except (OSError, ValueError) as error:
            self.disconnect(str(error))

    def send(self, command):
        if self.port is None:
            return
        try:
            result = exchange(self.port, command)
            if result == "REFUSED":
                self.message.configure(text="Commande refusée par la carte.")
                result = exchange(self.port, "STATUS")
            elif command != "STATUS":
                self.message.configure(text=f"{command} → {result}")
            if result not in STATES:
                raise ValueError(f"Réponse inattendue : {result!r}")
            self.display(result)
        except (OSError, ValueError) as error:
            self.disconnect(str(error))

    def poll(self):
        self.send("STATUS")
        self.root.after(300, self.poll)

    def close(self):
        if self.port is not None:
            self.send("STOP")
            self.disconnect()
        self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    Panel(window)
    window.mainloop()
