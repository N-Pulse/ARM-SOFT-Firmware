import unittest
from unittest.mock import patch
import tkinter as tk

from panel import Panel


class FakePort:
    def __init__(self):
        self.commands = []
        self.replies = []
        self.closed = False

    def reset_input_buffer(self):
        pass

    def write(self, data):
        self.commands.append(data)

    def read_until(self, terminator, size):
        return self.replies.pop(0)

    def close(self):
        self.closed = True


class PanelTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        with patch("panel.list_ports.comports", return_value=[]):
            self.panel = Panel(self.root)
        self.port = FakePort()

    def connect(self, *replies):
        self.port.replies.extend(replies)
        with patch("panel.serial.Serial", return_value=self.port):
            self.panel.connect()

    def enabled(self, key):
        return self.panel.buttons[key].instate(["!disabled"])

    def test_pulse_and_stop(self):
        self.connect(b"NPULSE-BENCH/1\n", b"IDLE\n")
        self.assertFalse(self.enabled("FWD"))
        self.port.replies.extend([b"ARMED\n", b"RUNNING\n", b"IDLE\n"])
        self.panel.buttons["ARM"].invoke()
        self.assertTrue(self.enabled("FWD"))
        self.panel.buttons["FWD"].invoke()
        self.assertFalse(self.enabled("REV"))
        self.panel.buttons["STOP"].invoke()
        self.assertTrue(self.enabled("ARM"))
        self.assertEqual(self.port.commands, [b"HELLO\n", b"STATUS\n", b"ARM\n", b"FWD\n", b"STOP\n"])

    def test_wrong_identity(self):
        self.connect(b"OTHER\n")
        self.assertTrue(self.port.closed)
        self.assertFalse(self.enabled("ARM"))
        self.assertEqual(self.port.commands, [b"HELLO\n"])

    def test_fault_and_lost_link(self):
        self.connect(b"NPULSE-BENCH/1\n", b"FAULT\n")
        self.assertFalse(self.enabled("ARM"))
        self.assertTrue(self.enabled("STOP"))
        self.port.replies.append(b"ARMED")  # truncated frame
        self.panel.send("STATUS")
        self.assertTrue(self.port.closed)
        self.assertFalse(self.enabled("FWD"))


if __name__ == "__main__":
    unittest.main()
