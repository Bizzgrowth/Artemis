"""The ear's on-device speech-to-text models (run inside ear_worker.py, in the venv): Canary 180M flash by default,
Parakeet-TDT 0.6B v3 when AURA_EAR_MODEL=parakeet. Loaded straight with onnx-asr; nothing leaves this computer."""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import idioma  # noqa: E402


CANARY = os.path.expanduser("~/.local/share/aura/models/canary-180m-flash")


class Canary:
    """Canary 180M flash (en/de/es/fr): several times faster than Whisper small on
    CPU and does not invent text from noise. Loaded straight with onnx-asr."""

    def __init__(self, lang: str):
        import numpy as np
        import onnx_asr
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
        opts.log_severity_level = 3
        # Idle threads sleep instead of spinning: same speed, 30-40% less CPU per decode (measured).
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opts.enable_cpu_mem_arena = False  # 340 MB less with the same speed and the same text (measured 22/12)
        self.np = np
        # «mix»: the full encoder with the int8 decoder (install.sh). The int8 encoder writes garbage on CPUs without
        # VNNI, so it is never used, not even as a fallback.
        self.asr = onnx_asr.load_model("nemo-conformer-aed", CANARY, quantization="mix", sess_options=opts,
                                       providers=["CPUExecutionProvider"])
        self.options = {"language": (lang or "es")[:2]}

    def __call__(self, pcm: bytes) -> str:
        wave = self.np.frombuffer(pcm[: len(pcm) // 2 * 2], self.np.int16).astype(self.np.float32) / 32768
        if len(wave) < 1600:
            return ""
        text = squash_repeats(str(self.asr.recognize(wave, sample_rate=16000, **self.options)).strip())
        return "" if idioma.foreign_script(text) else text  # noise written in an alphabet he does not use


_LOOP = re.compile(r"\b(\w+(?:\W+\w+){0,2}?)(?:\W+\1\b){3,}\W*", re.IGNORECASE)


def squash_repeats(text: str) -> str:
    """The decoder sometimes loops ('sí, no, no, no, no, ...'): a word or short phrase repeated 4+ times
    in a row is kept once."""
    return _LOOP.sub(lambda m: m.group(1) + " ", text).strip(" ,")


PARAKEET = os.path.expanduser("~/.local/share/aura/models/parakeet-tdt-0.6b-v3")


class Parakeet(Canary):
    """Parakeet-TDT 0.6B v3 (25 languages, auto-detected, punctuated), int8. Opt-in only, for A/B tests:
    AURA_EAR_MODEL=parakeet. Never a fallback: on his clips it returned garbage in Spanish, 2x slower."""

    def __init__(self, lang: str = ""):
        import numpy as np
        import onnx_asr
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
        opts.log_severity_level = 3
        self.np = np
        self.asr = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", PARAKEET, quantization="int8",
                                       sess_options=opts, providers=["CPUExecutionProvider"])
        self.options = {}  # the language is detected


def choice() -> tuple[str, str]:
    """(model, language or what is missing) for the languages he speaks and what is installed."""
    cloud = bool(os.environ.get("GEMINI_API_KEY")) and os.environ.get("AURA_STT", "gemini") != "local"
    if not cloud and os.environ.get("AURA_DICTADO", "no") != "no":  # the live dictation knows ~70 languages, without a key
        import dictado
        cloud = bool(dictado.navegador())
    if os.environ.get("AURA_EAR_MODEL") == "parakeet" and \
            os.path.exists(os.path.join(PARAKEET, "encoder-model.int8.onnx")):
        return "parakeet", ""
    return idioma.ear_choice(idioma.configured(), idioma.installed_canary(), cloud)


def ear_model(lang: str = ""):
    """The ear's local speech-to-text model, or None when only the cloud can transcribe his languages."""
    kind, detail = choice()
    if kind == "parakeet":
        return Parakeet()
    if kind == "canary":
        return Canary(detail)
    if kind == "none":
        raise RuntimeError(detail)
    return None
