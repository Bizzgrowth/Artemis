"""Aura's tools for terminal agents (Claude Code, Codex, Gemini CLI, Aider) and for herself:
read her own logs and code, send a fix or an improvement to Claude Code, restart.

Registered into desktop.TOOLS (see the end of desktop.py).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import rutas  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONF = rutas.CONFIG
TASKS_LOG = CONF / "tasks.log"
GUI_LOG = CONF / "gui.log"
MEJORAS = CONF / "mejoras"
REQUISITOS = HERE / "REQUISITOS.md"

# How each terminal agent is started. The user's own way for Claude Code: full permissions.
# Overridable in ui.json → "agent_cmds".
AGENTS = {
    "claude": {"nueva": "claude --dangerously-skip-permissions",
               "continuar": "claude --dangerously-skip-permissions -c",
               "elegir": "claude --dangerously-skip-permissions --resume"},
    "codex": {"nueva": "codex", "continuar": "codex resume --last", "elegir": "codex resume"},
    "gemini": {"nueva": "gemini", "continuar": "gemini --resume latest", "elegir": "gemini --resume"},
    "aider": {"nueva": "aider", "continuar": "aider --restore-chat-history", "elegir": "aider --restore-chat-history"},
}
SETTINGS: dict = {}  # the app's settings (set by the GUI)
HOOKS: dict = {}  # "restart": callable (set by the GUI)


def R(text: str, ok: bool = True, **kw) -> dict:
    return {"text": text, "ok": ok, **kw}


def _terminal_cmd(cwd: str, shell_cmd: str, tab: bool) -> list[str]:
    """A terminal running shell_cmd in cwd, left open afterwards."""
    if sys.platform == "win32":  # Windows Terminal when installed (a tab or a window), else a PowerShell window
        ps = ["powershell.exe", "-NoExit", "-NoProfile", "-Command", shell_cmd]
        if shutil.which("wt.exe"):
            return ["wt.exe", *(["-w", "0", "new-tab"] if tab else []), "-d", cwd, *ps]
        return ["cmd.exe", "/c", "start", "", "/D", cwd, *ps]
    inner = f"{shell_cmd}; exec bash"
    if shutil.which("gnome-terminal"):
        return ["gnome-terminal", "--tab" if tab else "--window", f"--working-directory={cwd}", "--",
                "bash", "-lc", inner]
    for term in ("x-terminal-emulator", "konsole", "xfce4-terminal", "mate-terminal", "tilix", "kitty",
                 "alacritty", "xterm"):
        if shutil.which(term):
            return [term, "-e", "bash", "-lc", f"cd {shlex.quote(cwd)} && {inner}"]
    raise RuntimeError("no encontré ninguna terminal instalada")


def _folder(path: str) -> str:
    p = os.path.expanduser((path or "").strip() or "~")
    if not os.path.isabs(p):
        p = os.path.join(os.path.expanduser("~"), p)
    return p


def agente_terminal(a: dict) -> dict:
    agent = (a.get("agente") or "claude").lower().strip()
    agent = {"claude code": "claude", "claude-code": "claude", "gemini cli": "gemini"}.get(agent, agent)
    cmds = {**AGENTS, **(SETTINGS.get("agent_cmds") or {})}
    if agent not in cmds:
        return R(f"No conozco el agente {agent}. Conozco: {', '.join(cmds)}.", False)
    mode = (a.get("modo") or "nueva").lower()
    mode = {"nuevo": "nueva", "seguir": "continuar", "ultima": "continuar", "última": "continuar",
            "resume": "elegir", "reanudar": "elegir"}.get(mode, mode)
    base = cmds[agent].get(mode) or cmds[agent]["nueva"]
    exe = base.split()[0]
    if not shutil.which(exe):
        return R(f"{exe} no está instalado (no está en el PATH).", False)
    cwd = _folder(a.get("carpeta", ""))
    if not os.path.isdir(cwd):
        return R(f"No existe la carpeta {cwd}. Búscala con buscar_archivos.", False)
    cmd = base
    if a.get("mensaje") and mode != "elegir":
        cmd += " " + shlex.quote(a["mensaje"])
    tab = str(a.get("donde", "")).lower().startswith("pesta")
    subprocess.Popen(_terminal_cmd(cwd, cmd, tab), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    return R(f"Abrí {'una pestaña' if tab else 'una terminal nueva'} en {cwd} con: {cmd}. Usa leer una vez para ver "
             "qué responde. Para pedirle una capacidad usa canal, no terminal_escribir; terminal_escribir solo "
             "para una orden (/resume, /clear, /compact, /model, /cost).", settle=True)


# ------------------------------------------------------------------ herself

def _tail(path: Path, n: int) -> list[str]:
    try:
        return path.read_text(errors="ignore").splitlines()[-n:]
    except OSError:
        return []


def recent_failures(limit: int = 12) -> str:
    """Requests whose steps failed, newest last: from the event store (mejoras.failures_text); the old
    tasks.log scan only if the store cannot be read."""
    try:
        import mejoras

        return mejoras.failures_text(limit)
    except Exception:  # noqa: BLE001
        pass
    blocks, cur = [], []
    for line in _tail(TASKS_LOG, 1500):
        if line.startswith("=== "):
            if cur:
                blocks.append(cur)
            cur = [line]
        elif cur:
            cur.append(line)
    if cur:
        blocks.append(cur)
    bad = []
    for b in blocks:
        head = b[0]
        failed = [ln for ln in b[1:] if "[FALLO]" in ln]
        if failed or re.search(r"error\]|sin pasos|No pude|no pude|bucle", head):
            bad.append("\n".join([head[:300], *[f[:300] for f in failed[:4]]]))
    return "\n\n".join(bad[-limit:]) or "Sin fallos registrados."


# Live status the GUI keeps up to date (MOTOR fills it; read by aura_diagnostico que=voz|oido).
STATUS: dict = {
    "voz_error": "",      # the speaker's last error (str) and when, e.g. "01:09:12 gemini 429 ..."
    "oido_error": [],     # the ear's last errors (list of str, newest last)
    "cloud_stats": {},    # the ear's cloud STT counters (dict)
}
UI_JSON = CONF / "ui.json"
MAX_OUT = 1500
SECRET_KEY = re.compile(r"key|token|secret|passw|auth|cookie|credential", re.I)


def _cap(text: str, limit: int = MAX_OUT) -> str:
    return text if len(text) <= limit else text[:limit - 40].rstrip() + f"\n… (recortado, {len(text)} caracteres)"


def _redact(x, k: str = ""):
    """Settings with secret-looking values hidden (counters such as gemini_tokens.in stay)."""
    if isinstance(x, dict):
        return {kk: _redact(v, kk) for kk, v in x.items()}
    if isinstance(x, list):
        return [_redact(v, k) for v in x]
    if isinstance(x, str) and (SECRET_KEY.search(k) or re.search(r"(sk-|AIza|ghp_|xox)[\w-]{8,}", x)):
        return "***"
    return x


def _own_file(name: str):
    """A file of mine: basename or path inside aura (no escaping it), or the settings (ui.json)."""
    name = (name or "").strip().strip("'\"")
    if not name:
        return None
    if os.path.basename(name).lower() in ("ui.json", "config", "configuracion", "configuración", "ajustes",
                                          "settings"):
        return UI_JSON
    p = Path(os.path.expanduser(name))
    p = (p if p.is_absolute() else HERE / p).resolve()
    if HERE not in (p, *p.parents) or ".env" in p.name or not p.is_file():
        cands = [f for f in HERE.rglob("*") if f.is_file() and ".env" not in f.name and "__pycache__" not in f.parts
                 and f.name.lower() in (os.path.basename(name).lower(), os.path.basename(name).lower() + ".py")]
        return cands[0] if cands else None
    return p


def _file_text(f: Path) -> str:
    if f == UI_JSON:
        try:
            return json.dumps(_redact(json.loads(f.read_text())), ensure_ascii=False, indent=1)
        except (OSError, ValueError):
            return ""
    return f.read_text(errors="ignore")


def _show_file(a: dict) -> dict:
    f = _own_file(a.get("archivo", ""))
    if f is None:
        mine = ", ".join(sorted(x.name for x in HERE.glob("*.py")))
        return R(f"No tengo el archivo «{a.get('archivo', '')}». Tengo: {mine}, y config (ui.json).", False)
    lines = _file_text(f).splitlines()
    name = "ui.json (ajustes, secretos ocultos)" if f == UI_JSON else str(f.relative_to(HERE))
    q = str(a.get("buscar") or "").strip()
    if q:
        hits = [f"{i}: {ln.strip()[:110]}" for i, ln in enumerate(lines, 1) if q.lower() in ln.lower()]
        if not hits:
            return R(f"«{q}» no aparece en {name} ({len(lines)} líneas).")
        head, shown, used = f"{name}: «{q}» en {len(hits)} líneas:", [], 0
        for h in hits[:40]:  # whole lines only, within the size limit
            if used + len(h) > MAX_OUT - len(head) - 80:
                break
            shown.append(h)
            used += len(h) + 1
        more = (f"\n(+{len(hits) - len(shown)} coincidencias más; afina buscar o usa desde)"
                if len(hits) > len(shown) else "")
        return R(head + "\n" + "\n".join(shown) + more)
    try:
        start = max(1, int(a.get("desde") or 1))
        n = max(1, min(int(a.get("lineas") or 40), 200))
    except ValueError:
        return R("desde y lineas deben ser números.", False)
    chunk = [f"{i}\t{ln[:160]}" for i, ln in enumerate(lines[start - 1:start - 1 + n], start)]
    if not chunk:
        return R(f"{name} tiene {len(lines)} líneas; no hay nada desde la {start}.", False)
    out, used = [], 0
    for ln in chunk:  # stop at the size limit on a whole line, and say where to continue
        if used + len(ln) > MAX_OUT - 120:
            break
        out.append(ln)
        used += len(ln) + 1
    end = start + len(out) - 1
    tail = f"\n({name}: líneas {start}-{end} de {len(lines)}" + (f"; sigue con desde={end + 1})" if end < len(lines)
                                                                    else ")")
    return R("\n".join(out) + tail)


def _voice_status() -> str:
    v = SETTINGS.get("voice") or {}
    if not v:
        try:
            v = json.loads(UI_JSON.read_text()).get("voice") or {}
        except (OSError, ValueError):
            v = {}
    v = _redact(v)
    conf = ", ".join(f"{k}={v[k]}" for k in ("provider", "voice", "model", "enabled") if k in v) or "sin datos"
    err = STATUS.get("voz_error") or "ninguno registrado"
    extra = f"; habla={'sí' if SETTINGS.get('speak', True) else 'no'}" if SETTINGS else ""
    return _cap(f"Voz: {conf}{extra}.\nÚltimo error de la voz: {err}")


def _ear_status() -> str:
    errs = STATUS.get("oido_error") or []
    errs = [errs] if isinstance(errs, str) else list(errs)
    stats = STATUS.get("cloud_stats") or SETTINGS.get("stt_cloud") or {}
    st = ", ".join(f"{k}={round(v, 1) if isinstance(v, float) else v}" for k, v in stats.items()) or "sin datos"
    lines = [f"Oído (transcripción en la nube): {st}."]
    lines.append("Últimos errores del oído:\n" + "\n".join(f"- {str(e)[:200]}" for e in errs[-5:]) if errs else
                 "Últimos errores del oído: ninguno registrado.")
    return _cap("\n".join(lines))


def _int(v, default: int, top: int) -> int:
    try:
        return max(1, min(int(v), top))
    except (TypeError, ValueError):
        return default


def _fit_tail(text: str) -> str:
    """The newest part of a newest-last text, within MAX_OUT, cut at a line."""
    if len(text) <= MAX_OUT:
        return text
    cut = text[-(MAX_OUT - 30):]
    return "(…más antiguos omitidos)\n" + cut[cut.find("\n") + 1:]


def _ev_line(e: dict) -> str:
    when = time.strftime("%m-%d %H:%M:%S", time.localtime(e.get("ts") or 0))
    text = " ".join(str(e.get("text") or "").split())
    if not text and e.get("data"):
        text = " ".join(str(e["data"]).split())
    task = f" [{e['task']}]" if e.get("task") else ""
    return f"{when} {e.get('kind', '')}{task}: {text[:150]}"


def _store_recent(n: int) -> str:
    try:
        import store

        rows = store.recent(limit=n)
    except Exception as exc:  # noqa: BLE001
        lines = [ln[:200] for ln in _tail(TASKS_LOG, n)]  # the store is down: the old text log
        return _fit_tail("\n".join(lines))[:MAX_OUT - 90] + f"\n(base de datos no disponible: {str(exc)[:40]}; uso tasks.log)"
    return _fit_tail("\n".join(_ev_line(e) for e in reversed(rows)) or "El registro está vacío.")


def _store_search(q: str, n: int) -> str:
    try:
        import store

        rows = store.search(q, limit=n)
    except Exception as exc:  # noqa: BLE001
        return f"No pude buscar en la base de datos: {exc}"
    if not rows:
        return f"Nada en el registro coincide con «{q}»."
    rows.sort(key=lambda e: e.get("ts") or 0)
    return _fit_tail(f"«{q}» en el registro ({len(rows)} eventos, los más relevantes, por hora):\n"
                     + "\n".join(_ev_line(e) for e in rows))


# ------------------------------------------------------------------ crashes and errors (store first, logs second)

LOG_NOISE = re.compile(r"Wnck-WARNING|dbind-WARNING|g_hash|Warning: g_source_unref|^\s+return _Gtk_main|"
                       r"Gtk-WARNING .*(?:theme|icon)|^\s*$")
RX_FATAL = re.compile(r"^Fatal Python error: (.+)$")
RX_TB = re.compile(r"^Traceback \(most recent call last\):")
RX_FRAME = re.compile(r'^\s+File "([^"]+)", line (\d+)(?:,? in (\S+))?')  # Python ", in f" / faulthandler " in f"


def _where(trace: str) -> str:
    """The module of Aura closest to where it broke (last frame in aura), else the last frame's file."""
    frames = []
    for ln in trace.splitlines():
        m = RX_FRAME.match(ln)
        if m:
            f = m.group(1)
            frames.append((os.path.basename(f), m.group(2), m.group(3) or "",
                           str(HERE) in f or "/aura/" in f))
    if not frames:
        return "?"
    mine = [f for f in frames if f[3]]
    # faulthandler prints the most recent call FIRST; a Python traceback prints it LAST
    fr = (mine[0] if "most recent call first" in trace else mine[-1]) if mine else frames[0]
    return f"{fr[0]}:{fr[1]} {fr[2]}".strip()


def _blocks(lines: list[str]) -> list[dict]:
    """Fatal errors (faulthandler) and Python tracebacks found in a log, oldest first."""
    out, i = [], 0
    while i < len(lines):
        ln = lines[i]
        m = RX_FATAL.match(ln)
        if m:
            j = i + 1
            while j < len(lines) and j - i < 60 and not lines[j].startswith("Extension modules"):
                j += 1
            trace = "\n".join(lines[i:j])
            out.append({"what": "crash", "fatal": True, "cause": m.group(1).strip(), "trace": trace})
            i = j
            continue
        if RX_TB.match(ln):
            j = i + 1
            while j < len(lines) and j - i < 80 and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
                j += 1
            last = lines[j] if j < len(lines) else ""
            trace = "\n".join(lines[i:j + 1])
            out.append({"what": "traceback", "fatal": False, "cause": last.strip()[:300], "trace": trace})
            i = j + 1
            continue
        i += 1
    return out


def crash_scan(paths: list[Path] | None = None) -> list[str]:
    """At startup (mejoras.recover calls it): crashes and tracebacks of the previous runs, from the rotated
    gui.log.1..3 (restart_aura.sh keeps them), into the store as `error` events (where = crash | traceback, secrets
    redacted). Each log is read once (its signature is remembered). Returns one Spanish line per new finding."""
    try:
        import store
    except Exception:  # noqa: BLE001
        return []
    paths = paths if paths is not None else [GUI_LOG.with_name(f"gui.log.{i}") for i in (3, 2, 1)]
    seen = store.kv_get("crash_scan_seen") or {}
    out = []
    for p in paths:
        try:
            st = p.stat()
        except OSError:
            continue
        sig = f"{st.st_ino}:{st.st_size}:{int(st.st_mtime)}"
        if seen.get(sig):
            continue
        seen[sig] = time.time()
        try:
            with open(p, "rb") as fh:
                fh.seek(max(0, st.st_size - 400_000))
                lines = fh.read().decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        found, keys = [], set()
        for b in _blocks(lines):
            key = (b["what"], b["cause"][:120], _where(b["trace"]))
            if key in keys:
                continue
            keys.add(key)
            found.append(b)
        for b in found[-10:]:
            where = _where(b["trace"])
            b["cause"] = store.redact(b["cause"])
            trace = store.redact(b["trace"])[-3500:]
            store.event("error", {"where": b["what"], "fatal": b["fatal"], "module": where, "cause": b["cause"],
                                  "log": p.name, "log_time": st.st_mtime, "trace": trace},
                        f"{'CRASH' if b['fatal'] else 'traceback'} ({p.name}, "
                        f"{time.strftime('%d/%m %H:%M', time.localtime(st.st_mtime))}): {b['cause']} en {where}")
            out.append(f"{'Se cerró de golpe' if b['fatal'] else 'Excepción'}: {b['cause'][:120]} en {where} "
                       f"({p.name})")
    store.kv_set("crash_scan_seen", dict(sorted(seen.items(), key=lambda kv: kv[1])[-30:]))
    return out


def _store_errors(hours: float = 48, limit: int = 40) -> list[dict]:
    try:
        import store

        # error events (engine, voz, oído, crash, traceback...) + the GUI's log lines about the voice / the ear
        rows = store.query("SELECT id, ts, kind, task, text, data FROM events WHERE ts >= ? AND (kind = 'error' OR "
                           "(kind = 'log' AND text NOT LIKE '%aura_diagnostico%' AND (text LIKE '%voz:%' OR "
                           "text LIKE '%ear:%' OR ((text LIKE '%oído%' OR text LIKE '%oido%') AND (text LIKE '%error%' "
                           "OR text LIKE '%falló%' OR text LIKE '%no arranc%'))))) ORDER BY id DESC LIMIT ?",
                           (time.time() - hours * 3600, limit))
    except Exception:  # noqa: BLE001
        return []
    for r in rows:
        if isinstance(r.get("data"), str):
            try:
                r["data"] = json.loads(r["data"])
            except ValueError:
                r["data"] = {}
        r["data"] = r.get("data") if isinstance(r.get("data"), dict) else {}
        r["module"] = _module_of(r)
    return rows[::-1]


def _module_of(r: dict) -> str:
    d, t = r.get("data") or {}, str(r.get("text") or "").lower()
    w = str(d.get("where") or "")
    if w:
        return {"oido_error": "oído", "oido": "oído", "ear": "oído", "voz_error": "voz"}.get(w, w)
    if "voz:" in t or "tts" in t:
        return "voz"
    if "oído" in t or "oido" in t or "ear:" in t:
        return "oído"
    if r.get("kind") == "log":
        return "registro"
    return "otro"


def _err_line(r: dict) -> str:
    when = time.strftime("%d/%m %H:%M", time.localtime(r.get("ts") or 0))
    text = " ".join(str(r.get("text") or "").split())
    return f"{when} [{r['module']}] {text[:170]}"


def _log_errors(n: int = 15) -> list[str]:
    """The current gui.log minus known GTK/AT-SPI noise (and the source line Python prints under a warning)."""
    lines, out, skip_next = _tail(GUI_LOG, 600), [], False
    for ln in lines:
        if skip_next and ln.startswith("  "):
            skip_next = False
            continue
        skip_next = bool(re.search(r"Warning: ", ln))
        if not LOG_NOISE.search(ln) and not skip_next:
            out.append(ln[:200])
    return out[-n:]


def _errors_text(buscar: str = "") -> str:
    rows = _store_errors()
    rows = [r for r in rows if not (r["module"] == "registro" and re.search(r"sin errores|0 errores", str(r["text"])))]
    if buscar:
        rows = [r for r in rows if buscar.lower() in (str(r.get("text")) + json.dumps(r.get("data"))).lower()]
    parts = []
    crash = next((r for r in reversed(rows) if (r["data"] or {}).get("where") == "crash"), None)
    if crash:
        parts.append(f"Último cierre de golpe: {_err_line(crash)}\n{str(crash['data'].get('trace') or '')[:500]}")
    parts.append("Errores (base de datos, 48 h):\n" + ("\n".join(_err_line(r) for r in rows[-20:]) or "ninguno"))
    for key, label in (("voz_error", "voz"), ("oido_error", "oído")):
        v = STATUS.get(key)
        v = v[-3:] if isinstance(v, list) else ([v] if v else [])
        if v:
            parts.append(f"Ahora mismo ({label}): " + " | ".join(str(x)[:160] for x in v))
    log = [ln for ln in _log_errors() if not buscar or buscar.lower() in ln.lower()]
    if log:
        parts.append("gui.log (sin avisos de GTK):\n" + "\n".join(log[-8:]))
    return _fit_tail("\n\n".join(parts))


def _resumen() -> str:
    """One call that answers "what is wrong with you": last crash, errors per module, failed tasks, voice and ear,
    jobs running. Compact (≤ MAX_OUT) so the model does not need four calls."""
    rows = _store_errors(hours=72, limit=200)
    lines = []
    crash = next((r for r in reversed(rows) if (r["data"] or {}).get("where") == "crash"), None)
    lines.append("Último cierre de golpe: " + (f"{_err_line(crash)}" if crash else "ninguno en 72 h") + ".")
    by: dict[str, list] = {}
    for r in rows:
        if r["module"] != "registro":
            by.setdefault(r["module"], []).append(r)
    if by:
        lines.append("Errores por parte (72 h): " + "; ".join(f"{m} {len(v)}" for m, v in
                                                              sorted(by.items(), key=lambda kv: -len(kv[1]))) + ".")
        for m, v in sorted(by.items(), key=lambda kv: -kv[1][-1]["ts"])[:5]:
            lines.append(f"- {_err_line(v[-1])}")
    else:
        lines.append("Errores registrados (72 h): ninguno.")
    try:
        import mejoras

        fails = mejoras.failures_text(limit=4, hours=24)
    except Exception:  # noqa: BLE001
        fails = ""
    if fails and not fails.startswith("Sin fallos"):
        heads = [b.splitlines()[0][:170] for b in fails.split("\n\n") if b.strip()]
        lines.append(f"Tareas fallidas (24 h): {len(heads)}\n" + "\n".join(f"- {h}" for h in heads[-3:]))
    else:
        lines.append("Tareas fallidas (24 h): ninguna.")
    v = STATUS.get("voz_error") or "sin errores"
    lines.append(f"Voz ahora: {str(v)[:140]}.")
    oe = STATUS.get("oido_error") or []
    oe = oe if isinstance(oe, list) else [oe]
    stats = STATUS.get("cloud_stats") or SETTINGS.get("stt_cloud") or {}
    st = ", ".join(f"{k}={round(x, 1) if isinstance(x, float) else x}" for k, x in stats.items())
    lines.append(f"Oído ahora: {str(oe[-1])[:120] if oe else 'sin errores'}" + (f"; nube: {st}" if st else "") + ".")
    noise = _log_errors(5)
    if noise:
        lines.append("gui.log (lo último que no es ruido de GTK): " + " | ".join(x[:120] for x in noise[-3:]))
    try:
        import mejoras

        fondo = mejoras.fondo_text()  # running / applied / waiting to apply / failed with the reason (the store)
        if fondo:
            lines.append(f"Mejoras y encargos: {fondo} (detalle: mejora accion=estado id=mN).")
    except Exception:  # noqa: BLE001
        pass
    lines.append("Más detalle: que=errores (con trazas), fallos, registro, voz, oido.")
    return _cap("\n".join(lines))


def aura_diagnostico(a: dict) -> dict:
    what = str(a.get("que") or "").lower().strip()
    if a.get("archivo") and not what.startswith(("fallo", "regis", "error", "requi", "voz", "oido", "oído",
                                                  "resum")):
        what = "archivo"  # an archivo always means "show me that file", whatever que says
    what = what or "resumen"
    if what.startswith(("orig", "creador", "quien")):
        import perfil
        return R(perfil.origen())
    if what.startswith(("resum", "todo", "estado", "general")):
        return R(_resumen())
    if a.get("buscar") and what != "archivo" and not what.startswith(("error", "requi", "archi")):
        return R(_store_search(str(a["buscar"]), _int(a.get("lineas"), 15, 40)))
    if what.startswith("fallo"):
        errs = [r for r in _store_errors(hours=24) if r["module"] in ("crash", "traceback", "voz", "oído")]
        extra = ("\n\nErrores de voz/oído y cierres (24 h):\n" + "\n".join(_err_line(r) for r in errs[-8:])) if errs else ""
        return R(_fit_tail(recent_failures() + extra))
    if what.startswith("regis"):
        return R(_store_recent(_int(a.get("lineas"), 20, 60)))
    if what.startswith("error"):
        return R(_errors_text(str(a.get("buscar") or "")))
    if what.startswith("requi"):
        if a.get("buscar") or a.get("desde"):
            return _show_file({**a, "archivo": "REQUISITOS.md"})
        return R(_cap(REQUISITOS.read_text()) if REQUISITOS.exists() else "No hay lista de requisitos.")
    if what.startswith("voz"):
        return R(_voice_status())
    if what.startswith(("oido", "oído")):
        return R(_ear_status())
    if what.startswith(("codi", "códi")):
        out = [f"{f.name} {f.read_text(errors='ignore').count(chr(10))}" for f in sorted(HERE.glob("*.py"))]
        return R(_cap(f"Mi código ({HERE}), archivo y líneas: " + ", ".join(out)
                      + ". Para leer uno: archivo=nombre (+ buscar, desde, lineas)."))
    if what.startswith("archi"):
        return _show_file(a)
    return R("Usa que = resumen, fallos, registro, errores, requisitos, codigo, archivo, voz u oido.", False)


def aura_mejorar(a: dict) -> dict:
    """Old name, kept as an alias: starts a background improvement with mejoras (Claude Code on the
    membership, no terminal; reverted on its own if it breaks something)."""
    ask = (a.get("pedido") or "").strip()
    if not ask:
        return R("Falta el pedido.", False)
    if a.get("palabras"):
        ask += f"\n\nLo que dijo el usuario, con sus palabras: {a['palabras']}"
    try:
        import mejoras
    except Exception as exc:  # noqa: BLE001
        return R(f"No pude cargar el sistema de mejoras: {exc}", False)
    return mejoras.mejora_tool({"accion": "iniciar", "pedido": ask})


def aura_reiniciar(_a: dict) -> dict:
    import sistema
    if not sistema.reiniciar():
        return R("No pude reiniciarme.", False)
    return R("Me reinicio en un segundo.")


def P(**props):
    """Parameters: every value is a short description; "?" first = optional; "" = no description."""
    req = [k for k, v in props.items() if not v.startswith("?")]
    out = {k: ({"type": "string", "description": v.lstrip("?")} if v.lstrip("?") else {"type": "string"})
           for k, v in props.items()}
    sch = {"type": "object", "properties": out}
    if req:
        sch["required"] = req
    return sch


# Kept short: these specs are sent (and paid) on every model call.
TOOLS = {
    "agente_terminal": (agente_terminal, "Agente de IA en terminal nueva: claude (con "
                                         "--dangerously-skip-permissions), codex, gemini, aider.",
                        P(agente="?", modo="?nueva|continuar|elegir", carpeta="?", mensaje="?",
                          donde="?ventana|pestana")),
    "aura_diagnostico": (aura_diagnostico, "Mírate por dentro (resumen basta casi siempre).",
                         P(que="resumen|fallos|registro|errores|requisitos|codigo|archivo|voz|oido|origen", archivo="?",
                           buscar="?", desde="?", lineas="?")),
    "aura_reiniciar": (aura_reiniciar, "Te reinicias.", P()),
}

# Old names still callable through desktop.run, but not shown to the model (mejoras.TOOLS has "mejora").
EXTRA = {"aura_mejorar": aura_mejorar}
