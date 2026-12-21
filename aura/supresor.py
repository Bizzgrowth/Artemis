"""The microphone chain inside the ear (Windows, or Linux without the LADSPA plugins): the same two stages as the
Linux PipeWire chain (mic_chain.py), in-process, after the system's echo canceller:

    mic (echo cancelled) -> DeepFilterNet3 (neural noise suppressor) -> noise gate -> the ear (Silero VAD + Canary)

DeepFilter: DeepFilterNet3 from its OFFICIAL ONNX release (Rikorose/DeepFilterNet, models/DeepFilterNet3_onnx.tar.gz:
enc.onnx, erb_dec.onnx, df_dec.onnx; MIT/Apache-2.0), run with onnxruntime. libDF (the Rust DSP around the network) is
re-implemented here in numpy: 48 kHz (the ear's 16 kHz is resampled up and back down), Vorbis window, FFT 960 / hop
480, 32 ERB bands, mean-normalised ERB features and unit-normalised complex features of the first 96 bins, ERB mask
on every bin and the order-5 deep filter (lookahead 2) on the noisy spectrum of the first 96 bins, the attenuation
limit as a mix with the noisy spectrum (the «Intensidad del supresor», 0 = no cleaning, 100 = everything that is not
voice), overlap-add. Checked against the official `deep-filter` 0.5.6 binary (same model) on real 48 kHz speech.

The exported ONNX graphs keep no recurrent state between calls, and re-running them over a sliding window does not
work: measured on his turns, a model restarted on the last 0.25-2 s never converged to the real stream (mask off by
~0.3, the voice 5-11 dB lower). So convertir() rewrites them once (weights untouched; needs the `onnx` package,
fetched by uv only for that step): each GRU's state is an input and an output, and the causal time padding of the
3- and 5-frame convolutions becomes an input with the previous frames. Streaming then carries the real state:
bit-exact with whole() at the network level (and -96 dB on the audio once whole() sees the same frame grid).
whole() against the official `deep-filter` 0.5.6 binary on his speech + noise at 48 kHz: 20-37 dB SNR overall,
30-40 dB after the first 0.25 s (the start differs: state initialisation).
Measured on this PC (one thread, a 14.5 s turn, the ear's 512-sample hops; 121-tap resampler):
    BLOCK 1 frame: 29 % of one core, 44 ms     BLOCK 3: 15 %, 64 ms (chosen: about one ear hop)
    BLOCK 6: 13 %, 94 ms                       BLOCK 10: 9 %, 134 ms
With the final 253-tap resampler: BLOCK 3 = 67 ms fixed latency (STFT 10 + lookahead 20 + block 30 + resamplers
5.3, rounded), 15-16 % of one core over his 40 saved turns.
Recognition (Canary, his 40 saved Windows turns, 20/12): the default 85 dB made it WORSE (word errors 44 % raw ->
68 %, empty texts 6 -> 14 of 30, and his quiet turns at -42..-56 dBFS lost: 7 of 8 recognised raw, 1 after); 15 dB
was within Canary's own noise (a 1-sample shift alone moves it 44 -> 51 %). See the 1.6.0 notes before turning it on.

Puerta: a noise gate like LSP gate_mono as the Linux chain sets it (threshold -24 dBFS on a 10 ms RMS sidechain,
zone 0.5 G under it, 60 dB reduction, attack 5 ms, hold 250 ms, release 300 ms): what is quieter than the threshold
(the TV, people farther away) is cut; his voice close to the mic passes.

Cadena: both, from the same settings keys as mic_chain.py (`mic.supresor`, `mic.puerta`, `mic.puerta_umbral`,
`mic.puerta_ataque`, `mic.puerta_mantener`, `mic.puerta_soltar`, `mic.puerta_reduccion`; `mic.ruido` False bypasses
the suppressor), live. Without the model files only the gate runs (and it says why). `python supresor.py instalar`
downloads the official model into rutas.model("deepfilternet3").
"""

from __future__ import annotations

import configparser
import math
import os
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rutas  # noqa: E402

MODEL_DIR = rutas.model("deepfilternet3")
MODEL_FILES = ("enc.onnx", "erb_dec.onnx", "df_dec.onnx", "config.ini")
MODEL_URL = "https://github.com/Rikorose/DeepFilterNet/raw/main/models/DeepFilterNet3_onnx.tar.gz"
STREAM_FILES = ("enc_s.onnx", "erb_dec_s.onnx", "df_dec_s.onnx")  # the same graphs, made streamable (convertir)

RATE = 16_000          # the ear
SR = 48_000            # the model
UP = SR // RATE        # 3
BLOCK = 3              # new frames per model run

# Linux chain defaults (mic_chain.DEFAULTS): the same keys, the same values
DEFAULTS = {
    "mic.supresor": 85,
    "mic.puerta": True,
    "mic.puerta_umbral": -24,
    "mic.puerta_ataque": 5,
    "mic.puerta_mantener": 250,
    "mic.puerta_soltar": 300,
    "mic.puerta_reduccion": 60,
}


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), "supresor:", msg, file=sys.stderr, flush=True)


def modelo_listo(d: Path | str | None = None) -> bool:
    d = Path(d or MODEL_DIR)
    return all((d / f).is_file() and (d / f).stat().st_size > 0 for f in MODEL_FILES + STREAM_FILES)


def convertir(d: Path | str | None = None) -> str:
    """The official graphs keep no state between calls (each call starts its GRUs at zero and pads its time
    convolutions with zeros), so a window re-run never matches the real stream: measured, a model restarted on
    the last 2 s still answered ~0.3 off in the mask and suppressed the voice 5-11 dB more. This rewrites them,
    weights untouched, into streamable graphs: every GRU's initial state is an input (h0, h1) and its last state
    an output (h0_out, h1_out); the causal time padding before the 3-frame (enc) and 5-frame (df_dec) convolutions
    becomes an input with the previous frames (<input>_pasado). Needs the `onnx` package once, here only."""
    import onnx
    from onnx import TensorProto, helper

    d = Path(d or MODEL_DIR)
    for name in ("enc", "erb_dec", "df_dec"):
        m = onnx.load(str(d / f"{name}.onnx"))
        g = m.graph
        shapes = {i.name: [x.dim_value or x.dim_param for x in i.type.tensor_type.shape.dim] for i in g.input}
        nodes = list(g.node)
        k = 0
        for node in nodes:
            if node.op_type == "Pad" and node.input[0] in shapes:
                conv = next(n for n in nodes if n.op_type == "Conv" and node.output[0] in n.input)
                kt = next(a.ints[0] for a in conv.attribute if a.name == "kernel_shape")
                shp = list(shapes[node.input[0]])
                past = node.input[0] + "_pasado"
                g.input.append(helper.make_tensor_value_info(past, TensorProto.FLOAT,
                                                             [1, shp[1] if isinstance(shp[1], int) else 64, kt - 1,
                                                              shp[3]]))
                cat = helper.make_node("Concat", [past, node.input[0]], [node.output[0]], axis=2,
                                       name=node.name + "_pasado")
                g.node.insert(list(g.node).index(node), cat)
                g.node.remove(node)
            elif node.op_type == "GRU":
                hid = next(a.i for a in node.attribute if a.name == "hidden_size")
                hin, hout = f"h{k}", f"h{k}_out"
                g.input.append(helper.make_tensor_value_info(hin, TensorProto.FLOAT, [1, 1, hid]))
                while len(node.input) < 6:
                    node.input.append("")
                node.input[5] = hin
                ident = helper.make_node("Identity", [node.output[1]], [hout], name=f"{node.name}_h")
                g.node.append(ident)
                g.output.append(helper.make_tensor_value_info(hout, TensorProto.FLOAT, [1, 1, hid]))
                k += 1
        used = {i for n in g.node for i in n.input}
        for init in [i for i in g.initializer if i.name not in used]:
            g.initializer.remove(init)
        onnx.checker.check_model(m)
        onnx.save(m, str(d / f"{name}_s.onnx"))
    return f"grafos para tiempo real en {d}"


def _convertir_aparte(d: Path) -> None:
    """convertir() in this Python if it has `onnx`; else once in a throwaway environment with uv."""
    try:
        import onnx  # noqa: F401
        convertir(d)
        return
    except ImportError:
        pass
    import shutil
    import subprocess
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("falta el paquete onnx (o uv) para preparar el modelo una vez")
    subprocess.run([uv, "run", "--no-project", "--quiet", "--with", "onnx==1.24.0", "--with", "numpy", "python",
                    os.path.abspath(__file__), "convertir", str(d)], check=True)


def instalar(d: Path | str | None = None, url: str = MODEL_URL) -> str:
    """Download the official DeepFilterNet3 ONNX archive and keep its four files in d (nothing else is extracted)."""
    d = Path(d or MODEL_DIR)
    if modelo_listo(d):
        return f"ya estaba en {d}"
    d.mkdir(parents=True, exist_ok=True)
    if all((d / f).is_file() for f in MODEL_FILES):
        _convertir_aparte(d)
        return f"DeepFilterNet3 en {d}"
    with tempfile.TemporaryDirectory() as tmp:
        arc = Path(tmp) / "dfn3.tar.gz"
        urllib.request.urlretrieve(url, arc)
        with tarfile.open(arc, "r:gz") as tar:
            for m in tar.getmembers():
                name = os.path.basename(m.name)
                if not m.isfile() or name not in MODEL_FILES or m.size > 50_000_000:
                    continue  # only the four regular files, never a link or a path outside
                src = tar.extractfile(m)
                if src is None:
                    continue
                part = d / (name + ".part")
                with open(part, "wb") as f:
                    f.write(src.read())
                os.replace(part, d / name)
    if not all((d / f).is_file() for f in MODEL_FILES):
        raise RuntimeError(f"el archivo de DeepFilterNet3 no traía {', '.join(MODEL_FILES)}")
    _convertir_aparte(d)
    return f"DeepFilterNet3 en {d}"


# ------------------------------------------------------------------ resampling 16 kHz <-> 48 kHz
def _lowpass(taps: int = 253, cutoff: float = 7800.0, beta: float = 10.0) -> np.ndarray:
    """(taps - 1) is a multiple of 6: the half delay is whole samples at 16 kHz. 7.8 kHz, steep: Canary changed its
    words on more turns through the softer 121-tap 7.6 kHz filter (14 of 40 turns identical vs 17)."""
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(2 * cutoff / SR * n) * np.kaiser(taps, beta)
    return (h / h.sum()).astype(np.float32)


class _Fir:
    """A streaming FIR: output has the input's length, delayed by (taps - 1) / 2."""

    def __init__(self, h: np.ndarray):
        self.h = h
        self.hist = np.zeros(len(h) - 1, np.float32)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        buf = np.concatenate((self.hist, x))
        self.hist = buf[len(buf) - len(self.hist):]
        return np.convolve(buf, self.h, "valid").astype(np.float32)

    def reset(self) -> None:
        self.hist[:] = 0


# ------------------------------------------------------------------ DeepFilterNet3
def erb_widths(sr: int, fft_size: int, nb_bands: int, min_nb_freqs: int) -> list[int]:
    """libDF erb_fb(): bins per ERB band."""
    def freq2erb(f):
        return 9.265 * math.log1p(f / (24.7 * 9.265))

    def erb2freq(e):
        return 24.7 * 9.265 * (math.exp(e / 9.265) - 1.0)

    width = sr / fft_size
    lo, hi = freq2erb(0.0), freq2erb(sr / 2)
    step = (hi - lo) / nb_bands
    out, prev, over = [], 0, 0
    for i in range(1, nb_bands + 1):
        fb = int(round(erb2freq(lo + i * step) / width))
        n = fb - prev - over
        if n < min_nb_freqs:
            over, n = min_nb_freqs - n, min_nb_freqs
        else:
            over = 0
        out.append(n)
        prev = fb
    out[-1] += 1
    extra = sum(out) - (fft_size // 2 + 1)
    if extra > 0:
        out[-1] -= extra
    return out


class DeepFilter:
    """DeepFilterNet3 (official ONNX) on 16 kHz float32 audio. process() streams with a fixed delay (self.delay
    samples at 16 kHz); whole() is the full-sequence reference (no delay)."""

    def __init__(self, model_dir: Path | str | None = None, atten_db: float = 85.0, block: int = BLOCK,
                 threads: int = 1):
        import onnxruntime as ort

        d = Path(model_dir or MODEL_DIR)
        cfg = configparser.ConfigParser()
        cfg.read(d / "config.ini")
        df = cfg["df"]
        self.fft = int(df.get("fft_size", 960))
        self.hop = int(df.get("hop_size", 480))
        self.nb_erb = int(df.get("nb_erb", 32))
        self.nb_df = int(df.get("nb_df", 96))
        self.order = int(df.get("df_order", 5))
        self.df_la = int(df.get("df_lookahead", 2))
        self.conv_la = int(cfg["deepfilternet"].get("conv_lookahead", 2)) if "deepfilternet" in cfg else 2
        self.min_db = -15.0  # deep-filter 0.5.6 default: a frame with a local SNR under this is only noise (zeroed)
        tau = float(df.get("norm_tau", 1))
        alpha = math.exp(-(self.hop / SR) / tau)
        p = 3
        a = 1.0
        while a >= 1.0:  # libDF calc_norm_alpha: rounded to the first precision that is < 1
            a = round(alpha * 10 ** p) / 10 ** p
            p += 1
        self.alpha = np.float32(a)
        self.widths = erb_widths(SR, self.fft, self.nb_erb, int(df.get("min_nb_erb_freqs", 2)))
        self.band_of = np.repeat(np.arange(self.nb_erb), self.widths)
        i = np.arange(self.fft, dtype=np.float64)
        s = np.sin(0.5 * np.pi * (i + 0.5) / (self.fft // 2))
        self.win = np.sin(0.5 * np.pi * s * s).astype(np.float32)
        self.wnorm = np.float32(1.0 / (self.fft * self.fft / (2 * self.hop)))
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, int(threads))
        opts.inter_op_num_threads = 1
        opts.log_severity_level = 3
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        prov = ["CPUExecutionProvider"]
        self.enc = ort.InferenceSession(str(d / "enc.onnx"), opts, providers=prov)
        self.erb_dec = ort.InferenceSession(str(d / "erb_dec.onnx"), opts, providers=prov)
        self.df_dec = ort.InferenceSession(str(d / "df_dec.onnx"), opts, providers=prov)
        self.enc_s = ort.InferenceSession(str(d / "enc_s.onnx"), opts, providers=prov)
        self.erb_dec_s = ort.InferenceSession(str(d / "erb_dec_s.onnx"), opts, providers=prov)
        self.df_dec_s = ort.InferenceSession(str(d / "df_dec_s.onnx"), opts, providers=prov)
        self._past = {i.name: [int(x) for x in i.shape] for s_ in (self.enc_s, self.df_dec_s)
                      for i in s_.get_inputs() if i.name.endswith("_pasado")}
        self.block = max(1, int(block))
        h = _lowpass()
        self._h = h
        # fixed delay at 16 kHz: STFT (fft - hop) + lookahead + a whole block + resamplers, rounded up to 1 ms
        lag48 = (self.fft - self.hop) + max(self.conv_la, self.df_la) * self.hop + self.block * self.hop \
            + (len(h) - 1)
        self.delay = int(math.ceil(lag48 / UP / 16.0)) * 16 + 16
        self._inherent = ((self.fft - self.hop) + (len(h) - 1)) // UP  # signal lag of STFT + resamplers
        self.grid = (len(h) - 1) // 2 // UP  # 16 kHz samples the stream's frame grid is late vs whole()
        self.underruns = 0
        self.set(atten_db)
        self.reset()

    # ---------------------------------------------------------------- state
    def set(self, atten_db: float) -> None:
        self.atten_db = max(0.0, min(100.0, float(atten_db)))
        self.lim = np.float32(10 ** (-self.atten_db / 20.0)) if self.atten_db < 100 else np.float32(0.0)

    def reset(self) -> None:
        self.up, self.down = _Fir(self._h), _Fir(self._h)
        self.in48 = np.zeros(0, np.float32)
        self.ana = np.zeros(self.fft - self.hop, np.float32)
        self.syn = np.zeros(self.fft - self.hop, np.float32)
        self.erb_state = np.linspace(-60.0, -90.0, self.nb_erb).astype(np.float32)
        self.unit_state = np.linspace(0.001, 0.0001, self.nb_df).astype(np.float32)
        self.X: list[np.ndarray] = []   # noisy spectra of the frames still needed
        self.FE: list[np.ndarray] = []  # their ERB features
        self.FS: list[np.ndarray] = []  # their complex features
        self.base = 0                   # frame index of X[0]
        self.n = 0                      # frames analysed
        self.done = 0                   # frames synthesised
        self.fifo = np.zeros(self.delay - self._inherent, np.float32)  # total lag = self.delay
        self.model_ms = 0.0
        z = lambda: np.zeros((1, 1, 256), np.float32)  # noqa: E731
        self.st = {"enc0": z(), "erb0": z(), "erb1": z(), "df0": z(), "df1": z(),
                   "erb_past": np.zeros(self._past["feat_erb_pasado"], np.float32),
                   "spec_past": np.zeros(self._past["feat_spec_pasado"], np.float32),
                   "c0_past": np.zeros(self._past["c0_pasado"], np.float32)}

    # ---------------------------------------------------------------- libDF pieces
    def _analysis(self, frame: np.ndarray) -> np.ndarray:
        buf = np.concatenate((self.ana, frame)) * self.win
        self.ana = frame.copy()
        return (np.fft.rfft(buf) * self.wnorm).astype(np.complex64)

    def _features(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        p = (X.real * X.real + X.imag * X.imag)
        e = np.bincount(self.band_of, weights=p, minlength=self.nb_erb) / np.asarray(self.widths)
        e = 10.0 * np.log10(e + 1e-10)
        self.erb_state = (e * (1 - self.alpha) + self.erb_state * self.alpha).astype(np.float32)
        fe = ((e - self.erb_state) / 40.0).astype(np.float32)
        x = X[: self.nb_df]
        self.unit_state = (np.abs(x) * (1 - self.alpha) + self.unit_state * self.alpha).astype(np.float32)
        fs = (x / np.sqrt(self.unit_state)).astype(np.complex64)
        return fe, fs

    def _synthesis(self, Y: np.ndarray) -> np.ndarray:
        x = np.fft.irfft(Y, n=self.fft).astype(np.float32) * self.fft * self.win
        out = x[: self.hop] + self.syn
        self.syn = x[self.hop:].copy()
        return out

    def _run(self, fe: np.ndarray, fs: np.ndarray):
        """The three graphs over S frames of features (already shifted by the conv lookahead)."""
        t0 = time.perf_counter()
        feat_erb = fe[None, None]  # [1,1,S,32]
        feat_spec = np.stack((fs.real, fs.imag))[None].astype(np.float32)  # [1,2,S,96]
        e0, e1, e2, e3, emb, c0, lsnr = self.enc.run(None, {"feat_erb": feat_erb, "feat_spec": feat_spec})
        m = self.erb_dec.run(None, {"emb": emb, "e3": e3, "e2": e2, "e1": e1, "e0": e0})[0]
        coefs = self.df_dec.run(None, {"emb": emb, "c0": c0})[0]
        self.model_ms += (time.perf_counter() - t0) * 1000
        return m[0, 0], coefs[0], lsnr.reshape(-1)

    def _enhance(self, Xw: np.ndarray, t_idx: np.ndarray, m: np.ndarray, coefs: np.ndarray,
                 lsnr: np.ndarray) -> np.ndarray:
        """Enhanced spectra of frames t_idx (indices into Xw) from their gains m and coefs. Xw must hold
        df_lookahead frames after the last one and order-1-df_lookahead before the first (zeros where missing)."""
        Y = Xw[t_idx] * m[:, self.band_of]
        T = len(t_idx)
        c = coefs.reshape(T, self.nb_df, self.order, 2)
        c = c[..., 0] + 1j * c[..., 1]  # [T, F, order]
        pre = self.order - 1 - self.df_la
        acc = np.zeros((T, self.nb_df), np.complex64)
        for o in range(self.order):
            acc += Xw[t_idx - pre + o, : self.nb_df] * c[:, :, o]
        Y[:, : self.nb_df] = acc
        Y[lsnr < self.min_db] = 0
        if self.lim > 0:
            Y = Y * (1 - self.lim) + Xw[t_idx] * self.lim
        return Y.astype(np.complex64)

    # ---------------------------------------------------------------- whole sequence (reference)
    def whole(self, x: np.ndarray, sr: int = RATE) -> np.ndarray:
        """Full-sequence enhancement of x (16 kHz, or 48 kHz with sr=48000), no delay, same length."""
        x = np.asarray(x, np.float32)
        x48 = self._up_whole(x) if sr == RATE else x.copy()
        n = len(x48)
        pad = (self.fft - self.hop)
        x48p = np.concatenate((x48, np.zeros(pad + self.hop, np.float32)))
        save = (self.ana, self.syn, self.erb_state, self.unit_state)
        self.ana = np.zeros(self.fft - self.hop, np.float32)
        self.syn = np.zeros(self.fft - self.hop, np.float32)
        self.erb_state = np.linspace(-60.0, -90.0, self.nb_erb).astype(np.float32)
        self.unit_state = np.linspace(0.001, 0.0001, self.nb_df).astype(np.float32)
        try:
            T = len(x48p) // self.hop
            X = np.zeros((T, self.fft // 2 + 1), np.complex64)
            FE = np.zeros((T, self.nb_erb), np.float32)
            FS = np.zeros((T, self.nb_df), np.complex64)
            for t in range(T):
                X[t] = self._analysis(x48p[t * self.hop:(t + 1) * self.hop])
                FE[t], FS[t] = self._features(X[t])
            la = self.conv_la
            FEs = np.concatenate((FE[la:], np.zeros((la, self.nb_erb), np.float32)))
            FSs = np.concatenate((FS[la:], np.zeros((la, self.nb_df), np.complex64)))
            m, coefs, lsnr = self._run(FEs, FSs)
            pre = self.order - 1 - self.df_la
            Xw = np.concatenate((np.zeros((pre, X.shape[1]), np.complex64), X,
                                 np.zeros((self.df_la, X.shape[1]), np.complex64)))
            Y = self._enhance(Xw, np.arange(T) + pre, m, coefs, lsnr)
            out = np.concatenate([self._synthesis(Y[t]) for t in range(T)])
        finally:
            self.ana, self.syn, self.erb_state, self.unit_state = save
        y48 = out[pad: pad + n]
        return self._down_whole(y48) if sr == RATE else y48

    def _up_whole(self, x: np.ndarray) -> np.ndarray:
        z = np.zeros(len(x) * UP, np.float32)
        z[::UP] = x * UP
        d = (len(self._h) - 1) // 2
        return np.convolve(z, self._h, "full")[d: d + len(z)].astype(np.float32)

    def _down_whole(self, y: np.ndarray) -> np.ndarray:
        d = (len(self._h) - 1) // 2
        return np.convolve(y, self._h, "full")[d: d + len(y)][::UP].astype(np.float32)

    # ---------------------------------------------------------------- streaming
    def process(self, x: np.ndarray) -> np.ndarray:
        """x: float32 at 16 kHz (any length). Returns as many samples, delayed by self.delay."""
        x = np.asarray(x, np.float32)
        z = np.zeros(len(x) * UP, np.float32)
        z[::UP] = x * UP
        self.in48 = np.concatenate((self.in48, self.up(z)))
        outs = []
        while len(self.in48) >= self.hop:
            frame, self.in48 = self.in48[: self.hop], self.in48[self.hop:]
            X = self._analysis(frame)
            fe, fs = self._features(X)
            self.X.append(X)
            self.FE.append(fe)
            self.FS.append(fs)
            self.n += 1
            ready = self.n - max(self.conv_la, self.df_la)  # frames whose lookahead is known
            if ready - self.done >= self.block:
                outs.append(self._emit(ready))
        if outs:
            y48 = np.concatenate(outs)
            self.fifo = np.concatenate((self.fifo, self.down(y48)[::UP]))
        if len(self.fifo) < len(x):  # never expected (the delay covers a whole block): keep the length anyway
            self.underruns += 1
            self.fifo = np.concatenate((np.zeros(len(x) - len(self.fifo), np.float32), self.fifo))
        y, self.fifo = self.fifo[: len(x)], self.fifo[len(x):]
        return y

    def _emit(self, ready: int) -> np.ndarray:
        """Synthesise frames done..ready-1 (absolute indices) with the streamable graphs: their GRU states and the
        previous frames of the time convolutions carry over, so the stream equals whole()."""
        first, last = self.done, ready  # [first, last)
        la = self.conv_la
        fe = np.stack([self._fe(t + la) for t in range(first, last)])[None, None]       # [1,1,B,32]
        fsc = np.stack([self._fs(t + la) for t in range(first, last)])
        fs = np.stack((fsc.real, fsc.imag))[None].astype(np.float32)                     # [1,2,B,96]
        t0 = time.perf_counter()
        st = self.st
        e0, e1, e2, e3, emb, c0, lsnr, st["enc0"] = self.enc_s.run(None, {
            "feat_erb": fe, "feat_spec": fs, "feat_erb_pasado": st["erb_past"], "feat_spec_pasado": st["spec_past"],
            "h0": st["enc0"]})
        st["erb_past"] = np.concatenate((st["erb_past"], fe), axis=2)[:, :, -st["erb_past"].shape[2]:]
        st["spec_past"] = np.concatenate((st["spec_past"], fs), axis=2)[:, :, -st["spec_past"].shape[2]:]
        m, st["erb0"], st["erb1"] = self.erb_dec_s.run(None, {"emb": emb, "e3": e3, "e2": e2, "e1": e1, "e0": e0,
                                                             "h0": st["erb0"], "h1": st["erb1"]})
        coefs, _a, st["df0"], st["df1"] = self.df_dec_s.run(None, {"emb": emb, "c0": c0, "c0_pasado": st["c0_past"],
                                                                  "h0": st["df0"], "h1": st["df1"]})
        st["c0_past"] = np.concatenate((st["c0_past"], c0), axis=2)[:, :, -st["c0_past"].shape[2]:]
        self.model_ms += (time.perf_counter() - t0) * 1000
        pre = self.order - 1 - self.df_la
        lo = first - pre
        Xw = np.stack([self._x(t) for t in range(lo, last + self.df_la)])
        if self.lim >= 1.0:
            Y = Xw[pre: pre + last - first]
        else:
            Y = self._enhance(Xw, np.arange(first, last) - lo, m[0, 0], coefs[0], lsnr.reshape(-1))
        out = np.concatenate([self._synthesis(Y[i]) for i in range(len(Y))])
        self.done = last
        keep = max(0, self.done - self.order - la - 2)  # what no later block can need
        if keep > self.base:
            k = keep - self.base
            del self.X[:k], self.FE[:k], self.FS[:k]
            self.base = keep
        return out

    def _x(self, t: int) -> np.ndarray:
        i = t - self.base
        return self.X[i] if 0 <= i < len(self.X) else np.zeros(self.fft // 2 + 1, np.complex64)

    def _fe(self, t: int) -> np.ndarray:
        i = t - self.base
        return self.FE[i] if 0 <= i < len(self.FE) else np.zeros(self.nb_erb, np.float32)

    def _fs(self, t: int) -> np.ndarray:
        i = t - self.base
        return self.FS[i] if 0 <= i < len(self.FS) else np.zeros(self.nb_df, np.complex64)


# ------------------------------------------------------------------ noise gate
class Puerta:
    """A streaming noise gate like LSP gate_mono (RMS sidechain, 10 ms reactivity): gain 1 above the threshold,
    `reduction` dB below threshold * zone, a smooth (dB-linear) curve in between; open again in `attack` ms,
    kept open `hold` ms after the level falls under the threshold, closed in `release` ms. 1 ms resolution, the
    gain interpolated inside each millisecond. Attack and release are the times the gain (in dB) takes to make ~95 %
    of a change, so a 300 ms release closes the 60 dB in ~0.3 s, as the knob says."""

    SUB = RATE // 1000  # 16 samples: 1 ms

    def __init__(self, umbral_db: float = -24.0, reduccion_db: float = 60.0, ataque_ms: float = 5.0,
                 mantener_ms: float = 250.0, soltar_ms: float = 300.0, activa: bool = True, zona: float = 0.5,
                 reactividad_ms: float = 10.0):
        self.zona = float(zona)
        self.react = float(reactividad_ms)
        self.set(umbral_db=umbral_db, reduccion_db=reduccion_db, ataque_ms=ataque_ms, mantener_ms=mantener_ms,
                 soltar_ms=soltar_ms, activa=activa)
        self.reset()

    def set(self, umbral_db=None, reduccion_db=None, ataque_ms=None, mantener_ms=None, soltar_ms=None,
            activa=None) -> None:
        if umbral_db is not None:
            self.thr = min(1.0, 10 ** (float(umbral_db) / 20))
        if reduccion_db is not None:
            self.red = 10 ** (-abs(float(reduccion_db)) / 20)
        if ataque_ms is not None:  # the gain moves in dB: ~95 % of the way in this many ms
            self.k_att = 1 - math.exp(-3.0 / max(0.1, float(ataque_ms)))
        if mantener_ms is not None:
            self.hold = max(0, int(float(mantener_ms)))
        if soltar_ms is not None:
            self.k_rel = 1 - math.exp(-3.0 / max(0.1, float(soltar_ms)))
        if activa is not None:
            self.activa = bool(activa)

    def reset(self) -> None:
        self.env = 0.0
        self.g = 1.0 if not getattr(self, "activa", True) else self.red
        self.held = 0
        self.rest = np.zeros(0, np.float32)
        self.k_env = 1 - math.exp(-1.0 / self.react)

    def _curve(self, lvl: float) -> float:
        lo = self.thr * self.zona
        if lvl >= self.thr:
            return 1.0
        if lvl <= lo:
            return self.red
        f = math.log(lvl / lo) / math.log(self.thr / lo)  # 0..1 across the zone, in dB
        f = f * f * (3 - 2 * f)
        return math.exp(math.log(self.red) * (1 - f))

    def process(self, x: np.ndarray) -> np.ndarray:
        """float32 16 kHz in, same length out (no delay)."""
        x = np.asarray(x, np.float32)
        if not self.activa:
            self.g = 1.0
            return x
        n = len(x) // self.SUB * self.SUB
        out = np.empty_like(x)
        if n:
            ms = (x[:n].reshape(-1, self.SUB) ** 2).mean(axis=1).tolist()
            gains = np.empty(len(ms) + 1, np.float32)
            gains[0] = self.g
            env, g, held = self.env, self.g, self.held
            ke, ka, kr, thr, hold = self.k_env, self.k_att, self.k_rel, self.thr, self.hold
            for i, p in enumerate(ms):
                env += ke * (p - env)
                lvl = math.sqrt(env)
                if lvl >= thr:
                    held = hold
                    target = 1.0
                elif held > 0:
                    held -= 1
                    target = 1.0
                else:
                    target = self._curve(lvl)
                lg, lt = math.log(g), math.log(target)
                g = math.exp(lg + (ka if lt > lg else kr) * (lt - lg))
                gains[i + 1] = g
            self.env, self.g, self.held = env, g, held
            ramp = np.repeat(gains[:-1], self.SUB) + np.repeat(np.diff(gains), self.SUB) * \
                np.tile((np.arange(self.SUB, dtype=np.float32) + 1) / self.SUB, len(ms))
            out[:n] = x[:n] * ramp
        if n < len(x):
            out[n:] = x[n:] * self.g
        return out


# ------------------------------------------------------------------ the chain the ear uses
class Cadena:
    """DeepFilter then Puerta on the ear's int16 hops, from the mic.* settings (live). `mic.ruido` False (or
    `mic.supresor` 0) bypasses the suppressor: no model, no analysis, only a delay line of the same length, so the
    stream never jumps; turned on again it starts from fresh normalisation states (they settle in ~1 s). Without
    the model only the gate runs; self.por_que says why."""

    def __init__(self, settings: dict | None = None, log=None, model_dir: Path | str | None = None,
                 modelo: bool = True, **kw):
        """modelo False: only the gate (no DeepFilterNet loaded, no delay): what the ear builds while the suppressor
        is off, so an unused suppressor costs neither CPU nor latency."""
        self.log = log or globals()["log"]
        self.df: DeepFilter | None = None
        self.por_que = ""
        d = Path(model_dir or MODEL_DIR)
        if not modelo:
            self.por_que = "supresor apagado: solo la puerta"
        elif not modelo_listo(d):
            self.por_que = f"sin el modelo DeepFilterNet3 en {d} (python supresor.py instalar): solo la puerta"
            self.log(self.por_que)
        else:
            try:
                self.df = DeepFilter(d, **kw)
            except Exception as exc:  # noqa: BLE001
                self.por_que = f"DeepFilterNet3 no arrancó ({type(exc).__name__}: {exc}): solo la puerta"
                self.log(self.por_que)
        self.puerta = Puerta()
        self.supresor_on = True
        self._line = np.zeros(self.df.delay if self.df is not None else 0, np.float32)  # bypass delay line
        self._cpu_ms = 0.0
        self.set(settings or {})

    @property
    def delay_ms(self) -> float:
        return (self.df.delay * 1000 / RATE) if self.df is not None else 0.0

    def estado(self) -> dict:
        return {"engine": "deepfilter" if self.df is not None and self.supresor_on else "",
                "delay_ms": round(self.delay_ms, 1), "cpu_ms": round(self._cpu_ms, 2),
                "puerta": bool(self.puerta.activa), "por_que": self.por_que}

    def set(self, settings: dict) -> None:
        def get(k):
            v = settings.get(k)
            return DEFAULTS[k] if v is None else v
        on = bool(settings.get("mic.ruido", True)) and float(get("mic.supresor")) > 0
        if self.df is not None:
            if on and not self.supresor_on:
                self.df.reset()  # back from the bypass: fresh states, the same fixed delay
            self.df.set(float(get("mic.supresor")) if on else 0.0)
        self.supresor_on = on
        # Windows: «Volumen del micrófono» past 100 % (the endpoint stops there), as gain before the suppressor/gate
        try:
            g = float(settings.get("mic.ganancia") or 100) if sys.platform == "win32" else 100.0
        except (TypeError, ValueError):
            g = 100.0
        self.pre = max(1.0, min(1.5, g / 100))
        self.puerta.set(umbral_db=get("mic.puerta_umbral"), reduccion_db=get("mic.puerta_reduccion"),
                        ataque_ms=get("mic.puerta_ataque"), mantener_ms=get("mic.puerta_mantener"),
                        soltar_ms=get("mic.puerta_soltar"), activa=bool(get("mic.puerta")))

    def process_float(self, x: np.ndarray) -> np.ndarray:
        if getattr(self, "pre", 1.0) != 1.0:
            x = np.clip(x * self.pre, -1.0, 1.0)
        if self.df is not None:
            if self.supresor_on:
                x = self.df.process(x)
            elif len(self._line):  # bypass: the same delay, nothing else
                buf = np.concatenate((self._line, x))
                x, self._line = buf[: len(x)], buf[len(x):]
        return self.puerta.process(x)

    def process(self, raw: bytes) -> bytes:
        t0 = time.perf_counter()
        x = np.frombuffer(raw[: len(raw) // 2 * 2], np.int16).astype(np.float32) / 32768
        y = self.process_float(x)
        out = np.clip(y * 32768, -32768, 32767).astype(np.int16).tobytes()
        self._cpu_ms += 0.05 * ((time.perf_counter() - t0) * 1000 - self._cpu_ms)  # running mean per call
        return out


if __name__ == "__main__":
    if sys.argv[1:2] == ["instalar"]:
        print(instalar())
    elif sys.argv[1:2] == ["convertir"]:
        print(convertir(sys.argv[2] if len(sys.argv) > 2 else None))
    elif sys.argv[1:2] == ["estado"]:
        print("listo" if modelo_listo() else f"falta el modelo en {MODEL_DIR}")
    else:
        print("uso: supresor.py instalar | estado")
