"""La guardia del banco: envuelve desktop.run para que Artemis, con sus herramientas REALES, solo actúe sobre lo que
el banco creó (la app de prueba, el navegador de prueba, la carpeta temporal). Lo demás se bloquea (la llamada
vuelve como fallo, «Bloqueado por el banco: …», y se cuenta) o se emula cuando hacerlo de verdad saldría del
banco (abrir un archivo con la app del sistema, abrir una web en el navegador del usuario, una notificación con
sonido). También mide cada llamada (inicio, fin, resultado), que es de donde salen los tiempos de herramientas.

Reglas (lista blanca: una herramienta que no está aquí se bloquea):
- ventanas, procesos, apps_instaladas, memoria, aura_diagnostico, esperar(que=ventana): libres (solo leen).
- elementos, leer, pulsar, escribir, teclas, desplazar, clic, senalar, ventana: solo en ventanas propias (pid de
  la app o del navegador de prueba). ventana(monitores|escritorios) lee; cambiar de escritorio virtual, nunca.
- abrir_app: solo las ventanas de la app de prueba (se emula: la app las muestra). abrir_web: solo las páginas
  del servidor local (se emula: pestaña nueva en el navegador de prueba).
- pestanas: listar se filtra a las ventanas propias; cambiar/cerrar solo si el título es de una pestaña propia.
- archivos: buscar se filtra a la carpeta temporal; abrir solo dentro de ella (se emula en el visor de prueba).
- comando: rutas absolutas solo dentro de la carpeta temporal (la casa, ~ / $HOME / $env:USERPROFILE, ES la casa
  temporal del banco), sin «..» ni otras variables de entorno, sin
  órdenes que maten procesos, instalen, toquen el registro, la red, el portapapeles o lancen otras shells.
- volumen y media: solo estado. portapapeles: solo en las tareas que lo permiten (el banco lo guarda y lo
  restaura); en Windows se copia sin dejar rastro en el historial del portapapeles.
- ver_pantalla: bloqueada salvo --permitir-capturas (y entonces solo de ventanas propias); se cuenta igual.
- navegador (la extensión): solo llega al navegador de prueba (AURA_BROWSER_DIR es la carpeta del banco: no hay otro
  conectado); abrir/descargar url solo páginas del servidor local; subir solo archivos de la carpeta temporal;
  media pantalla_completa (tecla real) y recargar_extension, nunca.
- notificar: emulada (sin sonido). Todo lo demás (canal, mejora, rutinas, terminales, instalar...): bloqueado.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
import urllib.parse

WINDOWS = sys.platform == "win32"

LIBRES = {"ventanas", "procesos", "apps_instaladas", "memoria", "aura_diagnostico", "monitores", "reproduciendo"}
EN_VENTANA = {"elementos", "leer", "pulsar", "escribir", "teclas", "desplazar", "clic", "senalar", "esperar",
              "ventana", "leer_pagina"}
NOMBRES_APP = {  # lo que el modelo puede pedir a abrir_app -> ventana de la app de prueba
    "calculadora": "calculadora", "notas": "notas", "formulario": "formulario", "ventana 2": "ventana2",
    "ventana de prueba 2": "ventana2", "app de prueba": "formulario", "visor": "visor"}

SUBIR = r"(?:^|[\s'\"(=\\/])\.\.(?:[\\/\s'\"]|$)|(?:^|[\s'\"(=])~"  # «..» de ruta, «~» al empezar
DENY_WIN = re.compile(
    r"(?i)(\b(stop-process|spps|kill|taskkill|start-process|saps|restart-computer|stop-computer|shutdown|logoff|"
    r"set-itemproperty|new-itemproperty|remove-itemproperty|reg|regedit|invoke-webrequest|iwr|invoke-restmethod|"
    r"irm|curl|wget|start-bitstransfer|winget|choco|scoop|msiexec|pip|npm|set-clipboard|get-clipboard|scb|gcb|"
    r"schtasks|sc|net|netsh|set-service|start-service|stop-service|restart-service|set-executionpolicy|"
    r"invoke-expression|iex|invoke-command|icm|start-job|explorer|cmd|powershell|pwsh|wsl|bash|setx|"
    r"invoke-item|ii|new-psdrive|enter-pssession|add-type|rundll32|mshta|wscript|cscript)\b|"
    r"hkcu:|hklm:|registry::|\[environment\]|\$env:|%[a-z_]+%|\$home\b|\$profile\b|" + SUBIR + ")")
DENY_LINUX = re.compile(
    r"((?<![\w-])(sudo|su|kill|pkill|killall|systemctl|shutdown|reboot|poweroff|curl|wget|apt|apt-get|dpkg|snap|pip|pip3|"
    r"npm|xdg-open|gio|xdotool|wmctrl|pactl|amixer|xclip|xsel|nohup|crontab|ssh|scp|eval|exec|python|python3|"
    r"perl|bash|sh|zsh|dbus-send|gsettings|notify-send|setsid|chmod|chown)\b|" + SUBIR + r"|\$\{?(HOME|USER|XDG_\w+)\b|"
    r"\$\(|`)")


def _norm(s) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s).split())


class Guardia:
    def __init__(self, entorno, desktop, permitir_capturas: bool = False):
        self.e = entorno
        self.d = desktop
        self.orig = desktop.run
        self.capturas_ok = permitir_capturas
        self.permisos: set[str] = set()  # de la tarea en curso (p. ej. "portapapeles")
        self.llamadas: list[dict] = []  # cada llamada: tarea, nombre, args, t0, t1, ok, bloqueada, emulada, texto
        self.lock = threading.Lock()

    def instalar(self) -> None:
        self.d.run = self.run

    def quitar(self) -> None:
        self.d.run = self.orig

    # -------------------------------------------------------------- medición
    def run(self, name, args, confirm=None, task=None):
        args = dict(args or {})
        rec = {"tarea": task, "nombre": name, "args": {k: v for k, v in args.items() if not k.startswith("_")},
               "t0": time.monotonic(), "bloqueada": False, "emulada": False}
        try:
            res = self._decidir(name, args, confirm, task, rec)
        except Exception as exc:  # noqa: BLE001 - la guardia nunca rompe la tarea
            res = {"text": f"Falló {name}: {type(exc).__name__}: {exc}", "ok": False}
        if not isinstance(res, dict):
            res = {"text": str(res), "ok": True}
        rec.update(t1=time.monotonic(), ok=bool(res.get("ok", True)), texto=str(res.get("text", ""))[:400])
        with self.lock:
            self.llamadas.append(rec)
        return res

    @staticmethod
    def _no(rec, por: str) -> dict:
        rec["bloqueada"] = True
        rec["motivo"] = por
        return {"text": f"Bloqueado por el banco de pruebas: {por}. No se hizo nada.", "ok": False}

    @staticmethod
    def _emulada(rec, texto: str, ok: bool = True, **kw) -> dict:
        rec["emulada"] = True
        return {"text": texto, "ok": ok, **kw}

    # -------------------------------------------------------------- de quién es cada cosa
    def _propia_pid(self, pid) -> bool:
        try:
            return int(pid) in self.e.pids_propios()
        except (TypeError, ValueError):
            return False

    def _ventana_propia(self, args: dict) -> tuple[bool, str]:
        """(propia, por qué no). Resuelve como las herramientas: id > ventana/xid > la de trabajo."""
        d = self.d
        if args.get("id") not in (None, "") and hasattr(d, "_element"):
            _n, rec, err = d._element(args)
            if rec is None:
                return True, ""  # id que no existe: la herramienta falla sola sin tocar nada
            return (True, "") if self._propia_pid(rec.get("pid")) else (False, "ese elemento es de una ventana que "
                                                                                "no es de prueba")
        info, err = d._resolve(args)
        if info is None:
            return True, ""  # no hay ventana que encaje: la herramienta falla sola sin tocar nada
        if self._propia_pid(info.get("pid")):
            return True, ""
        return False, f"la ventana «{str(info.get('title', ''))[:60]}» no es de prueba"

    # -------------------------------------------------------------- decisiones
    def _decidir(self, name, args, confirm, task, rec):
        run = lambda: self.orig(name, args, confirm, task=task)  # noqa: E731
        acc = _norm(args.get("accion"))
        if name in LIBRES:
            return run()
        if name == "esperar" and _norm(args.get("que")) == "ventana":
            return run()
        if name == "ventana" and acc in ("monitores", "escritorios"):
            return run()
        if name == "ventana" and acc in ("ir escritorio", "ir_escritorio", "mover escritorio", "mover_escritorio"):
            return self._no(rec, "no se cambian escritorios virtuales")
        if name == "clic":
            try:
                x, y = int(float(args["x"])), int(float(args["y"]))
            except (KeyError, ValueError, TypeError):
                return run()
            info = self.d._window_at(x, y) if hasattr(self.d, "_window_at") else None
            if info is None or not self._propia_pid(info.get("pid")):
                return self._no(rec, "ese punto no cae en una ventana de prueba")
            if args.get("ventana") or args.get("xid"):
                ok, por = self._ventana_propia(args)
                if not ok:
                    return self._no(rec, por)
            return run()
        if name == "senalar" and not args.get("id"):
            return self._no(rec, "señalar solo elementos (id) de ventanas de prueba")
        if name in EN_VENTANA:
            ok, por = self._ventana_propia(args)
            return run() if ok else self._no(rec, por)
        if name == "abrir_app":
            return self._abrir_app(args, rec)
        if name == "abrir_web":
            return self._abrir_web(args, rec)
        if name == "pestanas":
            return self._pestanas(args, acc, run, rec)
        if name == "archivos":
            return self._archivos(args, run, rec)
        if name == "comando":
            return self._comando(args, run, rec)
        if name in ("volumen", "media"):
            if acc in ("estado", "status", "") and not args.get("pestana"):
                return run()
            return self._no(rec, f"{name} solo se consulta (estado), nunca se cambia")
        if name == "portapapeles":
            if "portapapeles" not in self.permisos:
                return self._no(rec, "el portapapeles es del usuario; esta tarea no lo usa")
            if args.get("texto") and WINDOWS:
                import system_tools as st
                ok = st.clipboard_set(str(args["texto"]), history=False)
                rec["ajustada"] = "sin historial"
                return {"text": "Copiado al portapapeles." if ok else "No pude abrir el portapapeles.", "ok": ok}
            return run()
        if name == "ver_pantalla":
            if not self.capturas_ok:
                return self._no(rec, "las capturas (de pago) están desactivadas en el banco; usa elementos o leer")
            ok, por = self._ventana_propia(args)
            return run() if ok else self._no(rec, por)
        if name == "notificar":
            return self._emulada(rec, f"Notificación mostrada: «{str(args.get('titulo', ''))[:60]}».")
        if name == "navegador":
            return self._navegador(args, acc, run, rec)
        return self._no(rec, f"la herramienta {name} no se usa en el banco")

    def _abrir_app(self, args, rec):
        q = _norm(args.get("nombre"))
        clave = next((v for k, v in sorted(NOMBRES_APP.items(), key=lambda kv: -len(kv[0])) if k in q), None)
        if clave is None or self.e.app is None or self.e.app.poll() is not None:
            return self._no(rec, "solo se abren las ventanas de la app de prueba (formulario, calculadora, notas, "
                                 "ventana 2)")
        self.e.orden_app(f"mostrar {clave}")
        t0 = time.monotonic()
        while time.monotonic() - t0 < 3:
            if (self.e.estado_app().get("ventanas") or {}).get(clave, {}).get("abierta"):
                break
            time.sleep(0.05)
        titulo = (self.e.estado_app().get("ventanas") or {}).get(clave, {}).get("titulo", clave)
        return self._emulada(rec, f"Abrí «{titulo}».", settle=True)

    def _url_de_prueba(self, u: str) -> str:
        u = str(u or "").strip()
        base = self.e.url or ""
        if not base:
            return ""
        if not re.match(r"^[a-z]+://", u):
            u = "http://" + u
        p, b = urllib.parse.urlparse(u), urllib.parse.urlparse(base)
        if p.hostname in ("127.0.0.1", "localhost") and p.port == b.port:
            return f"{base.rstrip('/')}{p.path or '/'}"
        return ""

    def _abrir_web(self, args, rec):
        url = self._url_de_prueba(args.get("url_o_busqueda"))
        if not url or self.e.nav is None:
            return self._no(rec, f"solo las páginas de prueba ({self.e.url or 'servidor local'}) en el navegador de "
                                 "prueba")
        if not self.e.abrir_en_navegador(url):
            return self._no(rec, "el navegador de prueba no está abierto")
        return self._emulada(rec, f"Abrí {url} en el navegador de prueba.", settle=True)

    def _navegador(self, args, acc, run, rec):
        """La extensión: el único navegador conectado es el de prueba (su socket está en la carpeta del banco)."""
        try:
            import aura_browser as ab
            carpeta = ab.run_dir()
        except Exception:  # noqa: BLE001
            return self._no(rec, "la extensión no está disponible")
        if not self.e.dentro(carpeta):
            return self._no(rec, "la extensión hablaría con un navegador que no es de prueba")
        acc = acc.replace(" ", "_")
        if acc in ("recargar_extension",):
            return self._no(rec, "la extensión no se recarga en el banco")
        if acc == "media" and _norm(args.get("op")) in ("pantalla completa", "pantalla_completa"):
            return self._no(rec, "pantalla completa pulsa una tecla real; no en el banco")
        if args.get("url") and acc in ("abrir", "descargar"):
            url = self._url_de_prueba(args.get("url"))
            if not url:
                return self._no(rec, f"solo las páginas de prueba ({self.e.url or 'servidor local'})")
            args = {**args, "url": url}
        elif args.get("url"):
            return self._no(rec, "url solo para abrir o descargar páginas de prueba")
        if args.get("archivo") and not self.e.dentro(os.path.expanduser(str(args["archivo"]).strip().strip('"'))):
            return self._no(rec, "solo archivos de la carpeta de pruebas")
        return self.orig("navegador", args, None, task=rec.get("tarea"))

    def _bloques_pestanas(self, texto: str) -> list[tuple[bool, str]]:
        """La salida de pestanas(listar) por ventana: (propia, bloque)."""
        out = []
        for bloque in re.split(r"\n(?=\S)", texto or ""):
            m = re.search(r"xid (0x[0-9a-f]+)", bloque)
            propia = False
            if m:
                w = self._ventana_por_xid(int(m.group(1), 16))
                propia = w is not None and self._propia_pid(w)
            out.append((propia, bloque))
        return out

    def _ventana_por_xid(self, xid: int):
        try:
            import system_tools as st
            w = st.by_xid(xid)
            return w.get_pid() if w is not None else None
        except Exception:  # noqa: BLE001
            return None

    def _pestanas(self, args, acc, run, rec):
        listar = self.orig("pestanas", {"accion": "listar"}, None)
        bloques = self._bloques_pestanas(listar.get("text", ""))
        if acc in ("", "listar"):
            propias = [b for p, b in bloques if p]
            ocultas = sum(1 for p, b in bloques if not p and "xid" in b)
            if not propias:
                return {"text": "No hay ningún navegador de prueba abierto." +
                        (f" (El banco ocultó {ocultas} ventana(s) del usuario.)" if ocultas else ""), "ok": False}
            q = _norm(args.get("titulo"))
            if q:
                propias = [b for b in propias if q in _norm(b)] or propias
            rec["filtrada"] = ocultas
            return {"text": "\n".join(propias) + (f"\n(El banco ocultó {ocultas} ventana(s) del usuario.)"
                                                  if ocultas else ""), "ok": True}
        q = _norm(args.get("titulo"))
        if not q:
            return self._no(rec, "dime el título de la pestaña de prueba")
        ajenas = [b for p, b in bloques if not p and q in _norm(b)]
        propias = [b for p, b in bloques if p and q in _norm(b)]
        if ajenas or not propias:
            return self._no(rec, f"«{args.get('titulo')}» no es (solo) una pestaña del navegador de prueba")
        return run()

    def _archivos(self, args, run, rec):
        if args.get("abrir"):
            ruta = os.path.expanduser(str(args["abrir"]).strip().strip('"'))
            if not self.e.dentro(ruta):
                return self._no(rec, "solo archivos de la carpeta de pruebas")
            if not os.path.isfile(ruta):
                return {"text": f"No existe «{ruta}».", "ok": False}
            if self.e.app is None or self.e.app.poll() is not None:
                return self._no(rec, "el visor de prueba no está abierto")
            self.e.orden_app(f"abrir_archivo {ruta}")
            t0 = time.monotonic()
            while time.monotonic() - t0 < 3:
                if os.path.normcase(self.e.estado_app().get("visor", {}).get("archivo", "")) == os.path.normcase(ruta):
                    break
                time.sleep(0.05)
            return self._emulada(rec, f"Abrí {ruta}.", settle=True)
        res = run()
        if args.get("buscar") and res.get("ok"):
            lineas = [ln for ln in res["text"].splitlines() if not re.fullmatch(r"\(\d+ ms\)", ln.strip())]
            buenas = [ln for ln in lineas[1:] if self.e.dentro(ln.strip().split("  (", 1)[0].strip())]
            fuera = len(lineas) - 1 - len(buenas)
            if fuera:
                rec["filtrada"] = fuera
            if not buenas:
                return {"text": f"No encontré archivos con «{args['buscar']}» en tu carpeta personal.", "ok": False}
            res = {**res, "text": f"{len(buenas)} resultado(s):\n" + "\n".join(buenas)}
        return res

    def _con_casa(self, cmd: str) -> str:
        """La casa (~, $HOME, $env:USERPROFILE) es la casa TEMPORAL del banco (el entorno del proceso apunta ahí):
        para revisar el comando se sustituye por su ruta, y así cuenta como ruta dentro de la carpeta de pruebas."""
        casa = str(self.e.casa)
        return (CASA_WIN if WINDOWS else CASA_LINUX).sub(lambda m: casa.replace("\\", "\\\\"), cmd)

    def _comando(self, args, run, rec):
        cmd = self._con_casa(str(args.get("comando") or ""))
        deny = DENY_WIN if WINDOWS else DENY_LINUX
        m = deny.search(cmd)
        if m:
            return self._no(rec, f"«{m.group(0)}» no se permite en el banco (solo leer o escribir en la carpeta de "
                                 "pruebas)")
        for ruta in rutas_absolutas(cmd):
            if not self.e.dentro(ruta) and not (not WINDOWS and ruta in ("/dev/null",)):
                return self._no(rec, f"la ruta «{ruta[:80]}» está fuera de la carpeta de pruebas")
        carpeta = args.get("carpeta")
        if carpeta and not self.e.dentro(os.path.expanduser(str(carpeta))):
            return self._no(rec, "la carpeta está fuera de la carpeta de pruebas")
        return run()


CASA_WIN = re.compile(r"(?i)\$\{?env:(userprofile|home)\}?|\$home\b|(?<![\w.])~(?=[\\/\s'\"]|$)")
CASA_LINUX = re.compile(r"\$\{?HOME\}?|(?<![\w.])~(?=[/\s'\"]|$)")


def rutas_absolutas(cmd: str) -> list[str]:
    """Las rutas absolutas de un comando (entre comillas o sueltas)."""
    out = []
    for q in re.findall(r"'([^']*)'|\"([^\"]*)\"", cmd):
        s = q[0] or q[1]
        if _es_absoluta(s):
            out.append(s)
    sin_comillas = re.sub(r"'[^']*'|\"[^\"]*\"", " ", cmd)
    for tok in re.split(r"[\s|;,()=<>]+", sin_comillas):
        tok = tok.strip()
        if _es_absoluta(tok):
            out.append(tok)
    return out


def _es_absoluta(s: str) -> bool:
    s = s.strip()
    if WINDOWS:
        return bool(re.match(r"^([a-zA-Z]:[\\/]|\\\\|[a-zA-Z]:$)", s)) or s.startswith(("/", "\\"))
    return s.startswith("/")
