"""Banco de pruebas de Artemis: corre las tareas de tareas.jsonl con el motor REAL y las herramientas REALES, una a una,
sobre cosas que crea el propio banco (app de prueba, carpeta temporal, páginas locales, navegador desechable), y
mide cada una: acierto, tiempo, llamadas al modelo, tokens, herramientas, capturas y la respuesta final.

    python aura/banco/correr.py --lista                 # qué tareas hay
    python aura/banco/correr.py                         # modo seco (por defecto): modelo de mentira con guion, gratis
    python aura/banco/correr.py --real --tareas a,b     # con DeepSeek de verdad (la clave sale del .env; cuesta)
    python aura/banco/correr.py --real --proveedor gemini --modelo gemini-3.8-flash --tope-usd 0.05

Windows: con el Python del proyecto (.venv\\Scripts\\python.exe). Linux: con /usr/bin/python3 (GTK, Wnck, AT-SPI)
sobre una pantalla virtual, nunca la del usuario: aura/banco/linux.sh lo monta (Xvfb :93 + gestor mínimo).

Aislado: AURA_DB, la configuración de Aura (APPDATA/LOCALAPPDATA o XDG_*) y la casa (USERPROFILE/HOME) apuntan a una
carpeta temporal que se borra al final; la guardia (guardia.py) bloquea o emula lo que saldría del banco; el foco
vuelve a la ventana del usuario tras cada tarea. Resultados: banco/resultados/<fecha>_<modo>_<sistema>.json y .md.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
ROOT = CODE.parent
WINDOWS = sys.platform == "win32"
PLATAFORMA = "windows" if WINDOWS else "linux"
sys.path.insert(0, str(HERE))

import entorno as entorno_mod  # noqa: E402
import informe  # noqa: E402
import verificar  # noqa: E402


# ------------------------------------------------------------------ tareas
def cargar_tareas(path: Path = HERE / "tareas.jsonl") -> list[dict]:
    out = []
    for n, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if ln.strip() and not ln.lstrip().startswith("#"):
            try:
                out.append(json.loads(ln))
            except ValueError as exc:
                raise SystemExit(f"tareas.jsonl línea {n}: {exc}") from None
    return out


def guion_de(g):
    """Un guion puede ser una lista (ambos sistemas) o {"windows": [...], "linux": [...]}."""
    if isinstance(g, dict):
        return g.get(PLATAFORMA) or []
    return g or []


def plan(tareas: list[dict], sel: list[str] | None, categoria: str | None, solo_reales: bool) -> list[tuple[dict, bool]]:
    """(tarea, es_preparación) en orden; una tarea que depende de otra la trae antes como preparación."""
    por_id = {t["id"]: t for t in tareas}
    elegidas = [t for t in tareas if PLATAFORMA in t.get("plataformas", ["windows", "linux"])
                and (not sel or t["id"] in sel) and (not categoria or categoria.lower() in t["categoria"].lower())
                and (not solo_reales or t.get("real"))]
    if sel:
        faltan = [s for s in sel if s not in por_id]
        if faltan:
            raise SystemExit(f"tareas desconocidas: {', '.join(faltan)}")
    out, vistos = [], set()
    for t in elegidas:
        dep = t.get("depende")
        if dep and dep not in vistos and dep in por_id:
            out.append((por_id[dep], dep not in {x["id"] for x in elegidas}))
            vistos.add(dep)
        if t["id"] not in vistos:
            out.append((t, False))
            vistos.add(t["id"])
    return out


# ------------------------------------------------------------------ la clave (como aura_app.load_env, sin mostrarla)
def clave(env_file: Path, nombre: str = "DEEPSEEK_API_KEY") -> str:
    """La variable `nombre` del .env del repo encima del entorno, igual que aura_app.load_env(). Nunca se imprime."""
    val = os.environ.get(nombre, "")
    if env_file.is_file():
        for raw in env_file.read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            if k.strip() == nombre:
                val = v.strip().strip('"').strip("'")
    return val


def clave_deepseek(env_file: Path) -> str:
    return clave(env_file, "DEEPSEEK_API_KEY")


def claves_api(env_file: Path) -> dict[str, str]:
    """Todas las *_API_KEY no vacías (.env encima del entorno). Solo valores en memoria: nunca se imprimen."""
    nombres = {k for k in os.environ if k.endswith("_API_KEY")}
    if env_file.is_file():
        for raw in env_file.read_text().splitlines():
            k = raw.strip().partition("=")[0].strip()
            if k.endswith("_API_KEY") and not raw.strip().startswith("#"):
                nombres.add(k)
    return {n: v for n in sorted(nombres) if (v := clave(env_file, n))}


def ajustes_motor(a) -> dict:
    """settings["engine"] de la corrida: proveedor, modelo y la mezcla (--mezcla proveedor:modelo, --mezcla-pasos)."""
    eng = {"provider": getattr(a, "proveedor", None) or "deepseek"}
    if getattr(a, "modelo", None):
        eng["model"] = a.modelo
    if getattr(a, "mezcla", None) is not None:
        if a.mezcla in ("", "no"):
            eng["escalate"] = False
        else:
            prov, _, mod = a.mezcla.partition(":")
            eng["escalate"] = {"provider": prov, **({"model": mod} if mod else {})}
            if getattr(a, "mezcla_pasos", None):
                eng["escalate"]["after_steps"] = a.mezcla_pasos
    return eng


def modelo_embeddings_real() -> str:
    """La carpeta del modelo local de embeddings del usuario (solo se lee), si existe."""
    if os.environ.get("AURA_EMBED_DIR"):
        return os.environ["AURA_EMBED_DIR"]
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Aura"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "aura"
    p = base / "models" / "multilingual-e5-small"
    return str(p) if p.is_dir() else ""


def borrar_al_salir(carpeta: str) -> None:
    """La carpeta temporal se borra cuando este proceso ya cerró la base de datos (en Windows un archivo abierto no
    se puede borrar): un proceso aparte, sin ventana, espera a que este termine y la borra."""
    import shutil
    import subprocess
    shutil.rmtree(carpeta, ignore_errors=True)
    if os.path.isdir(carpeta):
        codigo = ("import os,shutil,sys,time\nfor _ in range(30):\n    time.sleep(1)\n"
                  "    shutil.rmtree(sys.argv[1], ignore_errors=True)\n    if not os.path.isdir(sys.argv[1]): break")
        kw = {"creationflags": 0x08000008} if WINDOWS else {"start_new_session": True}  # sin ventana, desligado
        subprocess.Popen([sys.executable, "-c", codigo, carpeta], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True, **kw)


# ------------------------------------------------------------------ el banco
class Banco:
    def __init__(self, args, ent: entorno_mod.Entorno, claves: dict | str):
        self.a = args
        self.e = ent
        self.claves = claves if isinstance(claves, dict) else {"DEEPSEEK_API_KEY": claves}  # nombre -> valor (nunca se imprime)
        self.seco = not args.real
        self.n = 0  # ids de tarea del motor, seguidos durante toda la corrida (t1, t2...)
        self.resultados: list[dict] = []
        self.terminado = threading.Event()

    # -------------------------------------------------------------- arranque (hilo del banco)
    def importar(self) -> None:
        import desktop
        import engine
        import store
        self.desktop, self.engine, self.store = desktop, engine, store
        if not self.seco:
            aj = {"engine": ajustes_motor(self.a)}
            if aj["engine"]["provider"] not in engine.PROVIDERS:
                raise RuntimeError(f"Proveedor desconocido: {aj['engine']['provider']} (hay: {', '.join(engine.PROVIDERS)})")
            motor = engine.Engine({}, aj, None, None)
            nombres = {motor.provider()[1]["key"]}
            esc = motor.escalation()
            if esc:
                nombres.add(esc[1]["key"])
            faltan = sorted(n for n in nombres if not self.claves.get(n))
            if faltan:
                raise RuntimeError(f"Falta {', '.join(faltan)} en .env: el modo real no puede correr así.")
            self.claves = {n: self.claves[n] for n in nombres}
        store.session()
        try:
            import memory
            memory.attach()  # como la app: observa los eventos y deriva recuerdos
        except Exception as exc:  # noqa: BLE001
            print(f"  (memoria no disponible: {exc})")
        try:  # las herramientas que la app registra al arrancar, para que el modelo vea lo mismo que en uso real
            import canal
            canal.register(desktop)
        except Exception:  # noqa: BLE001
            pass
        if WINDOWS:
            try:
                from ui_qt import interfaz
                interfaz.register(desktop, None)
            except Exception:  # noqa: BLE001
                pass
        self.ab = None
        if self.e.navegador_disponible():
            try:  # como la app: `navegador` aparece mientras la extensión del navegador (el de prueba) está conectada
                import aura_browser
                aura_browser.register(desktop)
                self.ab = aura_browser
            except Exception as exc:  # noqa: BLE001
                print(f"  (extensión del navegador no disponible: {exc})")
        from guardia import Guardia
        self.g = Guardia(self.e, desktop, self.a.permitir_capturas)
        self.g.instalar()
        if self.seco:
            from falso_llm import FalsoLLM
            self.llm = FalsoLLM()
        elif self.a.depurar:
            self._grabar_sse()
        # el vigía del hilo de la interfaz (como en la app): cada bloqueo > 100 ms con dónde estaba
        import bucle
        self.bloqueos: list[tuple[float, float, str]] = []  # (fin monotónico, ms, dónde)

        def bloqueo(ms, pila):
            lineas = [ln.strip() for ln in pila.splitlines() if ln.strip().startswith("File ")]
            nuestras = [ln for ln in lineas if re.search(r"[\\/]aura[\\/]", ln) and "bucle.py" not in ln]
            self.bloqueos.append((time.monotonic(), ms, ((nuestras or lineas or [""])[-1])[-160:]))
        self.vigia = bucle.vigilar(bloqueo)

    def _grabar_sse(self) -> None:
        """Real con --depurar: cada respuesta del modelo tal como llegó (las líneas SSE crudas, sin la petición ni
        la clave) y las herramientas que el modelo veía en ese momento, para ver si un fallo es del modelo o nuestro."""
        engine, desktop = self.engine, self.desktop
        self.sse: list[dict] = []
        leer = engine.read_sse

        def read_sse(lines, *a, **k):
            crudo: list[str] = []

            def copia():
                for ln in lines:
                    s = ln.decode("utf-8", "replace") if isinstance(ln, (bytes, bytearray)) else str(ln)
                    if s.strip():
                        crudo.append(s.rstrip("\r\n"))
                    yield ln
            try:
                return leer(copia(), *a, **k)
            finally:
                specs = {s["function"]["name"]: s["function"].get("parameters") for s in desktop.specs()}
                self.sse.append({"tarea": getattr(self, "tarea_actual", ""), "sse": crudo,
                                 "herramientas": len(specs), "navegador_parametros": specs.get("navegador", "(no está)")})
        engine.read_sse = read_sse

    def requisitos(self, t: dict) -> str:
        """Por qué no se puede correr esta tarea aquí ('' = se puede)."""
        for r in t.get("requiere", []):
            if r == "navegador" and not self.e.navegador_disponible():
                return "sin navegador de prueba en este sistema"
            if r == "volumen":
                v = self.g.orig("volumen", {"accion": "estado"})
                if not v.get("ok"):
                    return "no se puede leer el volumen aquí"
            if r == "primer_plano" and WINDOWS:  # pulsar por accesibilidad trae la ventana delante
                import system_tools as st
                if getattr(st, "session_locked", lambda: False)():
                    return "la sesión de Windows está bloqueada: ninguna ventana puede ponerse delante"
            if r == "portapapeles" and WINDOWS and self._clip_guardar() is None:
                return "el portapapeles del usuario tiene algo que no se puede restaurar exactamente"
        return ""

    # -------------------------------------------------------------- portapapeles (guardar y restaurar exacto)
    def _clip_guardar(self):
        if not WINDOWS:
            return []  # Linux: la pantalla virtual tiene su propio portapapeles
        import ctypes
        import system_tools as st
        if not st._open_clipboard():
            return None
        try:
            snap, f = [], 0
            while True:
                f = st.user32.EnumClipboardFormats(f)
                if not f:
                    return snap
                if f in (2, 3, 9, 14, 0x82, 0x83, 0x8E):
                    return None
                h = st.user32.GetClipboardData(f)
                if not h:
                    continue
                n = st.kernel32.GlobalSize(h)
                p = st.kernel32.GlobalLock(h)
                if not p:
                    return None
                try:
                    snap.append((f, ctypes.string_at(p, n)))
                finally:
                    st.kernel32.GlobalUnlock(h)
        finally:
            st.user32.CloseClipboard()

    def _clip_restaurar(self, snap) -> bool:
        if not WINDOWS or snap is None:
            return True
        import system_tools as st
        if not st._open_clipboard():
            return False
        try:
            st.user32.EmptyClipboard()
            for f, data in snap:
                if f in (1, 7, 16) and any(x == 13 for x, _ in snap):
                    continue
                h = st._global(data)
                if h and not st.user32.SetClipboardData(f, h):
                    st.kernel32.GlobalFree(h)
            for name in st._EXCLUDE_FORMATS:
                fmt = st.user32.RegisterClipboardFormatW(name)
                h = st._global(b"\0\0\0\0")
                if fmt and h:
                    st.user32.SetClipboardData(fmt, h)
            return True
        finally:
            st.user32.CloseClipboard()

    def _clip_texto(self) -> str | None:
        if WINDOWS:
            import system_tools as st
            return st.clipboard_get()
        r = self.g.orig("portapapeles", {})
        m = re.search(r"«(.*)»", r.get("text", ""), re.S)
        return m.group(1) if m else None

    # -------------------------------------------------------------- foco del usuario
    def _foco(self) -> int:
        if not WINDOWS:
            return 0
        import system_tools as st
        return st.user32.GetForegroundWindow() or 0

    def _devolver_foco(self, hwnd: int) -> None:
        if WINDOWS and hwnd:
            import system_tools as st
            if st.user32.IsWindow(hwnd):
                try:
                    st.activate_verified(hwnd)
                except Exception:  # noqa: BLE001
                    pass

    def _pestanas_ext(self) -> list[dict]:
        """Las pestañas del navegador de prueba según su extensión ([] sin extensión)."""
        if not (self.ab and self.e.con_extension):
            return []
        out = []
        for h in self.ab.hosts(fresh=True):
            r = self.ab.call("tabs", sock=h["sock"])
            out += [t for t in (r.get("data") or []) if r.get("ok") and isinstance(t, dict)]
        return out

    def _titulo_navegador(self) -> str:
        """El título de la pestaña delante: por la extensión si está (no depende de ventanas ni de la sesión de
        Windows), si no por la ventana del navegador."""
        activa = [t for t in self._pestanas_ext() if t.get("active")]
        if activa:
            return str(activa[-1].get("title") or "")
        import system_tools as st
        pids = self.e.pids_navegador()
        ws = [w for w in st.windows() if w.get_pid() in pids]
        return ws[0].get_name() if ws else ""

    def _esperar_navegador(self, titulo: str, espera: float = 25.0) -> bool:
        t0 = time.monotonic()
        self.visto = ""
        while time.monotonic() - t0 < espera:
            if self.e.con_extension:
                ts = self._pestanas_ext()
                self.visto = "; ".join(str(t.get("title") or t.get("url") or "") for t in ts) or "sin pestañas"
                hay = any(titulo.lower() in str(t.get("title") or "").lower() for t in ts)
            else:
                self.visto = self._titulo_navegador()
                hay = titulo.lower() in self.visto.lower()
            if hay:
                time.sleep(0.3 if self.e.con_extension else 1.0)  # que termine de pintar la página
                return True
            time.sleep(0.25)
        return False

    def _esperar_extension(self, conectada: bool, espera: float = 40.0) -> bool:
        """Hasta que `navegador` esté (o ya no esté) entre las herramientas, como la vería el modelo: el vigía de
        aura_browser la pone o la quita cada 3 s según haya un navegador conectado."""
        if self.ab is None:
            return not conectada
        t0 = time.monotonic()
        while time.monotonic() - t0 < espera:
            if ("navegador" in self.desktop.TOOLS) == conectada and bool(self.ab.hosts(fresh=True)) == conectada:
                return True
            time.sleep(0.2)
        return False

    # -------------------------------------------------------------- una tarea
    def correr(self, t: dict, prep: bool) -> dict:
        pedidos = t.get("pedidos") or [t["pedido"]]
        self.tarea_actual = t["id"]
        r = {"id": t["id"], "categoria": t["categoria"], "pedidos": pedidos, "preparacion": prep,
             "real_representativa": bool(t.get("real"))}
        motivo = self.requisitos(t)
        if motivo:
            r.update(estado="omitida", motivo=motivo)
            return r
        e = self.e
        e.reponer_archivos()
        ini = t.get("inicio") or {}
        foco = self._foco()
        clip = None
        try:
            if ini.get("app") and not e.abrir_app(ini["app"]):
                r.update(estado="error_montaje", exito=False, error="la app de prueba no arrancó")
                return self._vacio(r)
            if ini.get("navegador"):
                con_ext = self.ab is not None and not ini.get("sin_extension")
                # también con extensión: un host que siga ahí (navegador anterior) haría creer que ya conectó
                if not self._esperar_extension(False, 8):
                    r.update(estado="error_montaje", exito=False, error="la extensión de la tarea anterior sigue "
                                                                        "conectada")
                    return self._vacio(r)
                if not e.abrir_navegador(ini["navegador"], extension=con_ext):
                    r.update(estado="error_montaje", exito=False, error="no se pudo abrir el navegador de prueba")
                    return self._vacio(r)
                if con_ext and not (e.con_extension and self._esperar_extension(True, 60)):
                    e.con_extension = False
                    r.update(estado="error_montaje", exito=False, error="la extensión de Artemis no se conectó en el "
                                                                        "navegador de prueba")
                    return self._vacio(r)
                r["extension"] = con_ext
                primera = entorno_mod.PAGINAS[ini["navegador"][0]][0]
                if not self._esperar_navegador(primera):
                    r.update(estado="error_montaje", exito=False, error="el navegador de prueba no mostró la página "
                                                                        f"(se ve: {getattr(self, 'visto', '')[:200]})")
                    return self._vacio(r)
            if hasattr(self.desktop, "_target_xid"):
                self.desktop._target_xid = 0  # sin «ventana de trabajo» de la tarea anterior
            self.g.permisos = set(t.get("permisos", []))
            if "portapapeles" in self.g.permisos:
                clip = self._clip_guardar()
            return self._ejecutar(t, pedidos, r)
        finally:
            if clip is not None and not self._clip_restaurar(clip):
                r["aviso"] = "no se pudo restaurar el portapapeles"
            self.g.permisos = set()
            e.cerrar_app()
            if e.nav is not None:
                e.cerrar_navegador()
                self._esperar_extension(False, 8)  # la siguiente tarea ve las herramientas de siempre
            self._devolver_foco(foco)

    def _vacio(self, r: dict) -> dict:
        r.update(tiempo_s=None, primera_accion_s=None, respuesta="",
                 llm={"llamadas": 0, "entrada": 0, "cache": 0, "salida": 0, "ms": 0, "coste_usd": 0},
                 herramientas={"total": 0, "fallidas": 0, "bloqueadas": 0, "emuladas": 0, "capturas": 0, "ms": 0,
                               "secuencia": []}, verificacion=[])
        return r

    def _ejecutar(self, t: dict, pedidos: list[str], r: dict) -> dict:
        engine, store, desktop = self.engine, self.store, self.desktop
        eventos: list[tuple[float, str, str]] = []
        aprobaciones = []

        def on_event(tid, kind, data):
            eventos.append((time.monotonic(), tid, kind))

        def confirm(summary, reply, task_id=None, info=None):
            aprobaciones.append(summary)
            reply(True)  # la guardia ya decidió qué se puede hacer

        settings = {"modo": "auto", "engine": ajustes_motor(self.a), "approval_timeout": 10}
        if self.seco:
            settings["engine"] = {"provider": "deepseek", "escalate": False}  # el guion es de un solo modelo
        claves = dict(self.claves) if not self.seco else {"DEEPSEEK_API_KEY": "seco"}
        eng = engine.Engine(claves, settings, on_event, confirm)
        logs: list[str] = []
        eng.log = logs.append
        eng.sched.n = self.n
        if self.seco:
            from falso_llm import Pool
            gs = t.get("guiones") or [t.get("guion")]
            subs = {k: guion_de(v) for k, v in (t.get("subguiones") or {}).items()}  # las partes de paralelo
            self.llm.cargar({**subs, **{p: guion_de(g) for p, g in zip(pedidos, gs)}},
                            {"casa": str(self.e.casa), "pruebas": str(self.e.pruebas), "url": self.e.url})
            eng.pool = Pool(self.llm)
        else:
            eng.warm()  # como la app al arrancar: la conexión TLS ya está abierta
        store.kv_set("fresco_desde", time.time())  # sin historia de tareas anteriores del banco
        store.flush(2.0)
        snap_chars = len(desktop.snapshot() or "")
        n_llamadas_g = len(self.g.llamadas)
        latidos0 = getattr(getattr(self, "vigia", None), "beats", 0)
        t0, t0_reloj = time.monotonic(), time.time()
        # varias peticiones seguidas (retrasos[i] = segundos antes de la i-ésima) y, si la tarea lo pide, «para»
        # a los para_en segundos: lo que mide la categoría de concurrencia
        retrasos = list(t.get("retrasos") or [])
        tareas, aceptadas_ms, envio_s = [], [], []
        parada: dict = {}
        if t.get("para_en") is not None:
            def parar():
                time.sleep(max(0.0, t0 + float(t["para_en"]) - time.monotonic()))
                tp = time.monotonic()
                eng.cancel()
                while time.monotonic() - tp < 5 and any(x is not None and x.state not in ("done", "failed",
                                                                                        "cancelled") for x in tareas):
                    time.sleep(0.005)
                parada.update(ms=round((time.monotonic() - tp) * 1000), en_s=round(tp - t0, 3),
                              manos_libres=eng.sched.hands.owner is None)
            hilo_para = threading.Thread(target=parar, daemon=True, name="banco-para")
            hilo_para.start()
        for i, p in enumerate(pedidos):
            if i < len(retrasos) and retrasos[i]:
                time.sleep(float(retrasos[i]))
            ta = time.monotonic()
            tareas.append(eng.submit(p, "parallel", "voice"))
            aceptadas_ms.append(round((time.monotonic() - ta) * 1000, 1))
            envio_s.append(round(ta - t0, 3))
        limite = t0 + self.a.timeout
        while time.monotonic() < limite and any(x is not None and x.state not in ("done", "failed", "cancelled")
                                                for x in tareas):
            time.sleep(0.05)
        estado = "ok"
        if any(x is not None and x.state not in ("done", "failed", "cancelled") for x in tareas):
            estado = "tiempo_agotado"
            eng.cancel()
            t1 = time.monotonic()
            while time.monotonic() - t1 < 8 and any(x.state not in ("done", "failed", "cancelled") for x in tareas):
                time.sleep(0.1)
        t1 = time.monotonic()
        while time.monotonic() - t1 < 2 and not all(x.ended for x in tareas if x is not None):
            time.sleep(0.01)  # el planificador marca el final justo después del «done»
        t_fin = max((x.ended or time.monotonic()) for x in tareas if x is not None)
        if t.get("para_en") is not None:
            hilo_para.join(6)
        self.n = eng.sched.n
        ids = {x.id for x in tareas if x is not None}
        ids |= {k for x in tareas if x is not None for k in (getattr(x, "children", None) or [])}  # sus partes
        if any(x is not None and x.state == "failed" for x in tareas):
            estado = "fallida"
        time.sleep(0.4)  # la app de prueba escribe su estado cada 150 ms
        store.flush(3.0)

        # ---- modelo (eventos llm_call del store) y herramientas (la guardia)
        llm = {"llamadas": 0, "entrada": 0, "cache": 0, "salida": 0, "ms": 0, "coste_usd": 0.0, "detalle": []}
        una = False
        for tid in ids:
            key = store.task_key(tid)
            for ev in store.query("SELECT ts, kind, data FROM events WHERE task = ? AND kind IN ('llm_call', "
                                  "'one_call', 'pista', 'tool_closes', 'error', 'escalate') ORDER BY id", (key,)):
                d = ev["data"] if isinstance(ev["data"], dict) else json.loads(ev["data"] or "{}")
                if ev["kind"] == "llm_call":
                    llm["llamadas"] += 1
                    llm["entrada"] += d.get("in") or 0
                    llm["cache"] += d.get("hit") or 0
                    llm["salida"] += d.get("out") or 0
                    llm["ms"] += d.get("ms") or 0
                    llm["coste_usd"] += d.get("cost") or 0
                    llm["detalle"].append({"tarea": tid, "fin_s": round(ev["ts"] - t0_reloj, 3), "ms": d.get("ms"),
                                           "entrada": d.get("in"), "cache": d.get("hit"), "salida": d.get("out"),
                                           "con_herramientas": d.get("tools"), "modelo": d.get("model")})
                elif ev["kind"] == "one_call":
                    una = True
                elif ev["kind"] == "pista":  # las pistas que el motor añade a un resultado (tokens de más)
                    llm["pistas"] = llm.get("pistas", 0) + 1
                    llm["pistas_chars"] = llm.get("pistas_chars", 0) + int(d.get("chars") or 0)
                elif ev["kind"] == "escalate":  # la mezcla: pasó al modelo capaz
                    llm["escalada"] = {"modelo": d.get("model"), "por": d.get("why"), "paso": d.get("step")}
                elif ev["kind"] == "tool_closes":  # cerrada por el resultado de la herramienta, sin otra llamada
                    llm["cerrada_por_herramienta"] = True
        llm["coste_usd"] = round(llm["coste_usd"], 7)
        llm["motor_usage"] = dict(eng.usage)  # comprobación cruzada: lo que el motor sumó
        recs = [c for c in self.g.llamadas[n_llamadas_g:] if c.get("tarea") in ids]
        mas_lenta = max(recs, key=lambda c: c["t1"] - c["t0"], default=None)
        herr = {"total": len(recs), "fallidas": sum(1 for c in recs if not c.get("ok")),
                "bloqueadas": sum(1 for c in recs if c.get("bloqueada")),
                "emuladas": sum(1 for c in recs if c.get("emulada")),
                "capturas": sum(1 for c in recs if c["nombre"] == "ver_pantalla"),
                "ms": round(sum((c["t1"] - c["t0"]) * 1000 for c in recs)),
                "mas_lenta": {"nombre": mas_lenta["nombre"], "ms": round((mas_lenta["t1"] - mas_lenta["t0"]) * 1000)}
                if mas_lenta else None,
                "secuencia": [{"nombre": c["nombre"], "args": c["args"], "ok": c.get("ok"),
                               "ms": round((c["t1"] - c["t0"]) * 1000), "inicio_s": round(c["t0"] - t0, 3),
                               **({"bloqueada": c.get("motivo")} if c.get("bloqueada") else {}),
                               **({"emulada": True} if c.get("emulada") else {}),
                               "resultado": c.get("texto", "")[:240]} for c in recs]}
        respuestas = [x.result or "" for x in tareas if x is not None]
        historia = 0
        for x in tareas:
            us = [i for i, m in enumerate(x.messages or []) if m.get("role") == "user"
                  and str(m.get("content") or "").startswith(x.text)]
            historia = max(historia, (us[-1] - 1) if us else 0)
        tiempo = t_fin - t0
        primera = min((c["t0"] for c in recs), default=None)
        primer_token = min((x.t_first for x in tareas if x is not None and x.t_first), default=None)
        bloq = [(ms, donde) for fin, ms, donde in getattr(self, "bloqueos", []) if t0 <= fin <= t_fin + 0.3]
        r["interfaz"] = {"bloqueos": len(bloq), "max_ms": round(max((ms for ms, _d in bloq), default=0)),
                         "donde": sorted({d for _ms, d in bloq})[:5],
                         "latidos": getattr(getattr(self, "vigia", None), "beats", 0) - latidos0}  # el vigía vivo
        conc = {"total_s": round(tiempo, 3), "envio_s": envio_s, "aceptadas_ms": aceptadas_ms,
                "fin_s": [round((x.ended or t_fin) - t0, 3) if x is not None else None for x in tareas],
                "estados": [x.state if x is not None else "rechazada" for x in tareas],
                "manos": [eng.hands_stats(x.id) if x is not None and hasattr(eng, "hands_stats") else {}
                          for x in tareas],
                "manos_libres": eng.sched.hands.owner is None, **({"parada": parada} if parada else {})}
        if len(tareas) > 1 or parada:
            r["concurrencia"] = conc
        r.update(estado=estado, tiempo_s=round(tiempo, 3),
                 primera_accion_s=round(primera - t0, 3) if primera else None,
                 primer_token_s=round(primer_token - t0, 3) if primer_token else None,
                 resto_s=round(tiempo - llm["ms"] / 1000 - herr["ms"] / 1000, 3),
                 llm=llm, herramientas=herr, una_llamada=una, aprobaciones=len(aprobaciones),
                 respuesta=" ".join(x for x in respuestas if x).strip(), snapshot_chars=snap_chars,
                 historia_msgs=historia,
                 errores=[ln for ln in logs if "error" in ln.lower()][:5])

        # ---- verificación
        ctx = {"respuesta": r["respuesta"], "estado_app": self.e.estado_app(), "casa": self.e.casa,
               "enviados": list(self.e.enviados), "concurrencia": conc, "pedidos": pedidos}
        checks = t.get("verificar", [])
        kinds = {k for c in checks for k in c}
        if "memoria" in kinds:
            ctx["memorias"] = [m["text"] for m in store.query("SELECT text FROM memories WHERE active = 1")]
        if "navegador_activa" in kinds:
            ctx["navegador_titulo"] = self._titulo_navegador()
        if kinds & {"volumen", "silencio"}:
            v = self.g.orig("volumen", {"accion": "estado"})
            m = re.search(r"(\d+)%", v.get("text", ""))
            ctx["volumen"] = int(m.group(1)) if m else None
            ctx["silenciado"] = "silenciado" in v.get("text", "") if m else None
        if "portapapeles" in kinds:
            ctx["portapapeles"] = self._clip_texto()
        ok, det = verificar.comprobar(checks, ctx)
        r.update(exito=bool(ok and estado != "tiempo_agotado"), verificacion=det)
        return r

    # -------------------------------------------------------------- la corrida
    def todo(self) -> None:
        try:
            self.importar()
            lista = plan(cargar_tareas(), self.a.tareas, self.a.categoria, self.a.solo_reales)
            if self.a.max:
                lista = lista[:self.a.max]
            eng = ajustes_motor(self.a)
            quien = f"REAL ({eng['provider']}{' / ' + eng['model'] if eng.get('model') else ''})"
            print(f"Banco de Artemis · {'seco' if self.seco else quien} · {PLATAFORMA} · {len(lista)} tareas", flush=True)
            for t, prep in lista:
                t_ini = time.monotonic()
                try:
                    r = self.correr(t, prep)
                except Exception as exc:  # noqa: BLE001
                    r = self._vacio({"id": t["id"], "categoria": t["categoria"], "preparacion": prep,
                                     "pedidos": t.get("pedidos") or [t.get("pedido")]})
                    r.update(estado="error_banco", exito=False, error=f"{type(exc).__name__}: {exc}",
                             traza=traceback.format_exc()[-1500:])
                self.resultados.append(r)
                gastado = sum((x.get("llm") or {}).get("coste_usd") or 0 for x in self.resultados)
                if r.get("estado") == "omitida":
                    print(f"  - {t['id']:<22} omitida: {r['motivo']}", flush=True)
                else:
                    m = r["llm"]
                    print(f"  {'✓' if r.get('exito') else '✗'} {t['id']:<22} {r.get('tiempo_s') or 0:6.2f} s  "
                          f"llm {m['llamadas']}  in {m['entrada']:>6} (caché {m['cache']:>6}) out {m['salida']:>4}  "
                          f"herr {r['herramientas']['total']} (fall {r['herramientas']['fallidas']}, bloq "
                          f"{r['herramientas']['bloqueadas']})  [{time.monotonic() - t_ini:4.1f} s con montaje]"
                          + (f"  {r.get('error')}" if r.get("error") else ""), flush=True)
                    c = r.get("concurrencia")
                    if c:
                        holds = [m.get("max_hold_ms", 0) for m in c["manos"] if m]
                        print(f"      a la vez: aceptadas {c['aceptadas_ms']} ms · enviadas {c['envio_s']} s · "
                              f"terminadas {c['fin_s']} s · {c['estados']} · manos: sostenidas máx "
                              f"{max(holds, default=0)} ms, por tarea "
                              f"{[m.get('hold_ms', 0) for m in c['manos']]} ms, esperas "
                              f"{[m.get('wait_ms', 0) for m in c['manos']]} ms"
                              + (f" · «para» en {c['parada']['ms']} ms (manos libres: "
                                 f"{c['parada']['manos_libres']})" if c.get("parada") else ""), flush=True)
                    i = r.get("interfaz") or {}
                    if c:
                        print(f"      interfaz: {i.get('bloqueos', 0)} bloqueos > 100 ms en {i.get('latidos', 0)} "
                              "latidos del vigía", flush=True)
                    if i.get("bloqueos"):
                        print(f"      interfaz: {i['bloqueos']} bloqueos > 100 ms, máx {i['max_ms']} ms en "
                              f"{'; '.join(i['donde'])[:300]}", flush=True)
                    if not r.get("exito"):
                        for d in r.get("verificacion", []):
                            if d.startswith("✗"):
                                print(f"      {d}", flush=True)
                tope = getattr(self.a, "tope_usd", 0) or 0
                if tope and gastado >= tope and (t, prep) != lista[-1]:
                    print(f"Tope de gasto: {gastado:.4f} USD ≥ {tope} USD; no corro las tareas que faltan.", flush=True)
                    self.cortada = f"tope {tope} USD alcanzado ({gastado:.4f} USD)"
                    break
            self.escribir()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        finally:
            try:
                self.g.quitar()
            except Exception:  # noqa: BLE001
                pass
            self.terminado.set()

    def escribir(self) -> None:
        engine, desktop = self.engine, self.desktop
        ajustes = {"engine": ajustes_motor(self.a) if not self.seco else {"provider": "deepseek", "escalate": False}}
        motor = engine.Engine({}, ajustes, None, None)
        name, p, model, _k = motor.provider()
        esc = motor.escalation()
        specs = desktop.specs()
        run = {"fecha": time.strftime("%Y-%m-%d %H:%M"), "modo": "seco" if self.seco else "real", "plataforma": PLATAFORMA,
               "motor": {"proveedor": name, "modelo": model if not self.seco else f"{model} (simulado)",
                         "modo_aura": "auto",
                         **({"mezcla": {"proveedor": esc[0], "modelo": esc[2], "tras_pasos": esc[4]}} if esc else {})},
               **({"cortada": self.cortada} if getattr(self, "cortada", "") else {}),
               "prompt": {"herramientas": len(specs),
                          "chars_herramientas": sum(len(json.dumps(s, ensure_ascii=False, separators=(",", ":")))
                                                    for s in specs),
                          "nombres": [s["function"]["name"] for s in specs],
                          "chars_sistema": len(engine.system_prompt())},
               "guardia": {"capturas_permitidas": self.a.permitir_capturas},
               "tareas": self.resultados}
        run["resumen"] = informe.resumen(self.resultados)
        st = getattr(self, "store", None)
        ocultar = st.mask_codes if st is not None else (lambda x: x)  # a code read from the mail: «••••••»
        j, m = informe.escribir(ocultar(run), Path(self.a.salida))
        if self.seco and self.a.depurar:
            j.with_suffix(".cuerpos.json").write_text(json.dumps(ocultar(self.llm.cuerpos), ensure_ascii=False,
                                                                 indent=1), encoding="utf-8", newline="\n")
        if not self.seco and self.a.depurar:
            j.with_suffix(".sse.json").write_text(json.dumps(ocultar(getattr(self, "sse", [])), ensure_ascii=False,
                                                             indent=1), encoding="utf-8", newline="\n")
        s = run["resumen"]
        print(f"\nAciertos {s['aciertos']}/{s['tareas']} · mediana {s['tiempo_mediana_s']} s · tokens in "
              f"{s['tokens_entrada']} (caché {s['tokens_cache']}) out {s['tokens_salida']} · coste ≈ "
              f"{s['coste_usd']:.5f} USD · capturas {s['capturas']}\n{j}\n{m}", flush=True)
        self.archivo_json = j


def main() -> int:
    ap = argparse.ArgumentParser(description="Banco de pruebas de Artemis")
    modo = ap.add_mutually_exclusive_group()
    modo.add_argument("--seco", action="store_true", help="modelo de mentira con guion (por defecto)")
    modo.add_argument("--real", action="store_true", help="el modelo de verdad (cuesta: la clave sale del .env)")
    ap.add_argument("--proveedor", default="deepseek", help="real: proveedor de engine.PROVIDERS (deepseek, gemini...)")
    ap.add_argument("--modelo", default=None, help="real: modelo del proveedor (por defecto el suyo de serie)")
    ap.add_argument("--mezcla", default=None, help="real: proveedor:modelo al que escalar (\"no\" = sin mezcla; "
                    "por defecto la del motor)")
    ap.add_argument("--mezcla-pasos", type=int, default=0, help="real: escalar tras estos pasos del modelo rápido")
    ap.add_argument("--tope-usd", type=float, default=0.0, help="real: deja de correr tareas al llegar a este gasto")
    ap.add_argument("--tareas", type=lambda s: [x.strip() for x in s.split(",") if x.strip()], default=None)
    ap.add_argument("--categoria", default=None)
    ap.add_argument("--solo-reales", action="store_true", help="solo las tareas marcadas «real» (las representativas)")
    ap.add_argument("--max", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=120.0, help="segundos por tarea")
    ap.add_argument("--permitir-capturas", action="store_true", help="deja usar ver_pantalla (de pago) en ventanas propias")
    ap.add_argument("--salida", default=str(HERE / "resultados"))
    ap.add_argument("--conservar", action="store_true", help="no borrar la carpeta temporal al final")
    ap.add_argument("--lista", action="store_true")
    ap.add_argument("--depurar", action="store_true", help="seco: guarda lo que el motor mandó al modelo; real: las respuestas SSE crudas (.sse.json)")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass
    if a.lista:
        for t in cargar_tareas():
            print(f"{t['id']:<22} {t['categoria']:<30} {'/'.join(t.get('plataformas', []))[:13]:<13} "
                  f"{'real ' if t.get('real') else '     '}{' | '.join(t.get('pedidos') or [t['pedido']])}")
        return 0
    if a.real and a.permitir_capturas:
        print("Aviso: con --permitir-capturas ver_pantalla usa Gemini (de pago).")
    if not WINDOWS:
        d = os.environ.get("DISPLAY", "")
        if d in ("", ":0", ":0.0", ":1", ":1.0"):
            print("Linux: usa una pantalla virtual (DISPLAY=:93, ver aura/banco/linux.sh); nunca la del usuario.")
            return 2
    claves: dict[str, str] = {}
    if a.real:  # el motor (que se importa luego, ya aislado) toma solo las de su proveedor y su mezcla
        claves = claves_api(Path(os.environ.get("AURA_ENV_FILE") or ROOT / ".env"))
        if not claves:
            print("No hay ninguna *_API_KEY en .env: el modo real no puede correr.")
            return 2
    emb = modelo_embeddings_real()
    ent = entorno_mod.Entorno()
    if not a.conservar:
        import atexit
        atexit.register(borrar_al_salir, str(ent.raiz))
    os.environ.update(ent.variables())
    for k in [k for k in os.environ if k.endswith("_API_KEY")]:
        os.environ.pop(k)  # ni los procesos de prueba ni las herramientas ven claves; el motor recibe la suya aparte
    if emb:
        os.environ["AURA_EMBED_DIR"] = emb
    if not WINDOWS:
        os.environ["GDK_BACKEND"] = "x11"
        os.environ.pop("WAYLAND_DISPLAY", None)
    sys.path.insert(0, str(CODE))
    banco = Banco(a, ent, claves)
    try:
        import bucle
        if WINDOWS:
            try:
                from PySide6 import QtWidgets
                qapp = QtWidgets.QApplication(sys.argv[:1])
                qapp.setQuitOnLastWindowClosed(False)
                bucle.usar_qt()
                hilo = threading.Thread(target=lambda: (banco.todo(), bucle.post(qapp.quit)), daemon=True,
                                        name="banco")
                hilo.start()
                qapp.exec()
                hilo.join(5)
            except ImportError:
                banco.todo()
        else:
            import gi
            gi.require_version("Gtk", "3.0")
            from gi.repository import GLib, Gtk
            Gtk.init_check()
            bucle.usar_gtk()
            loop = GLib.MainLoop()
            hilo = threading.Thread(target=lambda: (banco.todo(), GLib.idle_add(loop.quit)), daemon=True, name="banco")
            hilo.start()
            loop.run()
            hilo.join(5)
    finally:
        ent.cerrar(borrar=not a.conservar)
        if a.conservar:
            print(f"Carpeta temporal conservada: {ent.raiz}")
    res = banco.resultados
    return 0 if res and all(r.get("exito") or r.get("estado") == "omitida" or r.get("preparacion") for r in res) else 1


if __name__ == "__main__":
    sys.exit(main())
