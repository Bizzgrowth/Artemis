"""Live dictation: what he says, word by word, while he says it.

It is Linky's dictation (his own project, web/client/src/features/chat/useVoice.ts and web/shared/dictation.ts):
the browser's speech recognition, continuous and with provisional text, resumed by itself when the browser cuts it, its
pieces joined without repeating what is at the seam. Here nobody has a page open, so the ear keeps one: a Chrome with no
window and a profile of its own, fed only with the voice the ear has already told apart from noise (never the open mic).

Measured with 29 real sentences of his (a PC at load 15): first words at ~1.2 s of talking, the whole text ~0.5 s
after the turn closes, none of the long ones lost. Free. Below ~1 s of voice it often gives nothing: the ear's own model
and the cloud stay for that, for a PC without Chrome and for being offline.

    d = Dictado("es-CO", on_text); d.empieza(uid); d.oye(uid, pcm, voz=True); d.fin(uid).wait(0.6)
"""

from __future__ import annotations

import base64
import ctypes
import http.server
import json
import os
import queue
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time

RATE = 16000
LOTE = 3            # hops (32 ms each) sent together
ATRASO_S = 0.25     # further behind than this, silences are skipped until it catches up
ARRANQUE_S = 30     # a PC under load needs its time
CAIDA_S = 60        # out of service this long after failing

PAGINA = """<!doctype html><meta charset=utf-8><script>
const T='__T__', S=new Map(); let n=0;
const di=o=>fetch('/'+T+'/ev',{method:'POST',body:JSON.stringify({...o,n:++n}),keepalive:true}).catch(()=>0);
// --- Linky, web/shared/dictation.ts: joinSegments
const hs=s=>s.replace(/^[ \\t]+|[ \\t]+$/g,''), core=w=>w.toLowerCase().replace(/[^\\p{L}\\p{N}]/gu,'');
function une(p,q){const a=hs(p);let b=hs(q);if(!a)return b;if(!b)return a;const aw=a.split(/\\s+/),bw=b.split(/\\s+/);
 for(let k=Math.min(8,aw.length,bw.length);k>=1;k--){const t=aw.slice(-k).map(core).join(' ');
  if(t&&t===bw.slice(0,k).map(core).join(' ')&&(k>=2||t.length>=4)){b=bw.slice(k).join(' ');break}}
 if(!b)return a;if(/^[,.;:!?…)]/.test(b))return a+b;return (/[^.]\\.$/.test(a)&&/^\\p{Ll}/u.test(b)?a.slice(0,-1):a)+' '+b}
(async()=>{let ac;try{ac=new AudioContext({sampleRate:16000,sinkId:{type:'none'}})}catch(e){ac=new AudioContext({sampleRate:16000})}
 await ac.resume(); const R=window.SpeechRecognition||window.webkitSpeechRecognition; if(!R)return di({mal:'sin reconocimiento'});
 const manda=s=>di({u:s.u,f:s.f,i:s.i});
 // --- Linky, useVoice.ts: startBrowser (continuous, provisional text, resumed when the browser cuts it)
 function lanza(s){const r=new R();r.lang=s.l[0];r.continuous=true;r.interimResults=true;r.maxAlternatives=1;s.c=0;const t0=Date.now();let oyo=false;
  r.onresult=e=>{if(s.x)return;oyo=true;let i='';for(let k=e.resultIndex;k<e.results.length;k++){const q=e.results[k],t=(q[0]&&q[0].transcript)||'';
    if(q.isFinal){if(k>=s.c){s.f=une(s.f,t);s.c=k+1}}else i+=' '+t} s.i=i.replace(/\\s+/g,' ').trim();manda(s)};
  r.onerror=e=>{if(s.x||e.error==='aborted'||e.error==='no-speech')return;
    if(e.error==='language-not-supported'&&s.l.length>1){s.l.shift();return} s.mal=e.error;di({u:s.u,mal:e.error})};
  r.onend=()=>{if(s.x)return;if(s.i){s.f=une(s.f,s.i);s.i='';manda(s)}
    if(s.fin||s.mal){di({u:s.u,fin:1});S.delete(s.u);return}
    s.v=!oyo&&Date.now()-t0<1500?s.v+1:0;if(s.v>4){di({u:s.u,mal:'se corta'});return} try{lanza(s)}catch(e){di({u:s.u,mal:String(e)})}};
  s.r=r;r.start(s.d.stream.getAudioTracks()[0])}
 const es=new EventSource('/'+T+'/audio'), on=(k,f)=>es.addEventListener(k,e=>{try{f(JSON.parse(e.data))}catch(x){di({mal:String(x)})}});
 on('empieza',m=>{const s={u:m.u,l:m.l,f:'',i:'',c:0,v:0,at:0,d:ac.createMediaStreamDestination()};S.set(m.u,s);lanza(s)});
 on('pcm',m=>{const s=S.get(m.u);if(!s)return;const b=Uint8Array.from(atob(m.b),c=>c.charCodeAt(0)),x=new Int16Array(b.buffer),
   z=ac.createBuffer(1,x.length,16000),d=z.getChannelData(0);for(let k=0;k<x.length;k++)d[k]=x[k]/32768;
   const q=ac.createBufferSource();q.buffer=z;q.connect(s.d);s.at=Math.max(s.at,ac.currentTime+0.02);q.start(s.at);s.at+=z.duration});
 on('fin',m=>{const s=S.get(m.u);if(!s)return;s.fin=1;setTimeout(()=>{try{s.r.stop()}catch(e){}},Math.max(0,(s.at-ac.currentTime)*1000))});
 on('tira',m=>{const s=S.get(m.u);if(!s)return;s.x=1;S.delete(m.u);try{s.r.abort()}catch(e){}});
 es.onopen=()=>di({listo:1});
})().catch(e=>di({mal:String(e)}));
</script>"""


_VISTO: tuple[float, str] | None = None


def navegador() -> str:
    """A browser whose speech recognition works: Google Chrome (Edge brings its own). Chromium and Brave have the
    function but no service behind it. "" when there is none. Remembered for a minute: looking it up walks the PATH
    (on Windows 100–400 ms), and the menu asks on every turn from the UI thread."""
    global _VISTO
    if os.environ.get("AURA_DICTADO_NAVEGADOR"):
        return os.environ["AURA_DICTADO_NAVEGADOR"]
    if _VISTO and time.monotonic() - _VISTO[0] < 60:
        return _VISTO[1]
    _VISTO = (time.monotonic(), _busca())
    return _VISTO[1]


def _busca() -> str:
    for n in ("google-chrome", "google-chrome-stable", "chrome", "microsoft-edge", "microsoft-edge-stable", "msedge"):
        if p := shutil.which(n):
            return p
    base = [os.environ.get(v, "") for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    rutas = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
             *(os.path.join(b, *r) for r in (("Google", "Chrome", "Application", "chrome.exe"), ("Microsoft", "Edge", "Application", "msedge.exe")) for b in base if b)]
    hay = next((r for r in rutas if os.path.exists(r)), "")
    return hay or (_app_path() if sys.platform == "win32" else "")


def _app_path() -> str:
    """Windows: where the installer registered Chrome or Edge (App Paths), wherever it was installed."""
    import winreg
    for exe in ("chrome.exe", "msedge.exe"):
        for raiz in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(raiz, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                    r = str(winreg.QueryValue(k, None) or "").strip('"')
            except OSError:
                continue
            if r and os.path.exists(r):
                return r
    return ""


def idiomas(lang: str) -> list[str]:
    """What to ask the recogniser for, best first: this PC's own variant of the language («es_CO» -> es-CO), then the language."""
    m = re.match(r"([a-z]{2,3})_([A-Z]{2})", os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "")
    suyo = f"{m.group(1)}-{m.group(2)}" if m and m.group(1) == lang else ""
    comun = {"es": ["es-419", "es-ES"], "en": ["en-US"], "pt": ["pt-BR", "pt-PT"], "zh": ["cmn-Hans-CN"], "ja": ["ja-JP"], "ko": ["ko-KR"],
             "da": ["da-DK"], "sv": ["sv-SE"], "cs": ["cs-CZ"], "el": ["el-GR"], "uk": ["uk-UA"], "hi": ["hi-IN"], "he": ["he-IL"], "ar": ["ar-SA"]}
    return list(dict.fromkeys([x for x in (suyo, *comun.get(lang, [f"{lang}-{lang.upper()}"]), lang) if x]))


def junta(a: str, b: str) -> str:
    """Linky's joinSegments, for the ear's own pieces: what is repeated at the seam goes once, and a full stop the
    transcriber put in the middle of a sentence is taken back."""
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return a or b
    core = lambda w: re.sub(r"[^\w]|_", "", w.lower())  # noqa: E731
    aw, bw = a.split(), b.split()
    for k in range(min(8, len(aw), len(bw)), 0, -1):
        t = " ".join(map(core, aw[-k:]))
        if t.strip() and t == " ".join(map(core, bw[:k])) and (k >= 2 or len(t) >= 4):
            b = " ".join(bw[k:])
            break
    if not b:
        return a
    if b[0] in ",.;:!?…)":
        return a + b
    return f"{a[:-1] if re.search(r'[^.][.]$', a) and b[0].islower() else a} {b}"


class _Texto:
    """The final text of one utterance: what the recogniser closed, or at once what was already on screen."""

    def __init__(self, d: "Dictado", uid: int):
        self.d, self.uid, self.listo, self.t0 = d, uid, threading.Event(), time.monotonic()

    def wait(self, secs: float) -> str:
        self.listo.wait(max(0.0, secs - (time.monotonic() - self.t0)))
        return self.d.texto(self.uid)


class Dictado:
    def __init__(self, langs: list[str], on_text=lambda uid, texto: None, log=lambda m: None):
        self.langs, self.on_text, self.log = langs, on_text, log
        self.exe = navegador()
        self.listo = False
        self.caido_hasta = 0.0
        self.fallos = 0
        self.proc: subprocess.Popen | None = None
        self.job = None  # Windows: the kill-on-close job the browser runs in
        self.sale: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        self.turnos: dict[int, dict] = {}  # uid -> {texto, fin, n, desde, dado, lote}
        self.token = secrets.token_urlsafe(18)
        self.canal = 0
        self.vivo = True

    @property
    def ok(self) -> bool:
        return self.listo and time.monotonic() >= self.caido_hasta

    def arranca(self) -> bool:
        """In its own thread: the ear never waits for it."""
        if not self.exe:
            return False
        threading.Thread(target=self._cuida, daemon=True, name="dictado").start()
        return True

    def cierra(self) -> None:
        self.vivo, self.listo = False, False
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        if self.job is not None:
            self.job.terminate(1)
            self.job.close()
            self.job = None

    # ---- the page's side
    def _servidor(self) -> int:
        yo = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _mio(self, que: str) -> bool:  # only our page knows the token: no other page or program gets in
                if self.path == f"/{yo.token}/{que}" and (self.headers.get("Host") or "").startswith("127.0.0.1:"):
                    return True
                self.send_error(404)
                return False

            def do_POST(self):
                if not self._mio("ev"):
                    return
                try:
                    yo._llega(json.loads(self.rfile.read(min(200_000, int(self.headers.get("Content-Length") or 0)))))
                except (ValueError, TypeError):
                    pass
                self.send_response(204)
                self.end_headers()

            def do_GET(self):
                if self.path.endswith("/audio"):
                    if not self._mio("audio"):
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    with yo.lock:
                        yo.canal += 1
                        mio = yo.canal
                    try:
                        while yo.vivo and mio == yo.canal:
                            try:
                                k, v = yo.sale.get(timeout=5)
                            except queue.Empty:
                                self.wfile.write(b": aqui\n\n")
                            else:
                                self.wfile.write(f"event: {k}\ndata: {json.dumps(v)}\n\n".encode())
                            self.wfile.flush()
                    except OSError:
                        pass
                    return
                if self._mio("pagina"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(PAGINA.replace("__T__", yo.token).encode())

        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        s.daemon_threads = True
        threading.Thread(target=s.serve_forever, daemon=True).start()
        return s.server_port

    def _cuida(self) -> None:
        """Starts the browser and starts it again if it dies, each time a little later."""
        puerto = self._servidor()
        perfil = self._perfil()
        espera = 2.0
        while self.vivo:
            self._huerfanos(perfil)
            t0 = time.monotonic()
            try:
                self.proc = self._lanza(
                    [self.exe, "--headless=new", f"--user-data-dir={perfil}", "--no-first-run", "--no-default-browser-check", "--password-store=basic",
                     "--use-mock-keychain", "--autoplay-policy=no-user-gesture-required", "--mute-audio", "--disable-extensions", "--disable-sync",
                     "--disable-component-update", "--disable-default-apps", "--disable-gpu", "--disable-breakpad", "--window-size=200,100",
                     "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--js-flags=--max-old-space-size=64",
                     "--disable-features=OptimizationHints,OptimizationGuideModelDownloading,MediaRouter,Translate",
                     f"http://127.0.0.1:{puerto}/{self.token}/pagina"])
            except OSError as exc:
                self.log(f"dictado: no arranca ({exc})")
                return
            while self.vivo and self.proc.poll() is None:
                time.sleep(0.25)
                if not self.listo and time.monotonic() - t0 > ARRANQUE_S:
                    self.log("dictado: el navegador no contestó al arrancar")
                    self.proc.terminate()
                    break
            self.listo = False
            if not self.vivo:
                return
            espera = 2.0 if time.monotonic() - t0 > 120 else min(300.0, espera * 2)
            self.log(f"dictado: el navegador se cerró; vuelvo en {espera:.0f} s")
            time.sleep(espera)

    def _lanza(self, argv: list[str]) -> subprocess.Popen:
        """The browser, dying with this process however it ends: on Linux by the parent-death signal, on Windows inside a
        kill-on-close job (the job's handle is ours alone: when the ear ends, the system closes it and the browser goes)."""
        quieto = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name != "nt":
            return subprocess.Popen(argv, preexec_fn=_muere_conmigo, **quieto)
        import proc_win
        if self.job is not None:
            self.job.terminate(1)
            self.job.close()
        self.job = proc_win.Job(kill_on_close=True, below_normal=False)
        return proc_win.spawn(argv, self.job, background=False, **quieto)

    def _perfil(self) -> str:
        """The browser's folder, ours alone: two ears at once (one closing, one starting) would take it from each other."""
        try:
            import rutas
            base = str(rutas.cache("dictado"))
        except Exception:  # noqa: BLE001
            base = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "aura", "dictado")
        for n in ("", "-2", "-3", "-4"):
            os.makedirs(base + n, mode=0o700, exist_ok=True)
            self.llave = open(base + n + ".lock", "w")  # freed by the system when this process ends, however it ends
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self.llave.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.llave, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return base + n
            except OSError:
                self.llave.close()
        return base

    @staticmethod
    def _huerfanos(perfil: str) -> None:
        """One left from a worker that was killed would keep the profile taken: it is ours, by its folder."""
        try:
            for p in filter(str.isdigit, os.listdir("/proc")):
                try:
                    with open(f"/proc/{p}/cmdline", "rb") as fh:
                        cmd = fh.read().split(b"\0")
                    if f"--user-data-dir={perfil}".encode() in cmd and not any(c.startswith(b"--type=") for c in cmd):
                        os.kill(int(p), signal.SIGKILL)
                        time.sleep(0.2)
                except (OSError, ProcessLookupError):
                    continue
        except OSError:  # no /proc: another system
            pass

    def _llega(self, m: dict) -> None:
        if m.get("listo"):
            self.listo, self.fallos = True, 0
            self.log("dictado: listo")
            return
        uid = m.get("u")
        with self.lock:
            t = self.turnos.get(uid)
            if t is not None and int(m.get("n") or 0) < t["n"]:
                return  # two posts that crossed
            if t is not None:
                t["n"] = int(m.get("n") or 0)
                if "f" in m or "i" in m:
                    t["texto"] = " ".join(f"{m.get('f') or ''} {m.get('i') or ''}".split())
        if m.get("mal"):
            self._mal(str(m["mal"]))
        if t is None:
            return
        if m.get("fin") or m.get("mal"):
            t["fin"].listo.set()
        elif "f" in m:
            self.on_text(uid, t["texto"])

    def _mal(self, why: str) -> None:
        self.fallos += 1
        self.caido_hasta = time.monotonic() + min(600, CAIDA_S * self.fallos)
        self.log(f"dictado: {why}; sigo con mi oído de siempre")

    # ---- the ear's side
    def empieza(self, uid: int) -> None:
        with self.lock:
            for k in [k for k in self.turnos if k < uid - 6]:
                self.turnos.pop(k)
            self.turnos[uid] = {"texto": "", "fin": _Texto(self, uid), "n": 0, "desde": time.monotonic(), "dado": 0.0, "lote": [], "calla": 0}
        self.sale.put(("empieza", {"u": uid, "l": self.langs}))

    def oye(self, uid: int, pcm: bytes, voz: bool = True) -> None:
        """A piece of his voice. When it goes late (what he had said before it started), silences are skipped."""
        t = self.turnos.get(uid)
        if t is None:
            return
        t["calla"] = 0 if voz else t["calla"] + 1
        if t["calla"] > 3 and t["dado"] - (time.monotonic() - t["desde"]) > ATRASO_S:
            return
        t["lote"].append(pcm)
        if len(t["lote"]) >= LOTE or len(pcm) > 4096:
            self._suelta(uid, t)

    def _suelta(self, uid: int, t: dict) -> None:
        b, t["lote"] = b"".join(t["lote"]), []
        if b:
            t["dado"] += len(b) / 2 / RATE
            self.sale.put(("pcm", {"u": uid, "b": base64.b64encode(b).decode()}))

    def texto(self, uid: int) -> str:
        t = self.turnos.get(uid)
        return t["texto"] if t else ""

    def fin(self, uid: int) -> _Texto:
        t = self.turnos.get(uid)
        if t is None:
            f = _Texto(self, uid)
            f.listo.set()
            return f
        self._suelta(uid, t)
        t["fin"].t0 = time.monotonic()
        self.sale.put(("fin", {"u": uid}))
        return t["fin"]

    def tira(self, uid: int) -> None:
        """It was not for her: nothing more of it is sent."""
        with self.lock:
            t = self.turnos.pop(uid, None)
        if t is not None:
            t["fin"].listo.set()
            self.sale.put(("tira", {"u": uid}))


def _muere_conmigo() -> None:
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except (OSError, AttributeError):
        pass


if __name__ == "__main__":  # dictado.py file.wav…: what it writes, live, and when
    import wave
    lang = os.environ.get("IDIOMA", "es")
    t0 = time.monotonic()
    visto: dict = {}

    def ve(uid, txt):
        visto.setdefault(uid, time.monotonic())
        if os.environ.get("VER"):
            print(f"  {time.monotonic() - t0:6.2f} {txt}", flush=True)
    d = Dictado(idiomas(lang), ve, lambda m: print(m, flush=True))
    if not d.arranca():
        sys.exit("no hay Chrome")
    while not d.ok and time.monotonic() - t0 < 40:
        time.sleep(0.05)
    print(f"listo en {time.monotonic() - t0:.1f} s", flush=True)
    for uid, f in enumerate(sys.argv[1:], 1):
        w = wave.open(f)
        pcm = w.readframes(w.getnframes()) + b"\0" * RATE  # and the half second of silence that closes a turn
        a = time.monotonic()
        d.empieza(uid)
        for k in range(0, len(pcm), 1024):
            d.oye(uid, pcm[k:k + 1024], k < len(pcm) - RATE)
            time.sleep(max(0, a + (k / 2 + 512) / RATE - time.monotonic()))
        z = time.monotonic()
        txt = d.fin(uid).wait(1.5)
        print(f"{os.path.basename(f)} {len(pcm) / 32000:.1f} s · primera palabra {visto.get(uid, a) - a:.1f} s · final +{time.monotonic() - z:.2f} s · {txt}", flush=True)
    d.cierra()
