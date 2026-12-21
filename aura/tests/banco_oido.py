"""Bench of the ear, offline: recorded turns go through the real ear (ear_worker.py, Silero + Canary, the cloud
only if asked) in real time, with her own voice mixed in as a speaker echo, and the script measures:

- latency: end of his speech (Silero, offline) -> the final text event (turn close + transcription), per turn;
- what would reach her: each text through the app's acoustic filter (voice.drop_reason, when present), split
  into «dirigido» (him, to her: must pass), «eco» (her own voice back through the speakers) and «fondo»
  (other voices, far or faint): false accepts = eco/fondo turns that pass;
- cloud cost: calls and tokens of the ear's cloud transcription (cloud_stats).

    .venv/Scripts/python.exe aura/tests/banco_oido.py --set DIR [--nube] [--json out.json] [--ear aura_dir]

DIR holds 16 kHz mono wavs and `etiquetas.json`: [{"wav": "x.wav", "kind": "dirigido|eco|fondo",
"said": "what she was saying (eco)", "ref": "what he said"}...]. Turns of kind «eco» are played with the ear told
that she is sounding ({"tts": true}), as it happens live. With --tts DIR, her cached voice clips (24 kHz raw PCM,
~/.cache/aura/tts_cache) are added as synthetic echo (attenuated, muffled, with a room tail) and one of his
directed turns is played over one of them (a real barge-in, must pass). Nothing is played or recorded on this
computer's devices: the ear reads the composed file through ffmpeg. --nube lets the ear use Gemini as it would
live (engaged: a conversation open); without it the ear is local only. Use --datos so the ear's saved turns do
not land among the user's own.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
RATE = 16_000
HOP = 512
LEAD_S, GAP_S = 3.0, 4.5


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32)
        if w.getnchannels() == 2:
            x = x[::2]
        if w.getframerate() != RATE:
            n = int(len(x) * RATE / w.getframerate())
            x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    return x


def synth_echo(pcm24: bytes, db: float = -27.0, seed: int = 0) -> np.ndarray:
    """Her voice as the mic gets it from the speakers after an imperfect echo canceller: 16 kHz, muffled,
    a short room tail, at `db` dBFS (the residuals seen live were -25..-33 dBFS)."""
    x = np.frombuffer(pcm24, np.int16).astype(np.float32)
    n = int(len(x) * RATE / 24000)
    x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    x = np.convolve(x, np.ones(4, np.float32) / 4, "same")  # small speaker: highs lost
    rng = np.random.default_rng(seed)
    ir = rng.standard_normal(int(0.15 * RATE)).astype(np.float32) * np.exp(-np.arange(int(0.15 * RATE)) / 600)
    ir[0] = 6.0
    x = np.convolve(x, ir / np.abs(ir).sum() * 3, "full")[: n + int(0.15 * RATE)]
    r = float(np.sqrt(np.mean(x ** 2))) or 1.0
    return (x * (32768 * 10 ** (db / 20) / r)).astype(np.float32)


def speech_end(x: np.ndarray, vad, off: float = 0.35) -> float:
    """Seconds into x where the last voiced hop ends (Silero, like the ear)."""
    vad.reset()
    last = 0
    for i in range(len(x) // HOP):
        if vad((x[i * HOP:(i + 1) * HOP] / 32768).astype(np.float32)) >= off:
            last = i + 1
    return last * HOP / RATE


def compose(items: list[dict], vad) -> tuple[np.ndarray, list[dict]]:
    parts = [np.zeros(int(LEAD_S * RATE), np.float32)]
    t = LEAD_S
    segs = []
    for it in items:
        x = it["audio"]
        seg = dict(it, start=t, dur=len(x) / RATE, end=t + speech_end(x, vad))
        seg.pop("audio")
        segs.append(seg)
        parts += [x, np.zeros(int(GAP_S * RATE), np.float32)]
        t += len(x) / RATE + GAP_S
    return np.clip(np.concatenate(parts), -32768, 32767).astype(np.int16), segs


def run_ear(wav: Path, segs: list[dict], ear_dir: Path, cloud: bool, env_extra: dict) -> list[tuple[float, dict]]:
    env = dict(os.environ, PYTHONNOUSERSITE="1", AURA_SPEECH_LANGUAGE="es", **env_extra)
    if not cloud:
        env["AURA_STT"] = "local"
    py = Path(os.environ.get("AURA_BANCO_PY") or (ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32"
                                                                   else "bin/python")))  # a worktree: its venv
    import locale  # the ear (python -I) writes its pipe in the locale's encoding, as the app reads it
    p = subprocess.Popen([str(py), "-I", str(ear_dir / "ear_worker.py"), f"file:{wav}"], env=env, text=True,
                         encoding=locale.getencoding(), errors="replace", stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    evs: list[tuple[float, dict]] = []
    q: queue.Queue = queue.Queue()

    def reader():
        for line in p.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if "level" in m:
                continue
            q.put((time.monotonic(), m))
        q.put(None)

    threading.Thread(target=reader, daemon=True).start()
    threading.Thread(target=lambda: [None for _ in p.stderr], daemon=True).start()

    def send(obj):
        try:
            p.stdin.write(json.dumps(obj) + "\n")
            p.stdin.flush()
        except OSError:
            pass

    t0 = None
    plan = []  # (audio time, command)
    for s in segs:
        if s["kind"] == "eco" or s.get("tts"):
            plan += [(s["start"] - 0.2, {"tts": True}), (s["start"] + s["dur"] + 0.25, {"tts": False})]
    plan.sort(key=lambda a: a[0])
    while True:
        try:
            item = q.get(timeout=0.02)
        except queue.Empty:
            item = ()
        if item is None:
            break
        if item:
            evs.append(item)
            m = item[1]
            if m.get("ready"):
                t0 = item[0] + 0.15  # ffmpeg starts right after the ear is ready (calibrated below)
                send({"engaged": True})
        if t0 is not None:
            while plan and time.monotonic() - t0 >= plan[0][0]:
                send(plan.pop(0)[1])
    p.wait(10)
    return evs


def calibrate(evs, segs) -> float:
    """t0 (monotonic) of audio time 0: the first speech start minus the first segment's start (+128 ms)."""
    first = next(t for t, m in evs if m.get("speech") is True)
    return first - (segs[0]["start"] + 0.128 + 0.1)


def assign(evs, segs, t0) -> list[dict]:
    """Each final text (in order) to the segment its utterance started in."""
    out = {i: [] for i in range(len(segs))}
    starts = []
    for t, m in evs:
        a = t - t0
        if m.get("speech") is True:
            starts.append(a)
        if m.get("final") and "text" in m:
            st = starts.pop(0) if starts else a
            i = next((k for k, s in enumerate(segs) if s["start"] - 0.6 <= st <= s["start"] + s["dur"] + 0.6), None)
            if i is not None:
                out[i].append(dict(m, _t=a, _start=st))
        if m.get("speech") is False and m.get("dropped") and starts:
            starts.pop(0)
    return [dict(s, texts=out[i]) for i, s in enumerate(segs)]


def score(rows: list[dict], decide) -> dict:
    res = {"dirigido": [0, 0], "eco": [0, 0], "fondo": [0, 0]}
    lat = []
    for r in rows:
        passed = [m for m in r["texts"] if decide(m, r)]
        res[r["kind"]][0] += 1
        res[r["kind"]][1] += bool(passed)
        r["pasa"] = [m["text"] for m in passed]
        if r["kind"] == "dirigido" and r["texts"]:
            lat.append(round((r["texts"][-1]["_t"] - r["end"]) * 1000))
    return {"filas": res, "lat_ms": lat}


def old_decide(m: dict, r: dict) -> bool:
    """The app before 20/12 night: any text with words, except a cloud-only single word, passes the acoustic
    stage in a conversation (the LLM may still ignore it later)."""
    sys.path.insert(0, str(HERE))
    import voice
    t = "" if m.get("empty") else (m.get("text") or "").strip()
    if not t or not voice.looks_real(t):
        return False
    if m.get("stt") not in (None, "local") and not (m.get("local") or "").strip() and " " not in t:
        return False
    return not voice.is_echo(t, r.get("said") or "")


def new_decide(his_db):
    sys.path.insert(0, str(HERE))
    import voice

    def f(m: dict, r: dict) -> bool:
        t = "" if m.get("empty") else (m.get("text") or "").strip()
        if not t or not voice.looks_real(t) or voice.is_echo(t, r.get("said") or ""):
            return False
        named = voice.is_named(t, m.get("local") or "")
        return not voice.drop_reason(t, local=m.get("local"), stt=m.get("stt"), echo=bool(m.get("echo")),
                                     db=m.get("db"), his_db=his_db, named=named,
                                     stop=voice.is_stop(t, True) if m.get("echo") else False)
    return f


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True)
    ap.add_argument("--tts", default="")
    ap.add_argument("--nube", action="store_true")
    ap.add_argument("--json", default="")
    ap.add_argument("--ear", default=str(HERE))
    ap.add_argument("--his-db", type=float, default=None)
    ap.add_argument("--datos", default="", help="LOCALAPPDATA for the ear (its saved turns go there, never to "
                    "the user's); it needs Aura/models (and Aura/intent) inside, e.g. as links")
    a = ap.parse_args()
    sys.path.insert(0, str(HERE))
    import ear_worker
    vad = ear_worker.Vad()
    d = Path(a.set)
    items = []
    for e in json.loads((d / "etiquetas.json").read_text(encoding="utf-8")):
        items.append(dict(e, audio=read_wav(d / e["wav"])))
    if a.tts:
        clips = sorted(Path(a.tts).glob("*.pcm"))
        directed = [i for i in items if i["kind"] == "dirigido"]
        for k, c in enumerate(clips):
            echo = synth_echo(c.read_bytes(), seed=k)
            items.append({"wav": f"eco-sintetico-{k}", "kind": "eco", "said": "", "audio": echo})
        if clips and directed:  # a real barge-in: him over her echo, while she sounds
            him = directed[-1]["audio"]
            echo = synth_echo(clips[0].read_bytes(), seed=9)
            n = max(len(him) + RATE // 2, len(echo))
            mix = np.zeros(n, np.float32)
            mix[: len(echo)] += echo
            mix[RATE // 2: RATE // 2 + len(him)] += him
            items.append({"wav": "interrupcion:" + directed[-1]["wav"], "kind": "dirigido", "tts": True,
                          "said": "", "audio": mix})
    # the first turn calibrates the clock: a directed one
    items.sort(key=lambda i: i["kind"] != "dirigido")
    first, rest = items[0], items[1:]
    rng = np.random.default_rng(7)
    rng.shuffle(rest)
    items = [first] + list(rest)
    x, segs = compose(items, vad)
    tmp = Path(tempfile.mkdtemp()) / "sesion.wav"
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(x.tobytes())
    env_extra = {}
    if a.datos:
        env_extra["LOCALAPPDATA"] = a.datos
        env_extra["XDG_CACHE_HOME"] = str(Path(a.datos) / "cache")
    if a.nube:
        sys.path.insert(0, str(HERE / "banco"))
        from correr import clave  # the .env key, never shown
        env_extra["GEMINI_API_KEY"] = clave(Path(os.environ.get("AURA_ENV_FILE") or ROOT / ".env"), "GEMINI_API_KEY")
    print(f"sesión: {len(x) / RATE:.0f} s, {len(segs)} turnos; oído: {a.ear}; nube: {a.nube}", flush=True)
    evs = run_ear(tmp, segs, Path(a.ear), a.nube, env_extra)
    t0 = calibrate(evs, segs)
    rows = assign(evs, segs, t0)
    stats = [m["cloud_stats"] for _, m in evs if m.get("cloud_stats")]
    cloud = stats[-1] if stats else {}
    his = a.his_db
    if his is None:
        named_db = [m.get("db") for r in rows if r["kind"] == "dirigido" for m in r["texts"]
                    if m.get("db") is not None and "aura" in (m.get("text") or "").lower()]
        his = float(np.median(named_db)) if named_db else None
    report = {"antes": score(json.loads(json.dumps(rows)), old_decide)}
    try:
        report["ahora"] = score(json.loads(json.dumps(rows)), new_decide(his))
    except AttributeError:
        pass
    for r in rows:
        print(f"{r['kind']:9s} {r['wav'][:34]:34s} fin={r['end'] - r['start']:5.2f}s -> " + " | ".join(
            f"[{m.get('stt')}{'/eco' if m.get('echo') else ''}"
            f"{'' if m.get('db') is None else ' %.0fdB' % m['db']} +{(m['_t'] - r['end']) * 1000:.0f}ms] "
            f"«{(m.get('text') or '')[:48]}» (local «{(m.get('local') or '')[:30]}»)"
            for m in r["texts"]))
    print("nube:", json.dumps(cloud))
    for k, v in report.items():
        f = v["filas"]
        lat = sorted(v["lat_ms"])
        med = lat[len(lat) // 2] if lat else None
        print(f"{k}: dirigidos que pasan {f['dirigido'][1]}/{f['dirigido'][0]}, eco que pasa "
              f"{f['eco'][1]}/{f['eco'][0]}, fondo que pasa {f['fondo'][1]}/{f['fondo'][0]}; "
              f"fin de habla -> texto: mediana {med} ms, {lat}")
    if a.json:
        Path(a.json).write_text(json.dumps({"rows": rows, "cloud": cloud, "report": report}, ensure_ascii=False,
                                           indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
