"""The ear's on-device speech-to-text models (run inside ear_worker.py, in the venv): Canary 180M flash by default,
Parakeet-TDT 0.6B v3 when AURA_EAR_MODEL=parakeet. Loaded straight with onnx-asr; nothing leaves this computer.
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rutas  # noqa: E402

CANARY = str(rutas.model("canary-180m-flash"))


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
        self.np = np
        # «mix» (int8 encoder + full decoder) when it was built here; the int8 pair from the model's repo otherwise
        quant = "mix" if os.path.exists(os.path.join(CANARY, "encoder-model.mix.onnx")) else "int8"
        self.asr = onnx_asr.load_model("nemo-conformer-aed", CANARY, quantization=quant, sess_options=opts,
                                       providers=["CPUExecutionProvider"])
        self.options = {"language": (lang or "es")[:2]}

    def __call__(self, pcm: bytes) -> str:
        wave = self.np.frombuffer(pcm[: len(pcm) // 2 * 2], self.np.int16).astype(self.np.float32) / 32768
        if len(wave) < 1600:
            return ""
        return squash_repeats(str(self.asr.recognize(wave, sample_rate=16000, **self.options)).strip())


_LOOP = re.compile(r"\b(\w+(?:\W+\w+){0,2}?)(?:\W+\1\b){3,}\W*", re.IGNORECASE)


def squash_repeats(text: str) -> str:
    """The decoder sometimes loops ('sí, no, no, no, no, ...'): a word or short phrase repeated 4+ times
    in a row is kept once."""
    return _LOOP.sub(lambda m: m.group(1) + " ", text).strip(" ,")


PARAKEET = str(rutas.model("parakeet-tdt-0.6b-v3"))


class Parakeet(Canary):
    """Parakeet-TDT 0.6B v3 (25 languages, auto-detected, punctuated), int8. Opt-in only, for A/B tests:
    AURA_EAR_MODEL=parakeet. Canary stays the default."""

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


def ear_model(lang: str):
    """The ear's speech-to-text model: Canary, unless AURA_EAR_MODEL=parakeet and it is downloaded."""
    if os.environ.get("AURA_EAR_MODEL") == "parakeet" and \
            os.path.exists(os.path.join(PARAKEET, "encoder-model.int8.onnx")):
        return Parakeet(lang)
    return Canary(lang)
