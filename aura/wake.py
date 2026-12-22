"""Always-on wake-word detector for "Aura" (openWakeWord-style, onnxruntime + numpy only).

Pipeline (all ONNX, CPU, single thread):
    16 kHz int16 PCM -> melspectrogram.onnx -> embedding_model.onnx (96-d, one per 80 ms)
    -> last 16 embeddings -> small classifier head (the model trained for Aura) -> score 0..1

The openWakeWord front-end models (melspectrogram.onnx, embedding_model.onnx, Apache-2.0) must sit in the
same folder as the classifier (or be passed explicitly). No `openwakeword` package is needed.

    ww = WakeWord("~/.local/share/aura/models/wakeword/aura_oye_wake.onnx", threshold=0.5, patience=3)
    for frame in mic_frames_16k_mono_int16:        # any chunk size, bytes
        score = ww.feed(frame)
        if score is not None:                      # fired (debounced: cooldown_s after each fire)
            wake_up()

feed() accepts any chunk size (it buffers to 80 ms = 1280 samples). It never raises on short input.
Typical cost: ~1-2 % of one core, ~60 MB RSS (see wakeword report).
"""
from __future__ import annotations

import os

import numpy as np

CHUNK = 1280          # 80 ms @ 16 kHz = one embedding step
_MEL_CTX = 480        # mel window (400) - hop (160) + 240 lookback, as in openWakeWord
_MEL_FRAMES = 76      # mel frames per embedding
_N_EMB = 16           # embeddings per classifier window (1.28 s)


class WakeWord:
    def __init__(self, model_path: str, threshold: float = 0.5, patience: int = 3,
                 cooldown_s: float = 2.0, mel_path: str | None = None,
                 emb_path: str | None = None, threads: int = 1):
        import onnxruntime as ort
        model_path = os.path.expanduser(model_path)
        d = os.path.dirname(os.path.abspath(model_path))
        mel_path = os.path.expanduser(mel_path or os.path.join(d, "melspectrogram.onnx"))
        emb_path = os.path.expanduser(emb_path or os.path.join(d, "embedding_model.onnx"))
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        so.log_severity_level = 3
        prov = ["CPUExecutionProvider"]
        self._mel = ort.InferenceSession(mel_path, so, providers=prov)
        self._emb = ort.InferenceSession(emb_path, so, providers=prov)
        self._clf = ort.InferenceSession(model_path, so, providers=prov)
        self._mel_in = self._mel.get_inputs()[0].name
        self._emb_in = self._emb.get_inputs()[0].name
        self._clf_in = self._clf.get_inputs()[0].name
        self.threshold = float(threshold)
        self.patience = max(1, int(patience))
        self.cooldown_frames = int(round(cooldown_s * 16000 / CHUNK))
        self.last_score = 0.0
        self.reset()

    def reset(self) -> None:
        """Forget all audio/state (call after a long gap, e.g. when the mic stream was paused)."""
        self._pending = np.zeros(0, np.int16)
        self._odd = b""
        self._raw = np.zeros(CHUNK + _MEL_CTX, np.float32)
        self._mel_buf = np.zeros((_MEL_FRAMES, 32), np.float32)
        self._mel_n = 0
        self._emb_buf = np.zeros((_N_EMB, 96), np.float32)
        self._emb_n = 0
        self._streak = 0
        self._cool = 0
        self.last_score = 0.0

    def set_cooldown(self, seconds: float) -> None:
        self.cooldown_frames = int(round(seconds * 16000 / CHUNK))

    def arm_cooldown(self, seconds: float | None = None) -> None:
        """Suppress firing for `seconds` of audio (e.g. while Aura is speaking)."""
        n = self.cooldown_frames if seconds is None else int(round(seconds * 16000 / CHUNK))
        self._cool = max(self._cool, n)
        self._streak = 0

    def _step(self, chunk: np.ndarray) -> float | None:
        raw = self._raw
        raw[:-CHUNK] = raw[CHUNK:]
        raw[-CHUNK:] = chunk
        m = self._mel.run(None, {self._mel_in: raw[None]})[0].reshape(-1, 32) / 10.0 + 2.0
        k = m.shape[0]
        self._mel_buf = np.concatenate([self._mel_buf[k:], m])
        self._mel_n += k
        if self._mel_n < _MEL_FRAMES:
            return None
        e = self._emb.run(None, {self._emb_in: self._mel_buf[None, :, :, None]})[0].reshape(96)
        self._emb_buf = np.concatenate([self._emb_buf[1:], e[None]])
        self._emb_n += 1
        if self._emb_n < _N_EMB:
            return None
        s = float(self._clf.run(None, {self._clf_in: self._emb_buf[None]})[0].reshape(-1)[0])
        self.last_score = s
        if self._cool > 0:
            self._cool -= 1
            self._streak = 0
            return None
        if s >= self.threshold:
            self._streak += 1
            if self._streak >= self.patience:
                self._streak = 0
                self._cool = self.cooldown_frames
                return s
        else:
            self._streak = 0
        return None

    def feed(self, pcm: bytes | np.ndarray) -> float | None:
        """Feed 16 kHz mono int16 PCM (bytes or int16 ndarray). Returns the score when the wake word fires."""
        if isinstance(pcm, (bytes, bytearray, memoryview)):
            pcm = self._odd + bytes(pcm)
            self._odd = pcm[len(pcm) & ~1:]          # keep a dangling half-sample for the next call
            a = np.frombuffer(pcm[:len(pcm) & ~1], np.int16)
        else:
            a = np.asarray(pcm, np.int16)
        if a.size:
            self._pending = np.concatenate([self._pending, a]) if self._pending.size else a.copy()
        fired = None
        while self._pending.size >= CHUNK:
            chunk = self._pending[:CHUNK].astype(np.float32)
            self._pending = self._pending[CHUNK:]
            s = self._step(chunk)
            if s is not None and fired is None:
                fired = s
        return fired


if __name__ == "__main__":  # python wake.py model.onnx file.wav [threshold] [patience]
    import sys
    import wave

    mp = sys.argv[1]
    with wave.open(sys.argv[2], "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, "need 16k mono s16 wav"
        data = w.readframes(w.getnframes())
    ww = WakeWord(mp, threshold=float(sys.argv[3]) if len(sys.argv) > 3 else 0.5,
                  patience=int(sys.argv[4]) if len(sys.argv) > 4 else 3)
    step = 1600 * 2
    for i in range(0, len(data), step):
        s = ww.feed(data[i:i + step])
        if s is not None:
            print(f"WAKE t={i / 2 / 16000:.2f}s score={s:.3f}")
