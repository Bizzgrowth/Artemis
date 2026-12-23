"""Real-room echo check (run by hand, with the user's OK): Artemis talks through the speakers while the ear listens,
once with the plain microphone and once with echo cancellation, and the script reports how much of her own voice
reaches the ear (dB). No audio is saved or sent anywhere: only levels are computed. The volume is not changed.

    Windows: .venv\\Scripts\\python.exe aura\\tests\\prueba_eco.py
    Linux:   .venv/bin/python aura/tests/prueba_eco.py   (uses parec/pacat and the PipeWire echo canceller)

The phrase is made with the system's local voice (Windows SAPI / espeak-ng), so no paid voice is used.
"""

from __future__ import annotations

import math
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
RATE_IN, RATE_OUT = 16000, 24000
FRASE = ("Hola, soy Artemis. Estoy probando si me oigo a mí misma por los altavoces. "
         "Si la cancelación de eco funciona, mi voz no debería llegar al micrófono.")


def frase_wav() -> bytes:
    """The phrase as 24 kHz mono PCM16, from the system's own local voice."""
    tmp = Path(tempfile.mkdtemp()) / "frase.wav"
    if sys.platform == "win32":
        ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'es*' } | "
              "Select-Object -First 1; if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }; "
              f"$s.SetOutputToWaveFile('{tmp}'); $s.Speak('{FRASE}'); $s.Dispose()")
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], check=True, capture_output=True, timeout=60)
    else:
        subprocess.run(["espeak-ng", "-v", "es", "-w", str(tmp), FRASE], check=True, timeout=60)
    with wave.open(str(tmp)) as w:
        rate, ch, width, raw = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.readframes(w.getnframes())
    tmp.unlink()
    samples = struct.unpack(f"<{len(raw) // 2}h", raw) if width == 2 else ()
    if ch == 2:
        samples = samples[::2]
    n = int(len(samples) * RATE_OUT / rate)  # linear resample to 24 kHz
    out = [samples[min(len(samples) - 1, int(i * rate / RATE_OUT))] for i in range(n)]
    return struct.pack(f"<{len(out)}h", *out)


def rms_db(pcm: bytes) -> float:
    n = len(pcm) // 2
    if not n:
        return -120.0
    s = struct.unpack(f"<{n}h", pcm[:n * 2])
    r = math.sqrt(sum(x * x for x in s) / n)
    return 20 * math.log10(max(r, 1) / 32768)


def grabar(segundos: float, eco: bool) -> bytes:
    if sys.platform == "win32":
        cmd = [sys.executable, "-I", str(HERE / "audio_win.py"), "captura", "--rate", str(RATE_IN)] + (["--eco"] if eco else [])
    else:
        cmd = ["parec", f"--rate={RATE_IN}", "--channels=1", "--format=s16le"] + (["--device=aura_mic"] if eco else [])
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    buf = bytearray()
    end = time.monotonic() + segundos
    while time.monotonic() < end:
        chunk = p.stdout.read(640)
        if not chunk:
            break
        buf += chunk
    p.kill()
    return bytes(buf)


def reproducir(pcm: bytes) -> None:
    if sys.platform == "win32":
        cmd = [sys.executable, "-I", str(HERE / "audio_win.py"), "reproduce", "--rate", str(RATE_OUT)]
    else:
        cmd = ["pacat", "--raw", f"--rate={RATE_OUT}", "--channels=1", "--format=s16le", "--device=aura_out"]
    subprocess.run(cmd, input=pcm, timeout=60)


def serie(pcm: bytes) -> str:
    """Level per second (dB), to see whether the canceller converges during the phrase."""
    step = RATE_IN * 2
    return " ".join(f"{rms_db(pcm[i:i + step]):.0f}" for i in range(0, len(pcm) - step + 1, step))


def medir(eco: bool, voz: bytes) -> tuple[float, float]:
    """(room noise dB, level while she talks dB)."""
    ruido = rms_db(grabar(3.0, eco)[RATE_IN * 2:])  # the first second: the device (and canceller) starting
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("pcm", grabar(len(voz) / 2 / RATE_OUT + 2.5, eco)))
    t.start()
    time.sleep(2.0)  # the capture (and the echo canceller) is running before she talks
    reproducir(voz)
    t.join()
    pcm = box.get("pcm", b"")[int(2.0 * RATE_IN) * 2:]
    print("   por segundo:", serie(pcm), "(dB)")
    return ruido, rms_db(pcm)


def main() -> int:
    voz = frase_wav()
    print(f"frase: {len(voz) / 2 / RATE_OUT:.1f} s")
    r0, v0 = medir(False, voz)
    print(f"sin cancelación: ruido de la sala {r0:.1f} dB · mientras ella habla {v0:.1f} dB · su voz llega "
          f"{v0 - r0:+.1f} dB por encima del ruido")
    time.sleep(1)
    r1, v1 = medir(True, voz)
    print(f"con cancelación: ruido de la sala {r1:.1f} dB · mientras ella habla {v1:.1f} dB · su voz llega "
          f"{v1 - r1:+.1f} dB por encima del ruido")
    print(f"la cancelación quita {v0 - v1:.1f} dB de su propia voz")
    return 0


if __name__ == "__main__":
    sys.exit(main())
