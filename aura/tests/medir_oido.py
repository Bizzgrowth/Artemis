"""The real ear on real recordings, one after another: when his first word shows, and how long after he stops the text is there.

    .venv/bin/python aura/tests/medir_oido.py folder|a.wav b.wav…      env AURA_DICTADO=siempre|no, REPOSO=1 (nobody talking with her), ANTES=s of silence first
Not a test_*: it takes as long as the recordings do, and with the dictation on they go to the browser's recogniser."""
import glob, json, os, subprocess, sys, tempfile, threading, time, wave
HERE = os.path.dirname(os.path.abspath(__file__))
fs = [g for a in sys.argv[1:] for g in (sorted(glob.glob(a + "/*.wav")) if os.path.isdir(a) else [a])]
pcm, marcas = b"\0" * 32000 * int(os.environ.get("ANTES", "8")), []
for f in fs:
    w = wave.open(f); x = w.readframes(w.getnframes()); a = len(pcm) / 32000
    pcm += x; marcas.append((os.path.basename(f), a, len(pcm) / 32000)); pcm += b"\0" * int(32000 * 3.6)
t = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
with wave.open(t.name, "wb") as o: o.setnchannels(1), o.setsampwidth(2), o.setframerate(16000), o.writeframes(pcm)
env = {**os.environ, "AURA_EAR_ABIERTO": "1", "AURA_DICTADO": os.environ.get("AURA_DICTADO", "siempre")}
p = subprocess.Popen([sys.executable, "-I", os.path.join(HERE, "..", "ear_worker.py"), "file:" + t.name], env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
p.stdin.write(json.dumps({"engaged": not os.environ.get("REPOSO"), "vocab": os.environ.get("AURA_STT_VOCAB", "MiCad, Claude, Brave")}) + "\n"); p.stdin.flush()
ev, abre, primero, ncamb, res, cierra = [], 0, None, 0, [], 0
for l in p.stdout:
    m, n = json.loads(l), time.monotonic()
    if m.get("speech") is True: abre, primero, ncamb = n, None, 0
    if m.get("speech") is False: cierra = n; m.get("dropped") and res.append((n, "TIRADO", None, 0, 0, m))
    if m.get("draft"): ncamb += 1; primero = primero or n - abre
    if m.get("error"): print("error", m["error"][:200])
    if "text" in m: res.append((n, m["text"], primero, ncamb, n - cierra, m)); 
    if os.environ.get("VER") and "level" not in m: print(f"{n - abre:6.2f}", str(m)[:200], flush=True)
    if os.environ.get("VER") is None and ("text" in m or m.get("dropped")):
        q = res[-1]; print(f"1ª {q[2] and round(q[2], 1)} s · {q[3]:3} cambios · texto +{q[4]:.1f} s · {q[5].get('stt', '')} · {q[1][:230]}", flush=True)
os.unlink(t.name)
