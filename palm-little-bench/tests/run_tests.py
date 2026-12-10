"""Run the native firmware checks and the PC tests."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT.parent / "wrist-bench/firmware"
sys.path.insert(0, str(ROOT))

from bench_client import parse_packet


def main():
    compiler = shutil.which("gcc") or shutil.which("clang")
    if compiler is None:
        raise SystemExit("GCC ou Clang natif est requis.")
    with tempfile.TemporaryDirectory() as directory:
        executable = Path(directory) / ("test_pair.exe" if os.name == "nt" else "test_pair")
        sources = [ROOT / path for path in ("firmware/pair.c", "firmware/protocol.c", "tests/test_pair.c")]
        sources += [SHARED / name for name in ("bench_encoder.c", "motor_pid.c")]
        flags = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-I" + str(SHARED),
                 "-I" + str(ROOT / "firmware"), "-include", str(ROOT / "firmware/pwm_config.h")]
        subprocess.run([compiler, *flags, *map(str, sources), "-lm", "-o", str(executable)], check=True)
        output = subprocess.check_output([str(executable)], text=True)
        packets = [parse_packet(line) for line in output.splitlines() if line.strip()]
        assert any(packet["type"] == "sample" for packet in packets)
        print(f"Firmware natif : {len(packets)} trames réelles validées.", flush=True)
        wrist_tests = SHARED.parent / "tests"
        hardware = executable.with_name("test_hw" + executable.suffix)
        subprocess.run([compiler, *flags, "-I" + str(wrist_tests / "mocks"), str(SHARED / "bench_hw.c"),
                        str(wrist_tests / "test_hw.c"), "-lm", "-o", str(hardware)], check=True)
        subprocess.run([str(hardware)], check=True)
    tests = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_*.py")
    return 0 if unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
