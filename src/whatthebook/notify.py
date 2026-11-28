"""Desktop notification and sound for a captcha that waits for a human. Best effort: without a desktop
(Docker, SSH) or without the tools, only the terminal bell is left. Never raises, never blocks."""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path



def _beep_file() -> Path:
    """Three short beeps, generated once (many systems have no sound theme installed)."""
    path = Path(tempfile.gettempdir()) / "wtb-captcha-beep.wav"
    if not path.exists():
        rate = 22050
        tone = [int(12000 * math.sin(2 * math.pi * 880 * i / rate)) for i in range(rate // 5)]
        samples = (tone + [0] * (rate // 10)) * 3
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return path


def _spawn(cmd: list[str]) -> None:
    if not shutil.which(cmd[0]):
        return
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def notify(title: str, body: str, tag: str, urgent: bool = True) -> None:
    """`tag` lets a daemon that supports it replace the previous notification instead of stacking."""
    _spawn(["notify-send", "--app-name=WhatTheBook", f"--urgency={'critical' if urgent else 'normal'}",
            f"--hint=string:x-canonical-private-synchronous:{tag}", title, body])


def alarm() -> None:
    sys.stdout.write("\a")
    sys.stdout.flush()
    try:
        _spawn(["paplay", str(_beep_file())])
    except OSError:
        pass
