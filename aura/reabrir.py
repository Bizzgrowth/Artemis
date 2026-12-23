"""What was closed (a tab, a window, an app with its document), by her or by him, and how to get it back.

- vigilar(): Wnck tells of every window that closes; what it was (program, folder, document) is noted while it is alive.
  Windows: reabrir_windows.py does it (a light look at the windows every second) with the same notes.
- Tabs: the extension keeps the last ones closed by anybody (command «closed»); the windows it does not reach are noted by
  aura_browser / browser_map just before she closes one of their tabs.
- reabrir(que): the last thing closed, or the one he names. It says what came back and what else was closed before it.
Kept in rutas.DATA/cerrados.json (~/.local/share/aura; owner only), so a restart of Artemis does not lose it. What was open in a private
window stays in memory only and is forgotten after a quarter of an hour."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

import prioridad
import rutas
import system_tools as st

WINDOWS = sys.platform == "win32"
if WINDOWS:
    _ERRORES: tuple = (OSError, TimeoutError)
else:
    from gi.repository import Gio, GLib, Gtk, Wnck
    _ERRORES = (GLib.Error, OSError, TimeoutError)

MAX, PRIV_S = 60, 900
CHROMIUM = {"brave", "chrome", "chromium", "edge", "vivaldi", "opera"}
SECRETO = re.compile(r"(?i)(pass(word|wd)?|token|secret|api.?key|clave)\b")
_vivas: dict[int, dict] = {}  # xid -> what it is, noted while it is open
_cerradas: list[dict] = []  # oldest first: {id, k: pestana|ventana|app, t, ...}
_lock = threading.RLock()
_n = [0]
_mia: dict[int, float] = {}  # xid -> when she asked to close it
_ident: list = [0.0, []]  # (.desktop id, what identifies its windows) of the installed apps
_buscando = threading.Event()


def _ruta() -> Path:
    return rutas.DATA / "cerrados.json"


def _guardar() -> None:
    with _disco:
        _escribir()


_disco = threading.Lock()


def _escribir() -> None:
    with _lock:
        rows = [{**e, "argv": None} if SECRETO.search(" ".join(e.get("argv") or [])) else e
                for e in _cerradas if not e.get("priv")]
    p = _ruta()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        os.replace(tmp, p)
        if WINDOWS:
            import proc_win
            proc_win.protect(p)  # the chmod 600 of Windows: an owner-only DACL
    except OSError as exc:
        print(f"reabrir: {exc}", flush=True)


def _cargar() -> None:
    try:
        rows = json.loads(_ruta().read_text(encoding="utf-8"))
        with _lock:
            _cerradas[:] = [e for e in rows if isinstance(e, dict) and e.get("k") and e.get("id")][-MAX:]
            _n[0] = max([0, *(int(str(e["id"])[1:]) for e in _cerradas)])
    except (OSError, ValueError, TypeError):
        pass


def apuntar(e: dict) -> dict:
    """Any thread: one more thing closed."""
    with _lock:
        _n[0] += 1
        e = {"id": f"c{_n[0]}", "t": time.time(), **e}
        _cerradas.append(e)
        del _cerradas[:-MAX]
    if not e.get("priv"):
        threading.Thread(target=_guardar, daemon=True).start()
    return e


# ------------------------------------------------------------------ what a window is, while it is open

def _identidades() -> None:
    """Worker thread: each installed app and what identifies its windows (it looks for ~190 programs on the disk: on
    the interface thread it stopped the pointer 0.7 s)."""
    try:
        _ident[:] = [time.monotonic(), [(a.get_id() or "", st.app_identity(a)) for a in st.installed_apps()]]
    except Exception as exc:  # noqa: BLE001
        print(f"reabrir: {type(exc).__name__}: {exc}", flush=True)
    finally:
        _buscando.clear()
    GLib.idle_add(_completar)


def _app_de(w: Wnck.Window) -> str:
    """GTK thread: the installed app this window belongs to (its .desktop id); "" while the list is being read."""
    if (not _ident[1] or time.monotonic() - _ident[0] > 600) and not _buscando.is_set():
        _buscando.set()
        threading.Thread(target=_identidades, name="aura-apps", daemon=True).start()
    return next((a for a, i in _ident[1] if st.window_is_app(w, i)), "")


def _completar() -> bool:
    """GTK thread: the windows seen before the list was ready."""
    for w in st.windows():
        v = _vivas.get(w.get_xid())
        if v is not None and not v["app"]:
            v["app"] = next((a for a, i in _ident[1] if st.window_is_app(w, i)), "")
    return False


def _mirar(w: Wnck.Window) -> bool:
    """GTK thread, once per window: note what will be needed when it is gone."""
    try:
        pid = w.get_pid()
        if w.get_window_type() != Wnck.WindowType.NORMAL or w.is_skip_tasklist() or pid in (0, os.getpid()):
            return False
        try:
            cwd = os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            cwd = ""
        if w.get_xid() not in _vivas:
            w.connect("name-changed", _otro_titulo)
        _vivas[w.get_xid()] = {"titulos": [(0.0, w.get_name() or "")], "pid": pid, "app": _app_de(w), "nombre": w.get_class_group_name() or st.proc_name(pid),
                               "argv": st._argv(pid)[:40], "cwd": cwd, "nav": st.is_browser_proc(pid), "term": st.is_terminal(w)}
    except Exception as exc:  # noqa: BLE001
        print(f"reabrir: {type(exc).__name__}: {exc}", flush=True)
    return False


def _otro_titulo(w: Wnck.Window) -> None:
    v = _vivas.get(w.get_xid())
    if v:
        v["titulos"] = [*v["titulos"][-3:], (time.monotonic(), w.get_name() or "")]


def _titulo(v: dict, now: str) -> str:
    """The title it had: some programs blank it while they close («Untitled window»)."""
    t = time.monotonic()
    return next((n for at, n in reversed(v.get("titulos") or []) if n and t - at > 1.5), now)


def _documento(titulo: str, argv: list[str], cwd: str) -> str:
    """GTK thread: the file that window showed: its name is in the title; where it is, the desktop's recent files or the
    program's own arguments know."""
    t = titulo.lower()
    for x in argv[1:]:
        p = Path(x if os.path.isabs(x) else os.path.join(cwd or "/", x))
        if not x.startswith("-") and p.name.lower() in t and p.is_file():
            return str(p)
    best = None
    for r in Gtk.RecentManager.get_default().get_items():
        name = (r.get_display_name() or "").lower()
        if len(name) > 2 and name in t and r.get_uri().startswith("file:") and (best is None or r.get_modified() > best[0]):
            p = unquote(urlsplit(r.get_uri()).path)
            if os.path.isfile(p):
                best = (r.get_modified(), p)
    return best[1] if best else ""


def _carpeta(titulo: str) -> str:
    """A terminal's folder, from the usual title «who@pc: ~/folder»."""
    m = re.search(r":\s*(~?/?[^:]*)$", titulo)
    p = os.path.expanduser(m.group(1).strip()) if m else ""
    return p if os.path.isabs(p) and os.path.isdir(p) else ""


def antes(info: dict) -> None:
    """Off the GTK thread, just before SHE closes a window: hers, and (a browser) its tabs with their addresses."""
    _mia[info["xid"]] = time.monotonic()
    if info.get("browser"):
        tabs, priv = _pestanas_de(info["xid"])
        _vivas.setdefault(info["xid"], {"pid": info["pid"], "nav": True, "titulos": []}).update(tabs=tabs, priv=priv)


def _pestanas_de(xid: int) -> tuple[list[dict], bool]:
    try:
        import aura_browser as ab
        import browser_map as bm
        t = next((w for w in bm.asegurar() if w["xid"] == xid), None)
        if t is None:
            return [], False
        e = bm.por_extension(t)
        if e:
            r = ab.call("tabs", {}, timeout=1.5, sock=e[0]["sock"])
            return [{"url": x.get("full") or x.get("url"), "titulo": x.get("title")} for x in r.get("data") or []
                    if x.get("w") == e[1].get("w") and re.match(r"https?:", x.get("url") or "")], bool(t["priv"])
        u = bm.pagina(t).get("url") or ""
        return [{"url": bm._abiertas.get(x["v"], ("",))[0] or (u if x["active"] else ""), "titulo": x["title"]}
                for x in bm.pestanas_ax(t)], bool(t["priv"])
    except Exception as exc:  # noqa: BLE001
        print(f"reabrir: {type(exc).__name__}: {exc}", flush=True)
        return [], False


def _al_cerrar(_scr, w: Wnck.Window) -> None:
    """GTK thread: a window is gone."""
    v = _vivas.pop(w.get_xid(), None)
    if v is None:
        return
    titulo, quien = _titulo(v, w.get_name() or ""), "ella" if time.monotonic() - _mia.pop(w.get_xid(), -99) < 30 else "él"
    e = {"titulo": titulo, "quien": quien, "app": v.get("app", ""), "nombre": v.get("nombre", ""), "argv": v.get("argv"),
         "cwd": v.get("cwd", "")}
    if v["nav"]:
        import browser_map as bm
        priv = bool(v.get("priv") or bm.privada(w.get_xid()))
        e.update(k="ventana", nav=bm.kind(v["pid"]) if os.path.exists(f"/proc/{v['pid']}") else bm._kind_of(f"{v.get('nombre')} {v.get('app')}"),
                 tabs=v.get("tabs") or [], priv=priv, titulo=st.strip_browser(titulo))
    elif v.get("term"):
        e.update(k="app", carpeta=_carpeta(titulo))
    else:
        e.update(k="app", doc=_documento(titulo, v.get("argv") or [], v.get("cwd") or ""))
    apuntar(e)


def vigilar() -> None:
    """GTK thread, once at startup."""
    _cargar()
    scr = st._screen()
    for i, w in enumerate(scr.get_windows() or []):
        GLib.timeout_add(500 + 60 * i, _mirar, w)
    scr.connect("window-opened", lambda _s, w: GLib.timeout_add(1200, _mirar, w) and None)  # its class and title settle first
    scr.connect("window-closed", _al_cerrar)


# ------------------------------------------------------------------ the list

def _de_extension() -> list[dict]:
    """Tabs closed in the browsers with the extension, by anybody."""
    out = []
    try:
        import aura_browser as ab
        for h in ab.hosts():
            r = ab.call("closed", {}, timeout=1.0, sock=h["sock"])
            for x in (r.get("data") or []) if r.get("ok") else []:
                out.append({"id": f"{h['label']}:{x['n']}", "k": "pestana", "t": x["t"] / 1000, "titulo": x.get("title") or "", "nav": h["browser"],
                            "url": x["url"], "priv": bool(x.get("inc")), "win": x.get("win"), "sock": h["sock"], "pos": x.get("index"), "w": x.get("w")})
    except Exception as exc:  # noqa: BLE001
        print(f"reabrir: {type(exc).__name__}: {exc}", flush=True)
    return out


def lista() -> list[dict]:
    """Newest first. The tabs that went with a window belong to that window."""
    now = time.time()
    with _lock:
        _cerradas[:] = [e for e in _cerradas if not (e.get("priv") and now - e["t"] > PRIV_S)]
        rows = [dict(e) for e in _cerradas]
    ext = [x for x in _de_extension() if not (x["priv"] and now - x["t"] > PRIV_S)]
    for x in list(ext):
        if not x["win"]:
            continue
        v = next((r for r in rows if r["k"] == "ventana" and r.get("nav") == x["nav"] and abs(r["t"] - x["t"]) < 6
                  and bool(r.get("priv")) == x["priv"]), None)
        if v is not None:
            if not v.get("de_ext") and v.get("tabs"):
                pass  # already known, with their order
            else:
                v["de_ext"] = True
                v["tabs"] = [*(v.get("tabs") or []), {"url": x["url"], "titulo": x["titulo"]}]
            ext.remove(x)
    own = {(r.get("url"), round(r["t"] / 4)) for r in ext}
    rows = [r for r in rows if not (r["k"] == "pestana" and ((r.get("url"), round(r["t"] / 4)) in own or (r.get("url"), round(r["t"] / 4) - 1) in own))]
    with _lock:
        gone = set(_vueltas)
    return sorted((r for r in rows + ext if r["id"] not in gone), key=lambda r: -r["t"])


_vueltas: list[str] = []  # ids already brought back


def _que_es(e: dict) -> str:
    p = " privada" if e.get("priv") else ""
    if e["k"] == "pestana":
        return f"pestaña{p} «{(e.get('titulo') or e.get('url') or '')[:60]}» de {str(e.get('nav') or 'navegador').capitalize()}"
    if e["k"] == "ventana":
        n = len(e.get("tabs") or [])
        return f"ventana{p} de {str(e.get('nav') or 'navegador').capitalize()} «{e.get('titulo', '')[:50]}»" + (f" ({n} pestañas)" if n > 1 else "")
    return f"app {e.get('nombre') or ''} «{e.get('titulo', '')[:60]}»"


def _hace(t: float) -> str:
    s = max(0, time.time() - t)
    return "ahora mismo" if s < 60 else f"hace {s / 60:.0f} min" if s < 5400 else f"hace {s / 3600:.0f} h" if s < 129600 else f"hace {s / 86400:.0f} días"


def _fila(e: dict) -> str:
    return f"[{e['id']}] {_que_es(e)}, {_hace(e['t'])}" + (f", la cerró {'Artemis' if e.get('quien') == 'ella' else 'él'}" if e.get("quien") else "")


def _elegir(q: str, rows: list[dict]) -> dict | None:
    """The most recent of those that match best what he named."""
    if not q:
        return rows[0]
    hit = next((r for r in rows if r["id"].lower() == q.strip("[] ").lower()), None)
    if hit:
        return hit
    toks = [t for t in st.norm(q).split() if t not in st.STOP]
    best = (0, None)
    for r in rows:
        site = " ".join([urlsplit(r.get("url") or "").hostname or "", *((urlsplit(x.get("url") or "").hostname or "") + " " + (x.get("titulo") or "") for x in r.get("tabs") or [])])
        hay = " " + st.norm(f"{_que_es(r)} {r.get('app', '')} {r.get('doc', '')} {site}")
        s = sum(f" {t}" in hay for t in toks)
        if s > best[0]:
            best = (s, r)
    return best[1] if toks and best[0] * 2 >= len(toks) else None


# ------------------------------------------------------------------ bringing it back

def _abrir_tabs(e: dict, tabs: list[dict]) -> tuple[bool, str]:
    import aura_browser as ab
    import browser_map as bm
    urls = [x["url"] for x in tabs if re.match(r"https?:", x.get("url") or "")]
    ws, priv = bm.asegurar(), bool(e.get("priv"))
    mine = [w for w in ws if w["kind"] == e.get("nav") and not w["app"]]
    host = next((h for h in ab.hosts() if h["sock"] == e.get("sock")), None) or next((h for h in ab.hosts() if h["browser"] == e.get("nav")), None)
    front = next((w for w in mine if not w["priv"]), None)
    if e["k"] == "ventana" and not host and not priv and front and e.get("ultima") and len(urls) < len(tabs):
        ok, note = _la_ultima(front, ws)  # some of its pages gave no address: the browser remembers them all
        if ok:
            return ok, note
    if urls and host and (not priv or any(w["priv"] and bm.por_extension(w) for w in mine)):
        r = ab.call("reopen", {"urls": urls[:30], "inc": priv, "w": e.get("w"), "pos": e.get("pos"), "ventana": e["k"] == "ventana"},
                    timeout=12, sock=host["sock"])
        if r.get("ok"):
            w = next((w for w in bm.ventanas() if w["kind"] == e.get("nav")), None)
            if w:
                st.activate_verified(w["xid"])
            return True, ""
    if urls:
        first = ab.navegador({"accion": "abrir", "url": urls[0], "navegador": e.get("nav") or "", "privada": "si" if priv else "no",
                              **({"ventana": "nueva"} if e["k"] == "ventana" else {"nueva": "otra"})})
        for u in urls[1:12] if first["ok"] else []:
            ab.navegador({"accion": "abrir", "url": u, "navegador": e.get("nav") or "", "privada": "si" if priv else "no", "nueva": "otra"})
        return bool(first["ok"]), "" if first["ok"] else first["text"]
    if priv:
        return False, "Era privada y no guardé su dirección: el navegador tampoco la recuerda."
    if front:
        return _la_ultima(front, ws)
    w, why = _navegador_cerrado(e)
    return w, why


def _la_ultima(front: dict, ws: list[dict]) -> tuple[bool, str]:
    """Every browser brings its last closed tab (or window) back with this key."""
    import browser_map as bm
    n0 = len(ws), len(bm.pestanas_ax(front))
    if st.send_keys(front["xid"], "ctrl+shift+t"):
        for _ in range(15):
            time.sleep(0.15)
            if (len(bm.ventanas()), len(bm.pestanas_ax(front))) != n0:
                return True, "la recuperó el propio navegador: comprueba que es esa"
    return False, "No pude recuperarla."


def _navegador_cerrado(e: dict) -> tuple[bool, str]:
    """The whole browser was closed: start it again with the pages it had, if it knows how."""
    import browser_map as bm
    app = next((x for x in bm.instalados() if x["kind"] == e.get("nav")), None)
    if app is None:
        return False, f"{str(e.get('nav')).capitalize()} no está instalado."
    before = {w["xid"] for w in bm.ventanas()}
    keep = [x for x in (e.get("argv") or [])[1:] if x.startswith(("--user-data-dir", "--profile-directory"))]
    again = ["--restore-last-session"] if e.get("nav") in CHROMIUM else []
    bm._popen([*(st.a11y_launch_argv(" ".join(app["argv"])) or app["argv"]), *keep, *again])
    for _ in range(80):
        time.sleep(0.2)
        if any(w["xid"] not in before and w["kind"] == e.get("nav") for w in bm.ventanas()):
            return True, "con las páginas que tenía" if again else "sus pestañas: menú Historial, Restaurar sesión anterior"
    return False, "Lo lancé, pero su ventana no aparece todavía."


def _abrir_app(e: dict) -> tuple[bool, str]:
    before = set(st.on_main(lambda: [w.get_xid() for w in st.todas()]))
    app = next((a for a in Gio.AppInfo.get_all() if e.get("app") and a.get_id() == e["app"]), None)
    pids: list = []
    doc = e.get("doc") if e.get("doc") and os.path.isfile(e["doc"]) else ""
    if e.get("carpeta") and app is not None and os.path.isdir(e["carpeta"]):
        p = subprocess.Popen(st.command_argv(app.get_commandline() or "")[:1], cwd=e["carpeta"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, env=_entorno())
        threading.Thread(target=p.wait, daemon=True).start()
        prioridad.suelta(p.pid)
        pids.append(p.pid)
    elif app is not None and doc:
        st.on_main(lambda: app.launch([Gio.File.new_for_path(doc)], st.Gdk_launch_context()))
    elif app is not None:
        st.on_main(lambda: st.launch_app(app, pids))
    elif e.get("argv") and (os.path.exists(e["argv"][0]) or not os.path.isabs(e["argv"][0])):
        try:
            p = subprocess.Popen(e["argv"], cwd=e.get("cwd") if os.path.isdir(e.get("cwd") or "") else None, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=_entorno())
        except OSError as exc:
            return False, f"No pude abrirla: {exc.strerror}"
        threading.Thread(target=p.wait, daemon=True).start()
        prioridad.suelta(p.pid)
        pids.append(p.pid)
    else:
        return False, "No sé con qué programa se abría."
    ident = st.app_identity(app) if app is not None else None
    r = st._esperar_ventana(e.get("nombre") or "la app", before, pids, lambda w: ident is not None and st.window_is_app(w, ident))
    if not getattr(r, "ok", True) and doc and app is not None:  # one that was open shows the document in a tab of its window
        w = st.on_main(lambda: next((x.get_xid() for x in st.windows() if os.path.basename(doc).lower() in (x.get_name() or "").lower()), 0))
        if w:
            st.activate_verified(w)
            return True, f"con {os.path.basename(doc)}"
    return bool(getattr(r, "ok", True)), (f"con {os.path.basename(doc)}" if doc else f"en {e['carpeta']}" if e.get("carpeta") else "") if getattr(r, "ok", True) else str(r)


def _entorno() -> dict:
    return {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL", k, re.I)}


def reabrir(a: dict) -> dict:
    """Bring back the last thing closed, or the one named (que= words of it, or an id of the list)."""
    rows = lista()
    if not rows:
        return {"text": "No tengo nada cerrado que reabrir (lo apunto desde que estoy encendida).", "ok": False}
    if st._yes(a.get("lista")) or str(a.get("que") or "").strip().lower() == "lista":
        return {"text": "Cerrado, lo último primero:\n" + "\n".join(_fila(r) for r in rows[:15]), "ok": True,
                **({"privado": True} if any(r.get("priv") for r in rows[:15]) else {})}
    e = _elegir(str(a.get("que") or "").strip(), rows)
    if e is None:
        return {"text": f"Nada cerrado coincide con «{a.get('que')}». Lo último cerrado (elige con que=id):\n"
                + "\n".join(_fila(r) for r in rows[:10]), "ok": False, **({"privado": True} if any(r.get("priv") for r in rows[:10]) else {})}
    e["ultima"] = not any(r["t"] > e["t"] and r.get("nav") == e.get("nav") and not r.get("priv") for r in rows)
    try:
        ok, note = (_abrir_app(e) if e["k"] == "app" else _abrir_tabs(e, e.get("tabs") or [] if e["k"] == "ventana" else [e]))
    except _ERRORES as exc:
        ok, note = False, f"No pude: {getattr(exc, 'message', '') or exc}"
    if not ok:
        return {"text": f"No reabrí la {_que_es(e)}: {note}", "ok": False, **({"privado": True} if e.get("priv") else {})}
    _vueltas.append(e["id"])
    if not e.get("sock"):
        with _lock:
            _cerradas[:] = [x for x in _cerradas if x["id"] != e["id"]]
        _guardar()
    rest = [r for r in rows if r["id"] != e["id"] and not r.get("priv")][:3]
    return {"text": f"Reabrí la {_que_es(e)}{', ' + note if note else ''}." + (
        " Antes se cerró: " + "; ".join(_fila(r) for r in rest) + "." if rest else ""), "ok": True, **({"privado": True} if e.get("priv") else {})}


if WINDOWS:  # what Wnck, Gio and the GTK recent files do here, Windows does its own way
    from reabrir_windows import _abrir_app, _navegador_cerrado, vigilar  # noqa: E402, F401, F811


def register(desktop) -> None:
    desktop.TOOLS["reabrir"] = (reabrir, "Vuelve a abrir lo cerrado (pestaña, ventana o app), lo cerrara él o tú.",
                                desktop.P(que="?nombre o id; vacío=lo último", lista="?si"))
    desktop.TOOL_CLASS["reabrir"] = "hands"
    desktop.THREAD_SAFE.add("reabrir")
