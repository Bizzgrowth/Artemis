"""Windows echo cancellation with the same engine as the Linux chain: WebRTC's audio processing (AEC3 + noise
suppression + high-pass + automatic gain), from the `livekit` package (rtc.AudioProcessingModule, Apache-2.0).

    raw microphone (audio_win.captura, waveIn)  ─┐
    what Artemis plays (loopback_win, her process) ─┴─> WebRTC APM, 10 ms frames ─> stdout (s16le mono)

Linux runs PipeWire's module-echo-cancel (aec_method=webrtc) with Artemis's sink as reference; this is the same idea:
the reference is only Artemis's own sound (her process tree), or everything the PC plays with «Quitar también la
música y los vídeos» (mic.eco_todo). DeepFilterNet and the gate run after this, in the ear (supresor.Cadena), as
the LADSPA plugins run after the canceller on Linux.

Measured offline (21/12, her TTS through a synthetic 250 ms room + his saved turn, 16 kHz): echo -35 dB with
the canceller alone, -39 dB with suppression and high-pass; his voice -0.3/-0.5 dB, also during double talk.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RATE = 16000
FRAME = RATE // 100  # WebRTC works on 10 ms frames


def disponible() -> str:
    """'' when the WebRTC processor can run here, else why not."""
    try:
        from livekit import rtc  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        return f"falta livekit ({type(exc).__name__}: {exc})"
    return ""


class _Proc:
    """Collects the mic's 20 ms blocks, runs each 10 ms through the APM with the reference frame of that moment."""

    def __init__(self, out, ref, apm, rtc):
        self.out, self.ref, self.apm, self.rtc = out, ref, apm, rtc
        self.buf = b""

    def write(self, data: bytes) -> None:
        self.buf += data
        step = FRAME * 2
        done = []
        while len(self.buf) >= step:
            mic, self.buf = self.buf[:step], self.buf[step:]
            if self.ref is not None:
                self.apm.process_reverse_stream(self.rtc.AudioFrame(self.ref.frame(), RATE, 1, FRAME))
            f = self.rtc.AudioFrame(mic, RATE, 1, FRAME)
            self.apm.process_stream(f)
            done.append(bytes(f.data))
        if done:
            self.out.write(b"".join(done))

    def flush(self) -> None:
        self.out.flush()


def captura(out, rate: int = RATE, device: str = "", noise: bool = True, gain: bool = True, highpass: bool = True,
            referencia: str = "proceso", pid: int = 0) -> int:
    """Mic -> WebRTC (echo, noise, gain) -> out, until out closes. referencia: 'proceso' (pid's tree: Artemis's
    voice), 'todo' (the default speaker) or '' (no echo cancelling, only the other stages)."""
    if rate != RATE:
        raise ValueError("el procesador WebRTC de Artemis trabaja a 16 kHz")
    from livekit import rtc

    import audio_win

    ref = None
    if referencia:
        import loopback_win

        ref = loopback_win.Referencia(referencia, pid or os.getppid())
        if ref.error:
            print(f"aec_webrtc: sin referencia ({ref.error}); sigo sin cancelación de eco", file=sys.stderr,
                  flush=True)
            ref = None
    apm = rtc.AudioProcessingModule(echo_cancellation=ref is not None, noise_suppression=noise,
                                    high_pass_filter=highpass, auto_gain_control=gain)
    what = ("audio de Artemis" if referencia == "proceso" else "todo lo que suena") if ref is not None else "ninguna"
    print(f"aec_webrtc: cancelación de eco activa (WebRTC; referencia: {what}; supresor {noise}, ganancia {gain}, "
          f"graves {highpass})" if ref is not None else
          f"aec_webrtc: sin cancelación de eco (WebRTC solo filtra: supresor {noise}, ganancia {gain})",
          file=sys.stderr, flush=True)
    try:
        return audio_win.captura(RATE, device, out=_Proc(out, ref, apm, rtc))
    finally:
        if ref is not None:
            ref.close()


if __name__ == "__main__":  # quick manual check: python aec_webrtc.py > mic.raw  (Ctrl+C to stop)
    print(disponible() or "WebRTC listo", file=sys.stderr)
    sys.exit(captura(sys.stdout.buffer))
