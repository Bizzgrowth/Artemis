"""Aura hands coding work to the user's MEMBERSHIP agent CLIs (Claude Code, Grok CLI, Antigravity CLI `agy`), never
to paid API keys: improvements of her own code (mejora) and any other coding / research job (encargo). Controlled:
every step of the sub-agent is an event (store + on_event); Aura's own files are versioned in the database before it
starts, and a change that does not compile (or fails its tests) is undone.

    mejoras.providers()            agent CLIs, by priority: memberships first, local models last (no secrets)
    mejoras.usage(probe=False)     what is knowable about each membership ("texto": one line each)
    mejoras.choose_provider()      the membership with most headroom (recorded in the store)
    mejoras.catalog()              models per CLI with context window / strengths (discovered daily + defaults)
    mejoras.plan_delegation(text, kind) -> {provider, model, effort, max_turns, mode, reason, chain}
    mejoras.budget_ok(auto=False, provider=None)  (ok, reason)
    mejoras.start(brief, reason, on_event=None, tests=None, provider=None, kind=None) -> id   (mejora, background)
    mejoras.delegate(pedido, carpeta=None, tipo=None, on_event=None) -> id                    (encargo, background)
    mejoras.status(id), cancel(id), revert(id), list(), active_rows(), recover(), self_locate()
    mejoras.should_improve() / decide(mode)   (cheap: SQL over the store)
    mejoras.TOOLS                  "mejora", "encargo", "uso_membresia" (self_tools.TOOLS format)

on_event(kind, data): kinds started, thinking, tool, file_edited, tool_error, usage, fallback, checking, finished,
failed, reverted, cancelled. data always has "id", "job" (mejora|encargo), "tag" (m3|e4), "provider" and "text"
(one short Spanish line, fit for the HUD or for speech); "finished"/"failed" carry "result" (the agent's summary).
Called from a background thread: the GUI must hop to GTK itself (GLib.idle_add).

Every CLI runs under `nice -n 10` in its own process group, with every paid key (ANTHROPIC_, OPENAI_, XAI_, GEMINI_,
GOOGLE_API...) removed from its environment; a run whose init says it would use an API key is stopped at once.
    claude -p <brief> --output-format stream-json --verbose --dangerously-skip-permissions | --permission-mode plan
           --safe-mode --strict-mcp-config (cut each turn from ~48k to ~18k tokens, measured) [--model --effort]
    grok -p <brief> --output-format stream-json --cwd <dir> --no-memory --always-approve | --permission-mode plan
    agy -p <brief> --output-format stream-json --no-server --mode auto --dangerously-skip-permissions | --mode plan
Windows: no `nice`, no process groups by signal: the CLI starts suspended inside a kill-on-close Job Object
(BELOW_NORMAL priority, no console window, its own process group) and is resumed; cancel / timeout =
TerminateJobObject (the CLI and everything it started); whatever it leaves running when it ends is stopped too, and
the whole job dies with Aura. A .cmd shim (npm) is resolved to node + its script: cmd.exe would re-parse the brief.
The edit lock checks a pid with OpenProcess (os.kill(pid, 0) would terminate it on Windows).
"""

from __future__ import annotations

import builtins
import hashlib
import json
import os
import re
import shutil
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

import rutas  # noqa: E402

import store

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import proc_win
# Windows: helper commands open no console window and speak UTF-8 (the default would be the ANSI code page)
_QUIET = {"encoding": "utf-8", "errors": "replace", "creationflags": proc_win.CREATE_NO_WINDOW} if WINDOWS else {}

CODE = Path(__file__).resolve().parent  # aura
ROOT = CODE.parent
PATTERNS = ("*.py", "*.md", "*.sh")
SYS_PY = rutas.SYS_PY
CLAUDE_BIN = os.environ.get("AURA_CLAUDE_BIN") or "claude"
GROK_BIN = os.environ.get("AURA_GROK_BIN") or "grok"
AGY_BIN = os.environ.get("AURA_AGY_BIN") or "agy"
# Memberships first (by headroom), local models last ("they usually don't work"). RUNNERS = can run an improvement.
ORDER = ("claude", "grok", "agy", "codex", "gemini", "opencode", "ollama")
LABEL = {"claude": "Claude Code", "grok": "Grok CLI", "agy": "Antigravity CLI", "codex": "Codex CLI", "gemini": "Gemini CLI",
         "opencode": "opencode", "ollama": "ollama", "grok_bot": "Grok Bot"}
SETTINGS: dict = {
    "model": None,  # None = the user's default model in Claude Code
    "lean": True,  # --safe-mode --strict-mcp-config
    "max_seven_day": 0.97,  # refuse above this weekly utilisation (a request from the user)
    "auto_max_seven_day": 0.85,  # Aura on her own: leave the user's last 15 % alone
    "max_five_hour": 0.95,
    "timeout_min": 45,
    "revert_on_test_fail": True,
    "cooldown_min": 30,  # should_improve() stays quiet this long after an improvement
    "order": ORDER,  # provider priority (ties); headroom decides first
    "unknown_headroom": 0.5,  # a membership whose usage is not visible (Grok) counts as half full
    "min_headroom": 0.03,  # below this a provider is skipped (user request)
    "auto_min_headroom": 0.15,  # ... (Aura on her own)
    "limit_backoff_h": 5,  # a provider that said "limit reached" is skipped this long (if it gave no reset time)
    "avoid_below_headroom": 0.10,  # a membership this close to its limit is used only if no other has margin
    "w_headroom": 0.25,  # weight of the membership margin against the model's fit for the job
    "catalog_ttl_h": 24,  # models listed by the CLIs: asked again once a day
    "brief_ctx_share": 0.05,  # a brief may take this share of a known context window ...
    "brief_tokens_max": 24000,  # ... at most this
    "brief_tokens_unknown": 6000,  # unknown context window: conservative
    "max_jobs": 2,  # mejoras + encargos running at once (only one may touch Aura's code)
    "work_dir": "~/.local/share/aura/encargos",  # default folder of an encargo (one subfolder each)
    "lock_ttl_min": 30,  # edit lock of Aura's code: expires unless refreshed (it is, every minute, while a job runs)
    "lock_wait_min": 120,  # a mejora waits this long for another writer to finish, then gives up
    "lock_poll_s": 3,
}
HOOKS: dict = {"on_event": None}  # the GUI sets a default on_event(id, kind, data) for tool-started runs
PAID_ENV = re.compile(r"(?i)(API_KEY|_TOKEN|SECRET|PASSWORD|^ANTHROPIC_|^OPENAI_|^GEMINI_|^GOOGLE_API|^DEEPSEEK|"
                      r"^OPENROUTER|^XAI_|^GROK_API|^CLAUDECODE$|^CLAUDE_CODE_|^CLAUDE_PID$|^CLAUDE_EFFORT$|^AWS_|^AZURE_|"
                      r"^VERTEX)")
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
LOG = lambda *a: print("[mejoras]", *a, file=sys.stderr)  # noqa: E731


def _now() -> float:
    return time.time()


def clean_env() -> dict:
    """The environment for a membership-only sub-agent: no paid keys, no nested-session markers."""
    env = {k: v for k, v in os.environ.items() if not PAID_ENV.search(k)}
    env["NO_COLOR"] = "1"
    return env


# ------------------------------------------------------------------ providers and membership usage

_cache: dict = {}


def _cached(key: str, ttl: float, fn):
    hit = _cache.get(key)
    if hit and _now() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (_now(), val)
    return val


def _run(cmd: list[str], timeout: float = 8.0, cwd=None) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=clean_env(),
                           stdin=subprocess.DEVNULL, cwd=cwd, **_QUIET)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, str(exc)


def _exe(name: str, *extra: str) -> str | None:
    if WINDOWS:
        return _exe_win(name, *extra)
    if os.sep in name:  # an explicit path (AURA_*_BIN): that one or none
        return name if os.path.isfile(name) and os.access(name, os.X_OK) else None
    p = shutil.which(name)
    if p:
        return p
    for c in extra:
        c = os.path.expanduser(c)
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def _exe_win(name: str, *extra: str) -> str | None:
    """Windows: claude.exe / claude.cmd / grok.exe / agy.exe on PATH (PATHEXT), else where their installers put
    them under %USERPROFILE% / %APPDATA% / %LOCALAPPDATA%."""
    exts = [""] + [e.lower() for e in (os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD").split(";") if e]
    if "/" in name or "\\" in name:  # an explicit path (AURA_*_BIN): that one or none
        return next((name + e for e in exts if os.path.isfile(name + e)), None)
    p = shutil.which(name)
    if p:
        return p
    home, appdata = Path.home(), os.environ.get("APPDATA") or ""
    local = os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
    dirs = [os.path.dirname(os.path.expanduser(c)) for c in extra] + [
        str(home / ".local" / "bin"), str(home / f".{name}" / "bin"), os.path.join(appdata, "npm"),
        str(home / ".bun" / "bin"), os.path.join(local, "Programs", name), os.path.join(local, "Programs", name, "bin")]
    for d in dirs:
        for e in exts[1:]:
            c = os.path.join(d, name + e)
            if d and os.path.isfile(c):
                return c
    return None


def _argv0(exe: str) -> list[str]:
    """How to start `exe` with an arbitrary brief as an argument. Linux: as is. Windows: a .cmd/.bat shim would hand
    the arguments to cmd.exe, which re-parses & | % ^ and quotes in them: the node script an npm shim wraps is run
    with node directly; any other shim is refused."""
    if not WINDOWS or not exe.lower().endswith((".cmd", ".bat")):
        return [exe]
    try:
        txt = Path(exe).read_text(encoding="utf-8", errors="replace")
    except OSError:
        txt = ""
    m = re.search(r'"%~?dp0%?\\([^"\r\n]+?\.(?:js|mjs|cjs))"', txt)
    if m:
        base = Path(exe).parent
        node = base / "node.exe" if (base / "node.exe").is_file() else shutil.which("node")
        if node:
            return [str(node), str(base / m.group(1))]
    raise RuntimeError(f"no sé lanzar {Path(exe).name} sin pasar por cmd.exe (rompería el encargo)")


def _claude_info() -> dict:
    exe = _exe(CLAUDE_BIN, "~/.local/bin/claude")
    info = {"installed": bool(exe), "kind": "membership", "headless": True,
            "api_key_env": bool(os.environ.get("ANTHROPIC_API_KEY"))}
    if not exe:
        return {**info, "usable": False}
    rc, out = _run([exe, "--version"], 15)
    m = re.search(r"\d+\.\d+\.\d+", out)
    info["version"] = m.group() if rc == 0 and m else None
    rc, out = _run([exe, "auth", "status"], 20)
    try:
        st = json.loads(out[out.index("{"):out.rindex("}") + 1])
    except ValueError:
        st = {}
    # only non-secret, non-personal fields
    info.update({"logged_in": bool(st.get("loggedIn")), "auth": st.get("authMethod"),
                 "subscription": st.get("subscriptionType"), "plan": st.get("planTier"),
                 "provider": st.get("apiProvider")})
    if not st:  # older CLI: presence of the OAuth login (subscription type only; tokens are never read out)
        cred = Path.home() / ".claude" / ".credentials.json"
        try:
            o = json.loads(cred.read_text()).get("claudeAiOauth") or {}
            info.update({"logged_in": bool(o.get("accessToken")), "auth": "claude.ai",
                         "subscription": o.get("subscriptionType"), "plan": o.get("rateLimitTier")})
        except (OSError, ValueError):
            pass
    info["usable"] = bool(info.get("logged_in") and info.get("auth") == "claude.ai" and info.get("subscription"))
    return info


def _grok_info() -> dict:
    """Grok CLI logged in with the user's xAI/Grok membership. Login = ~/.grok/auth.json exists (never read)."""
    exe = _exe(GROK_BIN, "~/.local/bin/grok")
    info = {"installed": bool(exe), "kind": "membership", "headless": True,
            "api_key_env": bool(os.environ.get("XAI_API_KEY"))}
    if not exe:
        return {**info, "usable": False}
    rc, out = _run([exe, "--version"], 15)
    m = re.search(r"\d+\.\d+\.\d+", out)
    info["version"] = m.group() if rc == 0 and m else None
    auth = Path.home() / ".grok" / "auth.json"
    try:
        info["logged_in"] = auth.is_file() and auth.stat().st_size > 20
    except OSError:
        info["logged_in"] = False
    info["auth"] = "login" if info["logged_in"] else None
    info["usable"] = bool(info["logged_in"])
    return info


def _agy_usage_read() -> dict | None:
    """`agy usage --json`: weekly quota left per model group (a status command; no secrets). None if unavailable."""
    exe = _exe(AGY_BIN, "~/.local/bin/agy")
    if not exe:
        return None
    rc, out = _run([exe, "usage", "--json"], 20)
    try:
        d = json.loads(out[out.index("{"):out.rindex("}") + 1])
    except ValueError:
        return None
    if str(d.get("status") or "").upper() != "SUCCESS":
        return None
    buckets = []
    for g in ((d.get("command") or {}).get("data") or {}).get("groups") or []:
        for b in g.get("buckets") or []:
            if b.get("remaining_fraction") is not None:
                buckets.append({"group": g.get("name"), "name": b.get("name"), "window": b.get("window"),
                                "remaining": float(b["remaining_fraction"]), "reset": b.get("reset_time")})
    val = {"seen_at": _now(), "buckets": buckets}
    store.kv_set("agy_usage", val)
    return val


def _agy_info() -> dict:
    """Antigravity CLI (agy) with the user's Google membership. Logged in = `agy usage` answers (no secrets read)."""
    exe = _exe(AGY_BIN, "~/.local/bin/agy")
    info = {"installed": bool(exe), "kind": "membership", "headless": True,
            "api_key_env": bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))}
    if not exe:
        return {**info, "usable": False}
    rc, out = _run([exe, "--version"], 15)
    m = re.search(r"\d+\.\d+\.\d+", out)
    info["version"] = m.group() if rc == 0 and m else None
    u = _cached("agy_usage", 600, _agy_usage_read)
    info["logged_in"] = u is not None
    info["auth"] = "login" if u is not None else None
    info["usable"] = u is not None
    return info


def _detect_only(exe_name: str, login_file: str, note: str) -> dict:
    exe = _exe(exe_name)
    if not exe:
        return {"installed": False, "kind": "membership", "headless": False, "usable": False}
    rc, out = _run([exe, "--version"], 10)
    m = re.search(r"\d+\.\d+\.\d+", out)
    logged = (Path.home() / login_file).is_file()
    return {"installed": True, "kind": "membership", "headless": False, "version": m.group() if m else None,
            "logged_in": logged, "usable": False, "note": note}


def _opencode_info() -> dict:
    exe = _exe("opencode", "~/.opencode/bin/opencode")
    if not exe:
        return {"installed": False, "kind": "membership", "headless": False, "usable": False}
    rc, out = _run([exe, "--version"], 8)
    m = re.search(r"\d+\.\d+\.\d+", out)
    rc, out = _run([exe, "auth", "list"], 15)
    out = store.redact(out)
    names = []
    if rc == 0 and "no authenticated" not in out.lower():
        for ln in out.splitlines():
            m2 = re.match(r"^\W*([A-Za-z][\w .-]{1,40}?)\s+(?:\(|oauth|api|wellknown|$)", ln.strip(), re.I)
            if m2:
                names.append(m2.group(1).strip())
    return {"installed": True, "kind": "membership", "headless": False, "version": m.group() if m else None,
            "logged_in": bool(names), "integrations": names[:10], "usable": False,
            "note": "sin cuenta conectada" if not names else "falta integrarlo como agente de mejoras"}


def _ollama_info() -> dict:
    exe = _exe("ollama", "~/.local/bin/ollama")
    if not exe:
        return {"installed": False, "kind": "local", "headless": False, "usable": False}
    models = []
    base = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama/models") / "manifests"
    for p in base.glob("*/*/*/*"):
        if p.is_file():
            models.append(f"{p.parent.name}:{p.name}")
    running = False
    try:
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=0.4) as r:
            running = r.status == 200
    except OSError:
        pass
    # local models: free but weak at editing code, so never used for self-improvement (last in the list)
    return {"installed": True, "kind": "local", "headless": False, "running": running, "models": sorted(models),
            "usable": False, "note": "modelos locales (último recurso, no aptos para mejoras)"}


def _desktop_apps(pattern: str) -> list[str]:
    dirs = [Path.home() / ".local/share/applications", Path("/usr/share/applications"),
            Path("/var/lib/flatpak/exports/share/applications"),
            Path.home() / ".local/share/flatpak/exports/share/applications", Path("/var/lib/snapd/desktop/applications")]
    found = []
    for d in dirs:
        for f in d.glob("*.desktop"):
            try:
                head = f.read_text(errors="ignore")[:3000]
            except OSError:
                continue
            m = re.search(r"(?m)^Name=(.+)$", head)
            if m and re.search(pattern, m.group(1), re.I) and m.group(1).strip() not in found:
                found.append(m.group(1).strip())
    return found


def _grok_app_info() -> dict:
    """Grok Bot: the desktop app of the same xAI account. Aura can open it for the user; it is not headless."""
    names = _desktop_apps(r"\bgrok\b")
    return {"installed": bool(names), "kind": "app", "headless": False, "usable": False, "apps": names,
            "note": "app de escritorio: Aura puede abrirla, no sirve para mejoras"}


def providers(refresh: bool = False) -> dict:
    """Agent CLIs that can work for Aura at no API cost, in priority order (memberships first, local models last),
    plus Grok Bot (desktop app). Each: installed, kind (membership|local|app), headless (Aura can drive it for
    improvements), logged_in, usable (= may run an improvement now). Never returns secrets or personal data."""
    if refresh:
        _cache.pop("providers", None)
    return _cached("providers", 600, lambda: {
        "claude": _claude_info(), "grok": _grok_info(), "agy": _agy_info(),
        "codex": _detect_only("codex", ".codex/auth.json", "detectado; falta integrarlo como agente de mejoras"),
        "gemini": _detect_only("gemini", ".gemini/oauth_creds.json",
                               "detectado; falta integrarlo como agente de mejoras"),
        "opencode": _opencode_info(), "ollama": _ollama_info(), "grok_bot": _grok_app_info()})


def _record_rate_limit(info: dict) -> None:
    """Keep the last rate-limit report Claude Code gave (stream-json rate_limit_event)."""
    if not isinstance(info, dict):
        return
    old = store.kv_get("claude_rate_limit") or {}
    wins = dict(old.get("windows") or {})
    for name, w in (info.get("unifiedWindows") or {}).items():
        wins[name] = {"utilization": w.get("utilization"), "resets_at": w.get("resetsAt"),
                      "status": w.get("status"), "seen_at": _now()}
    if info.get("rateLimitType") and info.get("rateLimitType") not in (info.get("unifiedWindows") or {}):
        wins[info["rateLimitType"]] = {"utilization": info.get("utilization"), "resets_at": info.get("resetsAt"),
                                       "status": info.get("status"), "seen_at": _now()}
    store.kv_set("claude_rate_limit", {"seen_at": _now(), "status": info.get("status"), "windows": wins,
                                       "overage": info.get("overageStatus"),
                                       "using_overage": info.get("isUsingOverage")})
    if info.get("status") == "rejected":
        _mark_limited("claude", float(info.get("resetsAt") or 0) or None, "límite de la membresía de Claude")


def _mark_limited(provider: str, until: float | None, why: str) -> None:
    """A provider said "limit reached": do not choose it until `until` (or for limit_backoff_h)."""
    until = until or _now() + SETTINGS["limit_backoff_h"] * 3600
    store.kv_set(f"{provider}_limited", {"until": until, "why": why[:200], "at": _now()})


def _limited(provider: str) -> dict | None:
    v = store.kv_get(f"{provider}_limited")
    return v if v and float(v.get("until") or 0) > _now() else None


RX_LIMIT = re.compile(r"(?i)rate.?limit|usage limit|quota|l[ií]mite|429|too many requests|exceeded|out of credits")


def _local_tokens(hours: float = 5.0) -> dict:
    """Tokens Claude Code (all sessions on this PC) consumed in the last `hours`, from its local transcripts.
    It is consumption, not the limit: Anthropic does not publish the size of the windows."""
    since = _now() - hours * 3600
    base = Path.home() / ".claude" / "projects"
    seen: set = set()
    tot = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "messages": 0, "files": 0}
    t0 = time.monotonic()
    for f in base.glob("**/*.jsonl"):
        try:
            if f.stat().st_mtime < since:
                continue
        except OSError:
            continue
        tot["files"] += 1
        try:
            with open(f, "rb") as fh:
                for raw in fh:
                    if b'"usage"' not in raw or b'"assistant"' not in raw:
                        continue
                    try:
                        d = json.loads(raw)
                    except ValueError:
                        continue
                    msg = d.get("message") or {}
                    mid = msg.get("id")
                    if not mid or mid in seen:
                        continue
                    ts = d.get("timestamp")
                    try:
                        t = time.mktime(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone if ts else 0
                    except ValueError:
                        t = 0
                    if t and t < since:
                        continue
                    seen.add(mid)
                    u = msg.get("usage") or {}
                    tot["input"] += int(u.get("input_tokens") or 0)
                    tot["output"] += int(u.get("output_tokens") or 0)
                    tot["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
                    tot["cache_write"] += int(u.get("cache_creation_input_tokens") or 0)
                    tot["messages"] += 1
        except OSError:
            continue
        if time.monotonic() - t0 > 6:
            tot["partial"] = True
            break
    return tot


def _probe() -> dict | None:
    """One minimal real call (~18k tokens of the Claude membership, no API money) to refresh its rate-limit report."""
    exe = _exe(CLAUDE_BIN, "~/.local/bin/claude")
    if not exe:
        return None
    tmp = rutas.cache("probe")
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        p = subprocess.run([*_argv0(exe), "-p", "responde solo: ok", "--output-format", "stream-json", "--verbose",
                            "--max-turns", "1", "--no-session-persistence", "--safe-mode", "--strict-mcp-config",
                            "--tools", ""], cwd=tmp, env=clean_env(), capture_output=True, text=True, timeout=90,
                           stdin=subprocess.DEVNULL, **_QUIET)
    except (OSError, subprocess.TimeoutExpired, RuntimeError):
        return None
    got = None
    for ln in p.stdout.splitlines():
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if d.get("type") == "system" and d.get("subtype") == "init" and not _membership_source(d.get("apiKeySource")):
            return None
        if d.get("type") == "rate_limit_event":
            got = d.get("rate_limit_info")
            _record_rate_limit(got)
    store.event("improvement", {"ev": "probe", "ok": got is not None}, "sondeo de uso de la membresía")
    return got


def _grok_plan_usage() -> dict | None:
    """`grok usage --json` (needs Grok's background service; when it is not running Grok says so). Cached."""
    exe = _exe(GROK_BIN, "~/.local/bin/grok")
    if not exe:
        return None
    rc, out = _run([exe, "usage", "--json"], 10)
    try:
        d = json.loads(out[out.index("{"):out.rindex("}") + 1])
    except ValueError:
        return None
    d = store.clean(d)
    store.kv_set("grok_usage", {"seen_at": _now(), "raw": d})
    return d


def _pct_from(d) -> float | None:
    """A 0..1 utilisation from an unknown usage JSON (keys like used/limit, percent, utilization)."""
    if not isinstance(d, dict):
        return None
    flat = {}

    def walk(x, pre=""):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, f"{pre}{k}".lower())
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            flat[pre] = float(x)
    walk(d)
    for k, v in flat.items():
        if "utiliz" in k or "percent" in k or k.endswith("pct"):
            return v / 100 if v > 1 else v
    used = next((v for k, v in flat.items() if k.endswith("used")), None)
    lim = next((v for k, v in flat.items() if k.endswith("limit")), None)
    if used is not None and lim:
        return used / lim
    return None


def _fmt_when(ts) -> str:
    if not ts:
        return "?"
    return time.strftime("%d/%m %H:%M", time.localtime(float(ts)))


def _ago(ts) -> str:
    if not ts:
        return "nunca"
    m = int((_now() - float(ts)) / 60)
    return f"hace {m} min" if m < 120 else f"hace {m // 60} h" if m < 2880 else f"hace {m // 1440} días"


def _claude_util(rl: dict | None = None) -> tuple[float | None, str]:
    """(utilisation of the tightest open window, its description)."""
    rl = rl if rl is not None else (store.kv_get("claude_rate_limit") or {})
    best, desc = None, ""
    names = {"seven_day": "semana", "five_hour": "5 h", "seven_day_opus": "semana Opus"}
    for name, w in (rl.get("windows") or {}).items():
        reset = float(w.get("resets_at") or 0)
        if reset and reset < _now():
            continue
        u = 1.0 if w.get("status") == "rejected" else float(w.get("utilization") or 0)
        if best is None or u > best:
            best = u
            desc = (f"{names.get(name, name)} {round(u * 100)} %, reinicia {_fmt_when(reset)} "
                    f"(dato {_ago(w.get('seen_at'))})")
    return best, desc


def headroom(provider: str) -> tuple[float | None, str]:
    """(remaining share 0..1 or None if unknown, explanation). 0 when the provider reported its limit."""
    lim = _limited(provider)
    if lim:
        return 0.0, f"{lim.get('why')} hasta {_fmt_when(lim.get('until'))}"
    if provider == "claude":
        u, desc = _claude_util()
        return (None, "sin dato de uso") if u is None else (max(0.0, 1 - u), desc)
    if provider == "grok":
        g = store.kv_get("grok_usage") or {}
        u = _pct_from(g.get("raw")) if g and _now() - float(g.get("seen_at") or 0) < 6 * 3600 else None
        return (None, "uso del plan no visible desde fuera") if u is None else (
            max(0.0, 1 - u), f"{round(u * 100)} % usado (dato {_ago(g.get('seen_at'))})")
    if provider == "agy":
        a = _cached("agy_usage", 600, _agy_usage_read) or store.kv_get("agy_usage") or {}
        bs = [b for b in a.get("buckets") or [] if b.get("remaining") is not None]
        if not bs:
            return None, "sin dato de cuota"
        b = min(bs, key=lambda x: x["remaining"])
        reset = (b.get("reset") or "")[:16].replace("T", " ")
        return b["remaining"], (f"queda {round(b['remaining'] * 100)} % {b.get('window') or ''}"
                                f"{', reinicia ' + reset + ' UTC' if reset else ''}")
    return None, "sin dato"


def _runs_week(provider: str) -> dict:
    r = store.query("SELECT count(*) AS n, round(coalesce(sum(cost_usd), 0), 2) AS usd FROM improvements "
                    "WHERE ts >= ? AND coalesce(provider, 'claude') = ?", (_now() - 7 * 86400, provider))
    return r[0] if r else {"n": 0, "usd": 0}


def choose_provider(auto: bool = False, exclude=(), record: bool = True) -> dict:
    """The membership CLI with the most headroom, falling back down the list (memberships first, local last).
    -> {"provider": name | None, "reason": str, "ranked": [names], "scores": {name: score}}"""
    prov = providers()
    order = [p for p in SETTINGS.get("order") or ORDER if p not in exclude]
    scores, why = {}, {}
    for name in order:
        info = prov.get(name) or {}
        if not (info.get("usable") and info.get("headless") and name in RUNNERS):
            why[name] = info.get("note") or ("no instalado" if not info.get("installed") else "sin sesión")
            continue
        h, desc = headroom(name)
        scores[name] = h if h is not None else SETTINGS["unknown_headroom"]
        why[name] = desc
    floor = SETTINGS["auto_min_headroom"] if auto else SETTINGS["min_headroom"]
    ranked = sorted([n for n, s in scores.items() if s >= floor], key=lambda n: (-scores[n], order.index(n)))
    if ranked:
        top = ranked[0]
        others = [f"{LABEL.get(n, n)}: {why[n]}" for n in order if n != top and n in why][:3]
        reason = f"{LABEL[top]} ({why[top]})" + (f"; frente a {'; '.join(others)}" if others else "")
    else:
        top = None
        reason = "Ninguna membresía con margen: " + "; ".join(f"{LABEL.get(n, n)}: {why[n]}" for n in order
                                                                 if n in why)[:300]
    out = {"provider": top, "reason": reason, "ranked": ranked, "scores": scores, "auto": auto}
    if record:
        store.event("improvement", {"ev": "provider", **out}, f"elijo {LABEL.get(top, top) if top else 'ninguno'}: "
                    f"{reason}")
    return out


def usage(probe: bool = False, local: bool = True) -> dict:
    """What can honestly be known about each membership:
    - Claude: plan (claude auth status), the last rate-limit report Claude Code sent us (weekly / 5-hour, reset
      time; it reports a window only past a warning threshold), local consumption of all Claude Code sessions in
      the last 5 h. probe=True spends one tiny call (~18k tokens) to refresh the report if older than 30 min.
    - Grok: `grok usage --json` when Grok's background service runs (else unknown); tokens of our own runs.
    - Others: installed / logged in only.
    Top-level keys keep the Claude data (plan, windows, ...) for older callers; "providers" has every one."""
    prov = providers()
    cl = prov.get("claude", {})
    rl = store.kv_get("claude_rate_limit") or {}
    if probe and cl.get("usable") and (not rl or _now() - float(rl.get("seen_at") or 0) > 1800):
        _probe()
        rl = store.kv_get("claude_rate_limit") or {}
    if prov.get("grok", {}).get("usable"):
        _cached("grok_usage", 600, _grok_plan_usage)
    out = {"plan": cl.get("plan"), "subscription": cl.get("subscription"), "logged_in": cl.get("logged_in"),
           "windows": rl.get("windows") or {}, "report_seen_at": rl.get("seen_at"), "overage": rl.get("overage"),
           "aura_week": _runs_week("claude"), "providers": {}}
    if local and cl.get("installed"):
        out["local_5h"] = _cached("local5h", 300, _local_tokens)
    lines = []
    for name in [*ORDER, "grok_bot"]:
        info = prov.get(name) or {}
        if not info.get("installed"):
            continue
        h, desc = headroom(name) if name in RUNNERS else (None, "")
        week = _runs_week(name) if name in RUNNERS else {"n": 0}
        row = {"installed": True, "usable": bool(info.get("usable")), "headroom": h, "detail": desc,
               "improvements_week": week["n"], "kind": info.get("kind")}
        out["providers"][name] = row
        if name == "claude":
            txt = (f"Claude ({cl.get('subscription') or '?'} {cl.get('plan') or ''}): "
                   + (desc or "sin dato de uso aún") if cl.get("logged_in") else "Claude: sin sesión de membresía")
        elif name == "grok":
            txt = "Grok CLI: " + (desc if info.get("logged_in") else "sin sesión")
        elif name == "agy":
            txt = "Antigravity CLI: " + (desc if info.get("logged_in") else "sin sesión")
        elif name == "grok_bot":
            txt = f"{', '.join(info.get('apps') or ['Grok Bot'])}: app de escritorio, no sirve para mejoras"
        elif name == "ollama":
            txt = (f"ollama: {len(info.get('models') or [])} modelos locales"
                   f"{'' if info.get('running') else ', apagado'} (último recurso)")
        else:
            txt = f"{LABEL.get(name, name)}: {info.get('note') or ''}"
        if week["n"]:
            txt += f"; {week['n']} mejoras esta semana"
        lines.append(txt)
    pick = plan_delegation("mejora", "bug_investigation", record=False, job="mejora")
    out["choice"] = {k: v for k, v in pick.items() if k != "chain"}
    lines.append("Para mejorarme usaría: " + (f"{LABEL[pick['provider']]} ({pick['model']})." if pick["provider"]
                                              else "ninguna (" + pick["reason"][:120] + ")."))
    ok, why = budget_ok(rl=rl)
    out["ok"], out["reason"] = ok, why
    out["lines"] = lines
    out["texto"] = "\n".join(lines)
    return out


def _membership_source(src) -> bool:
    """init.apiKeySource of a run that uses the membership login, not a paid key. An allowlist: Claude Code says
    "none" when logged in; Grok "login"/"oauth" ("env"/"user" = an API key); agy has no such field (None)."""
    return src in (None, "", "none", "login", "oauth")


def budget_ok(auto: bool = False, rl: dict | None = None, provider: str | None = None) -> tuple[bool, str]:
    """May an improvement start now? auto=True is Aura deciding alone (stricter). provider=None: any membership
    (choose_provider); "claude"/"grok": that one."""
    if provider is None:
        pick = choose_provider(auto=auto, record=False)
        if not pick["provider"]:
            return False, pick["reason"]
        if pick["provider"] != "claude":
            ok, why = budget_ok(auto=auto, provider=pick["provider"])
            return ok, f"{why} (con {LABEL[pick['provider']]})"
        provider = "claude"
    prov = providers().get(provider, {})
    if not prov.get("installed"):
        return False, f"{LABEL.get(provider, provider)} no está instalado."
    if not prov.get("usable"):
        return False, f"{LABEL.get(provider, provider)} no está conectado a la membresía."
    lim = _limited(provider)
    if lim:
        return False, f"{LABEL.get(provider, provider)}: {lim.get('why')} hasta {_fmt_when(lim.get('until'))}."
    if provider != "claude":
        h, desc = headroom(provider)
        if h is not None and h < (SETTINGS["auto_min_headroom"] if auto else SETTINGS["min_headroom"]):
            return False, f"{LABEL[provider]}: {desc}."
        return True, "Hay margen" + (f" ({desc})." if h is not None else " (su uso no es visible; sin límite avisado).")
    rl = rl if rl is not None else (store.kv_get("claude_rate_limit") or {})
    wins = rl.get("windows") or {}
    for name, w in wins.items():
        reset = float(w.get("resets_at") or 0)
        if reset and reset < _now():
            continue  # that window has already reset
        u = float(w.get("utilization") or 0)
        if w.get("status") == "rejected":
            return False, f"Límite de la membresía alcanzado ({name}) hasta el {_fmt_when(reset)}."
        cap = SETTINGS["max_five_hour"] if name == "five_hour" else (
            SETTINGS["auto_max_seven_day"] if auto else SETTINGS["max_seven_day"])
        if u >= cap:
            return False, (f"Uso {name} al {round(u * 100)} % (tope {round(cap * 100)} %"
                           f"{' para mejoras por mi cuenta' if auto else ''}); se reinicia el {_fmt_when(reset)}.")
    if auto and (not wins or _now() - float(rl.get("seen_at") or 0) > 12 * 3600):
        return False, "No tengo un dato reciente del uso de la membresía: por mi cuenta no empiezo (pídemelo tú)."
    if not wins:
        return True, "Sin informe de límites todavía: se puede, con prudencia."
    return True, "Hay margen en la membresía."


# ------------------------------------------------------------------ models and delegation (no LLM)

EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")
_M = {"code": None, "reason": None, "speed": None, "weight": None, "ctx": None, "efforts": None, "default": False}
# Maintained defaults. code/reason/speed: relative tiers 1-3 (a judgement, only used to rank; None = unknown, ranked
# as neutral 2). weight: cost to the membership per token (light|medium|heavy; None = unknown). ctx: context window
# in tokens only when a CLI or a real run told us (None = unknown: briefs stay small). What the CLIs list at runtime
# (grok models + ~/.grok/models_cache.json, agy models, Claude run results) overrides this, refreshed daily.
CATALOG_DEFAULT: dict[str, list[dict]] = {
    "claude": [  # Claude Code lists no models; aliases. ctx of opus measured in a real run (claude-opus-5-5).
        {**_M, "id": "opus", "name": "Claude Opus", "code": 3, "reason": 3, "speed": 1, "weight": "heavy",
         "ctx": 1_000_000, "efforts": ["low", "medium", "high", "xhigh", "max"], "default": True},
        {**_M, "id": "sonnet", "name": "Claude Sonnet", "code": 3, "reason": 2, "speed": 2, "weight": "medium"},
        {**_M, "id": "haiku", "name": "Claude Haiku", "code": 2, "reason": 1, "speed": 3, "weight": "light"},
    ],
    "grok": [  # `grok models`; ctx/efforts from Grok's own model cards. "Fast variant. 2x the price" (its words).
        {**_M, "id": "grok-4.7", "name": "Grok 4.7", "code": 3, "reason": 3, "speed": 2, "weight": "medium",
         "ctx": 256_000, "efforts": ["low", "medium", "high", "xhigh"], "default": True},
        {**_M, "id": "grok-4.7-build-fast", "name": "Grok 4.7 Fast", "code": 3, "reason": 3, "speed": 3,
         "weight": "heavy", "ctx": 256_000, "efforts": ["low", "medium", "high", "xhigh"]},
        {**_M, "id": "grok-4.6", "name": "Grok 4.6", "code": 2, "reason": 2, "ctx": 256_000,
         "efforts": ["low", "medium", "high", "xhigh"]},
        {**_M, "id": "grok-4.5", "name": "Grok 4.5", "code": 2, "reason": 2, "ctx": 256_000,
         "efforts": ["low", "medium", "high"]},
    ],
    "agy": [  # `agy models` (model-effort pairs). Strengths and context window: not published by the CLI.
        {**_M, "id": "gemini-helium", "name": "Gemini Helium", "efforts": ["low", "medium", "high", "xhigh"],
         "default": True},
        {**_M, "id": "gemini-4-hydrogen", "name": "Gemini Hydrogen", "efforts": ["low", "medium", "high", "xhigh"]},
    ],
}
# kind: (effort, max_turns, mode edit|plan, need weights (code, reason, speed), light task)
KINDS: dict[str, tuple] = {
    "small_question": ("low", 4, "plan", (0.5, 0.5, 2.0), True),
    "quick_fix": ("low", 15, "edit", (1.0, 0.5, 1.5), True),
    "bug_investigation": ("high", 40, "edit", (2.0, 2.0, 0.5), False),
    "feature": ("medium", 40, "edit", (2.0, 1.0, 0.5), False),
    "refactor": ("high", 60, "edit", (2.0, 1.5, 0.3), False),
    "research": ("medium", 25, "plan", (0.5, 2.0, 1.0), False),
    "review": ("medium", 20, "plan", (1.5, 1.5, 0.5), False),
}
RX_KIND = [
    ("review", re.compile(r"(?i)\b(rev[ií]sa|revisi[oó]n|review|audita|auditor[ií]a|eval[uú]a (el|este) c[oó]digo)")),
    ("refactor", re.compile(r"(?i)\b(refactori|reorganiza|reestructura|limpia el c[oó]digo|simplifica el c[oó]digo|"
                            r"div[ií]de\w* .{0,40}m[oó]dulos)")),
    ("bug_investigation", re.compile(r"(?i)\b(no funciona|falla|fallo|error|bug|se cuelga|se rompe|crash|"
                                     r"excepci[oó]n|traceback|por qu[eé] no|no va\b|no arranca)")),
    ("research", re.compile(r"(?i)\b(investiga|averigua|busca informaci[oó]n|compara|qu[eé] (opciones|alternativas)|"
                            r"research|estudia|inf[oó]rmate|res[uú]meme)")),
    ("quick_fix", re.compile(r"(?i)\b(renombra|errata|typo|cambia (el|la|los|las) (texto|nombre|color|valor|mensaje)|"
                             r"ajusta|sube|baja|pon\b|quita)")),
    ("feature", re.compile(r"(?i)\b(a[ñn]ade|crea|implementa|haz (que|un|una)|programa|escribe (un|una)|"
                           r"desarrolla|construye|genera)")),
]
RX_HARD = re.compile(r"(?i)intermitent|a veces|carrera|race cond|deadlock|se cuelga|bloque[oa]|no consigo|otra vez|"
                     r"sigue fallando|dif[ií]cil|complej|fuga de memoria|memory leak|ya lo intent")
RX_MAX = re.compile(r"(?i)esfuerzo m[aá]ximo|m[aá]ximo esfuerzo|effort max|a tope de esfuerzo")


def guess_kind(text: str) -> str:
    t = text or ""
    for kind, rx in RX_KIND:
        if rx.search(t) and not (kind == "quick_fix" and len(t) > 300):
            return kind
    return "small_question" if len(t) < 160 and "?" in t else "feature"


def _discover_grok() -> list[dict] | None:
    exe = _exe(GROK_BIN, "~/.local/bin/grok")
    if not exe:
        return None
    rc, out = _run([exe, "models"], 20)
    names, default = [], None
    for ln in out.splitlines():
        m = re.match(r"^\s*[*\-]\s+([\w.\-]+)(\s+\(default\))?\s*$", ln)
        if m:
            names.append(m.group(1))
            default = m.group(1) if m.group(2) else default
    m = re.search(r"Default model:\s*([\w.\-]+)", out)
    default = default or (m.group(1) if m else None)
    cards = {}
    try:  # only the public model cards (name, description, context window, efforts): no key field is read out
        d = json.loads((Path.home() / ".grok" / "models_cache.json").read_text())
        for k, v in (d.get("models") or {}).items():
            i = (v or {}).get("info") or {}
            effs = [e.get("id") for e in i.get("reasoning_efforts") or [] if isinstance(e, dict) and e.get("id")]
            cards[k] = {"name": i.get("name"), "desc": i.get("description"), "ctx": i.get("context_window"),
                        "efforts": sorted(effs, key=lambda e: EFFORTS.index(e) if e in EFFORTS else 9) or None,
                        "hidden": bool(i.get("hidden"))}
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    if not names:
        names = [k for k, v in cards.items() if not v.get("hidden")]
    if not names:
        return None
    return [{"id": n, "default": n == default, **{k: v for k, v in cards.get(n, {}).items() if v is not None}}
            for n in names]


def _discover_agy() -> list[dict] | None:
    exe = _exe(AGY_BIN, "~/.local/bin/agy")
    if not exe:
        return None
    rc, out = _run([exe, "models"], 30)
    bases: dict[str, dict] = {}
    for ln in out.splitlines():
        if "\t" not in ln:
            continue
        mid, label = [x.strip() for x in ln.split("\t", 1)]
        if not re.fullmatch(r"[\w.\-]+", mid):
            continue
        m = re.fullmatch(r"(.+)-(none|low|medium|high|xhigh|max)", mid)
        base, eff = (m.group(1), m.group(2)) if m else (mid, None)
        name = re.sub(r"\s*\((?:none|low|medium|high|xhigh|max)\)\s*$", "", label, flags=re.I).strip()
        b = bases.setdefault(base, {"id": base, "name": name, "efforts": []})
        if eff and eff not in b["efforts"]:
            b["efforts"].append(eff)
    if not bases:
        return None
    rows = [*bases.values()]
    for i, b in enumerate(rows):
        b["efforts"] = sorted(b["efforts"], key=EFFORTS.index) or None
        b["default"] = i == 0  # agy lists its default first (it used gemini-helium when given no --model)
    return rows


def _merge(defaults: list[dict], found: list[dict] | None, src: str) -> list[dict]:
    if not found:
        return [{**m, "src": "tabla"} for m in defaults]
    by = {m["id"]: m for m in defaults}
    out = []
    for f in found:
        base = by.get(f["id"]) or {**_M, "id": f["id"], "name": f.get("name") or f["id"]}
        out.append({**base, **{k: v for k, v in f.items() if v is not None}, "src": src})
    if not any(m.get("default") for m in out) and out:
        out[0]["default"] = True
    return out


def catalog(refresh: bool = False) -> dict[str, list[dict]]:
    """Models each membership CLI offers, with what is known about them (see CATALOG_DEFAULT). Cached in the DB
    for a day; refresh=True asks the CLIs again (a few seconds: do not call on the GTK thread)."""
    hit = store.kv_get("models_catalog")
    if hit and not refresh and _now() - float(hit.get("seen_at") or 0) < SETTINGS["catalog_ttl_h"] * 3600:
        return hit["providers"]
    prov = providers()
    out = {}
    for p, rows in CATALOG_DEFAULT.items():
        found = None
        if (prov.get(p) or {}).get("installed"):
            try:
                found = {"grok": _discover_grok, "agy": _discover_agy}.get(p, lambda: None)()
            except Exception as exc:  # noqa: BLE001
                LOG("catalog:", p, exc)
        out[p] = _merge(rows, found, f"{p} models")
    learned = store.kv_get("claude_ctx") or {}
    for m in out["claude"]:
        for canon, ctx in learned.items():
            if m["id"] in str(canon) and ctx:
                m["ctx"] = int(ctx)
    store.kv_set("models_catalog", {"seen_at": _now(), "providers": out})
    return out


def _clamp_effort(effort: str | None, efforts: list[str] | None) -> str | None:
    """The supported level closest to (not above) the one wanted; None = do not pass the flag."""
    if not effort or not efforts:
        return None
    if effort in efforts:
        return effort
    want = EFFORTS.index(effort) if effort in EFFORTS else 2
    below = [e for e in efforts if e in EFFORTS and EFFORTS.index(e) <= want]
    return below[-1] if below else efforts[0]


def brief_budget(ctx: int | None) -> int:
    """Tokens the brief may take: a small share of a known context window, conservative when unknown."""
    if not ctx:
        return SETTINGS["brief_tokens_unknown"]
    return max(2000, min(int(ctx * SETTINGS["brief_ctx_share"]), SETTINGS["brief_tokens_max"]))


def fit_brief(brief: str, tokens: int) -> str:
    """Trim a brief to ~tokens (3.2 chars/token, Spanish + code): the first section (the request) is kept, the
    evidence sections keep their newest lines. Nothing is summarised; the DB keeps everything."""
    limit = int(tokens * 3.2)
    if len(brief) <= limit:
        return brief
    parts = re.split(r"(?m)^(?=## )", brief)
    head, rest = parts[0], parts[1:]
    head = head if len(head) <= limit * 0.6 else head[:int(limit * 0.6)] + "\n[…recortado]\n"
    left = limit - len(head)
    out = [head]
    for i, sec in enumerate(rest):
        share = left // (len(rest) - i) if len(rest) - i else left
        if len(sec) <= share:
            out.append(sec)
            left -= len(sec)
            continue
        lines = sec.splitlines()
        title, body, keep, size = lines[0], lines[1:], [], len(lines[0]) + 60
        for ln in reversed(body):
            if size + len(ln) + 1 > share:
                break
            keep.insert(0, ln)
            size += len(ln) + 1
        cut = len(body) - len(keep)
        txt = "\n".join([title, f"[…{cut} líneas más antiguas recortadas; están en la base de datos (store.py)]", *keep])
        out.append(txt + "\n")
        left -= len(txt)
    return "".join(out)


# ------------------------------------------------------------------ the user's preferred agent ("prefiero Claude")

ALIASES = {"claude": "claude", "claude code": "claude", "anthropic": "claude", "opus": "claude", "sonnet": "claude",
           "grok": "grok", "xai": "grok", "antigravity": "agy", "agy": "agy", "codex": "codex", "openai": "codex",
           "chatgpt": "codex", "gemini": "gemini", "gemini cli": "gemini", "opencode": "opencode",
           "ollama": "ollama", "local": "ollama"}
UI_JSON_KEY = ("delegar", "preferido")  # ui.json: {"delegar": {"preferido": "claude"}} (or "delegar.preferido")


def norm_provider(name) -> str | None:
    """"Claude", "claude code", "Antigravity", "gemini"... -> a provider key, or None. "gemini" means the
    Antigravity CLI when the Gemini CLI is not installed (same Google account, Gemini models)."""
    t = store.norm(str(name or "")).strip()
    if not t:
        return None
    p = ALIASES.get(t) or next((v for k, v in ALIASES.items() if re.search(rf"\b{re.escape(k)}\b", t)), None)
    if p == "gemini" and not (providers().get("gemini") or {}).get("installed"):
        p = "agy"
    return p


def _ui_json() -> Path:
    return rutas.config("ui.json")


def preferred() -> str | None:
    """The provider the user prefers for delegated work: what he last said (DB), else ui.json, else None
    (None = the router's own scoring)."""
    v = store.kv_get("delegar_preferido")
    if isinstance(v, dict) and "provider" in v:
        return v["provider"] or None
    try:
        d = json.loads(_ui_json().read_text(encoding="utf-8"))
        val = (d.get(UI_JSON_KEY[0]) or {}).get(UI_JSON_KEY[1]) if isinstance(d.get(UI_JSON_KEY[0]), dict) \
            else d.get(".".join(UI_JSON_KEY))
        return norm_provider(val) if val else None
    except (OSError, ValueError, AttributeError):
        return None


def set_preferred(name, source: str = "usuario") -> str:
    """Persist the user's preferred agent ("ninguno"/None = back to automatic). Writes the DB (authoritative)
    and ui.json (merged, atomic), tells the GUI (HOOKS["setting"](key, value)) so it does not overwrite it.
    Returns one Spanish sentence."""
    auto = name in (None, "") or store.norm(str(name)) in ("ninguno", "ninguna", "auto", "automatico", "nada")
    p = None if auto else norm_provider(name)
    if not auto and not p:
        return f"No conozco ese agente ({name}). Conozco: Claude, Grok, Antigravity, Codex, Gemini."
    store.kv_set("delegar_preferido", {"provider": p, "at": _now(), "source": source})
    f = _ui_json()
    try:
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        if isinstance(d, dict):
            sub = d.get(UI_JSON_KEY[0]) if isinstance(d.get(UI_JSON_KEY[0]), dict) else {}
            d.pop(".".join(UI_JSON_KEY), None)
            if p:
                d[UI_JSON_KEY[0]] = {**sub, UI_JSON_KEY[1]: p}
            elif sub:
                sub.pop(UI_JSON_KEY[1], None)
                d[UI_JSON_KEY[0]] = sub
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
            if f.exists() and not WINDOWS:  # Windows: the folder's ACL (this user only) already covers it
                os.chmod(tmp, f.stat().st_mode & 0o777)  # keep its permissions (it may hold secrets)
            _replace(tmp, f)
    except (OSError, ValueError) as exc:
        LOG("ui.json:", exc)
    hook = HOOKS.get("setting")
    if hook:
        try:
            hook(UI_JSON_KEY[0], {UI_JSON_KEY[1]: p})
        except Exception as exc:  # noqa: BLE001
            LOG("setting hook:", exc)
    store.event("setting", {"key": ".".join(UI_JSON_KEY), "value": p, "source": source},
                f"agente preferido: {LABEL.get(p, 'automático') if p else 'automático'}")
    if not p:
        return "Vale: elijo yo el agente según el trabajo y el margen de cada membresía."
    ok, why = budget_ok(provider=p) if p in RUNNERS else (False, "no sé usarlo todavía para encargos")
    return (f"Vale: a partir de ahora uso {LABEL.get(p, p)} para los encargos"
            + ("." if ok else f", aunque ahora mismo no puedo ({why.rstrip('.')}): hasta entonces uso otro y te digo cuál."))


def plan_delegation(task_text: str, kind: str | None = None, *, provider: str | None = None,
                    model: str | None = None, effort: str | None = None, auto: bool = False, exclude=(),
                    record: bool = True, job: str = "encargo") -> dict:
    """Like an orchestrator choosing whom to hand a job to: which membership agent, model, effort, turns and mode.
    -> {provider, model, effort, max_turns, mode, kind, reason, ctx, brief_tokens, chain: [plans by score]}
    provider None when no membership has margin (reason says why). No LLM, a few ms (catalog cached daily)."""
    kind = kind if kind in KINDS else guess_kind(task_text)
    eff, turns, mode, need, light = KINDS[kind]
    if kind in ("bug_investigation", "refactor") and RX_HARD.search(task_text or ""):
        eff = "xhigh"
    if RX_MAX.search(task_text or ""):
        eff = "max"  # only when the user asks for it
    eff = effort or eff
    cat = catalog()
    prov = providers()
    cands, skipped = [], {}
    for p in ([provider] if provider else [x for x in ORDER if x not in exclude]):
        if p not in RUNNERS:
            if (prov.get(p) or {}).get("installed"):
                skipped[p] = (prov.get(p) or {}).get("note") or "no sé usarlo para encargos"
            continue
        ok, why = budget_ok(auto=auto, provider=p)
        if not ok:
            skipped[p] = why.rstrip(".").removeprefix(f"{LABEL[p]}: ")
            continue
        h, hdesc = headroom(p)
        hv = SETTINGS["unknown_headroom"] if h is None else h
        for m in cat.get(p) or []:
            if (model and m["id"] != model) or m.get("hidden"):
                continue
            fit = sum(w * (m.get(k) or 2) for w, k in zip(need, ("code", "reason", "speed"))) / (3 * sum(need))
            if not m.get("default") and all(m.get(k) is None for k in ("code", "reason", "speed")):
                fit -= 0.05  # unknown and not the CLI's own choice: prefer its default
            # cost first: a model that spends the membership faster must earn it (light tasks: much more so)
            cost = {"heavy": 0.25 if light else 0.10, "light": -0.05 if light else 0.05}.get(m.get("weight"), 0.0)
            score = round(fit + SETTINGS["w_headroom"] * hv - cost, 3)
            cands.append({"provider": p, "model": m["id"], "effort": _clamp_effort(eff, m.get("efforts")),
                          "max_turns": turns, "mode": mode, "kind": kind, "ctx": m.get("ctx"),
                          "brief_tokens": brief_budget(m.get("ctx")), "score": score, "fit": round(fit, 2),
                          "headroom": h, "headroom_text": hdesc})
    roomy = [c for c in cands if (c["headroom"] if c["headroom"] is not None else 1) >= SETTINGS["avoid_below_headroom"]]
    for c in cands:
        if c not in roomy and roomy:
            skipped.setdefault(c["provider"], f"casi sin margen ({c['headroom_text']})")
    pool = sorted(roomy or cands, key=lambda c: (-c["score"], ORDER.index(c["provider"])))
    chain, seen = [], set()
    for c in pool:  # best model of each provider, in score order: the fallback chain
        if c["provider"] not in seen:
            seen.add(c["provider"])
            chain.append(c)
    pref, pref_note = (None if provider else preferred()), ""
    if pref:  # the user's choice beats the scoring (even near its limit); only a real limit / absence stops it
        mine = sorted((c for c in cands if c["provider"] == pref and (not model or c["model"] == model)),
                      key=lambda c: -c["score"])
        if mine:
            chain = [mine[0], *[c for c in chain if c["provider"] != pref]]
            pref_note = "tu preferido"
        else:
            why_not = skipped.get(pref) or ("no instalado" if not (prov.get(pref) or {}).get("installed")
                                            else "no sé usarlo para esto")
            pref_note = f"tu preferido {LABEL.get(pref, pref)} no está disponible ({why_not})"
    if chain:
        top = chain[0]
        reason = ((f"{pref_note}; " if pref_note and top["provider"] != pref else "")
                  + f"{kind}: {LABEL[top['provider']]} {top['model']}, esfuerzo {top['effort'] or 'por defecto'}, "
                  f"{'solo lectura' if mode == 'plan' else 'puede editar'} ("
                  + ("tu preferido, " if top["provider"] == pref else "")
                  + f"encaje {top['fit']}, margen {top['headroom_text']})")
        if skipped:
            reason += "; descartados: " + "; ".join(f"{LABEL.get(k, k)}: {v}" for k, v in skipped.items())
        out = {**{k: top[k] for k in ("provider", "model", "effort", "max_turns", "mode", "kind", "ctx",
                                      "brief_tokens")}, "reason": reason[:600], "chain": chain, "preferred": pref,
               "pref_note": pref_note if pref and top["provider"] != pref else ""}
    else:
        out = {"provider": None, "model": None, "effort": None, "max_turns": turns, "mode": mode, "kind": kind,
               "ctx": None, "brief_tokens": SETTINGS["brief_tokens_unknown"], "chain": [], "preferred": pref,
               "pref_note": pref_note,
               "reason": ("Ninguna membresía disponible: " + "; ".join(f"{LABEL.get(k, k)}: {v}"
                                                                      for k, v in skipped.items()))[:600]}
    if record:
        store.event("improvement" if job == "mejora" else "encargo",
                    {"ev": "plan", "job": job, **{k: v for k, v in out.items() if k != "chain"},
                     "alternatives": [{k: c[k] for k in ("provider", "model", "score")} for c in pool[:4]],
                     "skipped": skipped}, f"plan {job}: {out['reason'][:300]}")
    return out


# ------------------------------------------------------------------ file versions

def _files() -> list[Path]:
    out = []
    for pat in PATTERNS:
        for p in CODE.rglob(pat):
            if "__pycache__" not in p.parts and p.is_file():
                out.append(p)
    return sorted(set(out))


def _in_scope(p: Path) -> bool:
    """Would the start snapshot have included this path (Aura's code dir, PATTERNS, no __pycache__)?"""
    try:
        p.resolve().relative_to(CODE.resolve())
    except (ValueError, OSError):
        return False
    return "__pycache__" not in p.parts and any(p.match(pat) for pat in PATTERNS)


def _rel(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(ROOT.resolve()))
    except ValueError:
        return str(p)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _save_versions(imp: int, phase: str, files: dict[str, bytes | None]) -> None:
    """files: rel path -> content (None = absent). Blobs are deduplicated and zlib-compressed."""
    rows = []
    for rel, data in files.items():
        sha = _sha(data) if data is not None else None
        rows.append((rel, sha, data))

    def write(con):
        for rel, sha, data in rows:
            if sha is not None:
                con.execute("INSERT OR IGNORE INTO blobs(sha, size, data) VALUES (?,?,?)",
                            (sha, len(data), zlib.compress(data, 6)))
            con.execute("INSERT INTO file_versions(ts, improvement, phase, path, sha) VALUES (?,?,?,?,?)",
                        (_now(), imp, phase, rel, sha))
        return len(rows)
    store.call(write).result(30)


def snapshot(imp: int) -> dict[str, str]:
    """Every *.py, *.md, *.sh under aura into file_versions (phase 'before'). Returns rel path -> sha."""
    files = {}
    for p in _files():
        try:
            files[_rel(p)] = p.read_bytes()
        except OSError:
            continue
    _save_versions(imp, "before", files)
    return {rel: _sha(d) for rel, d in files.items()}


def _current() -> dict[str, str]:
    out = {}
    for p in _files():
        try:
            out[_rel(p)] = _sha(p.read_bytes())
        except OSError:
            pass
    return out


def _blob(sha: str) -> bytes:
    rows = store.query("SELECT data FROM blobs WHERE sha = ?", (sha,))
    return zlib.decompress(rows[0]["data"])


def _restore(imp: int, paths: list[str]) -> list[str]:
    """Put back the 'before' version of these paths (a file that did not exist is removed). Returns what changed."""
    before = {r["path"]: r["sha"] for r in store.query(
        "SELECT path, sha FROM file_versions WHERE improvement = ? AND phase = 'before'", (imp,))}
    done = []
    for rel in paths:
        target = ROOT / rel
        sha = before.get(rel)
        try:
            if sha is None:
                if target.exists():
                    target.unlink()
                    done.append(rel)
            else:
                data = _blob(sha)
                if not target.exists() or _sha(target.read_bytes()) != sha:
                    tmp = target.with_suffix(target.suffix + ".aura-restore")
                    tmp.write_bytes(data)
                    os.replace(tmp, target)
                    done.append(rel)
        except OSError as exc:
            LOG("restore", rel, exc)
    return done


# ------------------------------------------------------------------ runs (mejoras and encargos)

PREAMBLE = """Eres un agente de programación ({agent}) y vas a mejorar a Aura, la asistente de escritorio por voz de
BizzGrowth (la programa el CTO de BizzGrowth). Linux Mint X11/Cinnamon. Directorio de trabajo: la raíz del proyecto.
LEE PRIMERO AGENTS.md (mapa de Aura, procesos, pruebas y reglas) y luego aura/REQUISITOS.md y los archivos
implicados. Al terminar, añade una línea en aura/CAMBIOS.md (bajo la fecha de hoy) con lo que cambió.

Reglas:
- Arregla la causa, no el síntoma. Cambios pequeños y seguros. Mantén todo rápido y barato (el coste de API es la
  prioridad nº 1 del usuario).
- NO reinicies ni pares Aura, no toques ventanas, teclado, ratón ni audio del usuario. No leas .env ni claves.
- Nada de rutas absolutas en el código: la carpeta del proyecto se puede mover o renombrar.
- Aura ya tiene el cerrojo de edición (aura/.aura-edit.lock) para ti: no lo tomes ni lo borres.
- Edita con tus herramientas de edición (así sé qué tocaste y solo deshago eso si falla).
- Al terminar: `/usr/bin/python3 -m py_compile` de cada .py que cambies. Aura comprobará y deshará si no compila.
- Los eventos de Aura están en SQLite: `python3 aura/store.py tail tool -n 40`, `store.py task <id>`,
  `store.py search <texto>`, `store.py sql "SELECT ..."` (solo lectura).
- Si cumples un requisito, márcalo en aura/REQUISITOS.md.
- Termina con 2-3 frases en español: qué cambiaste y cómo lo comprobaste.

"""
PREAMBLE_JOB = """Eres un agente de programación ({agent}). Aura, la asistente de escritorio por voz del usuario (Linux
Mint), te delega este encargo y te espera en segundo plano. Directorio de trabajo: {cwd}

Reglas:
- Trabaja solo dentro de ese directorio. No toques ventanas, teclado, ratón ni audio del usuario; no pares procesos
  que no hayas lanzado tú. No leas ni muestres claves (.env, credenciales).
- Sé eficiente: el usuario paga con su membresía; nada de exploraciones largas innecesarias.
{mode_rule}- Termina con un resumen en español de 3-6 frases: qué hiciste o encontraste, dónde está (rutas) y qué falta.

"""
MODE_RULE = {"plan": "- SOLO investiga o revisa: no crees ni cambies archivos.\n",
             "edit": "- Puedes crear y cambiar archivos en ese directorio. Comprueba que lo que hagas funciona.\n"}
ACTIVE = ("starting", "waiting", "running", "checking")


class Run:
    def __init__(self, imp: int, brief: str, reason: str, on_event, tests: list[str], chain: list[dict],
                 job: str = "mejora", cwd: Path | None = None, mode: str = "edit", kind: str | None = None):
        self.id = imp
        self.brief = brief  # without the preamble (it names the agent)
        self.reason = reason
        self.on_event = on_event
        self.tests = tests
        self.chain = chain or [{"provider": "claude", "model": None, "effort": None, "max_turns": None}]
        self.plan = self.chain[0]
        self.job = job
        self.cwd = Path(cwd or ROOT)
        self.aura = _is_aura(self.cwd)  # Aura's own code: snapshots, compile check, auto-restore
        self.mode = mode
        self.kind = kind
        self.proc: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None
        self.state = "queued"
        self.started = _now()
        self.last = ""
        self.cancelled = False
        self.result: dict = {}
        self.edited: list[str] = []
        self.before: dict = {}
        self.stderr: list[str] = []
        self.msg_ids: set = set()
        self.think: list[str] = []  # Grok streams thinking in deltas
        self.steps: dict = {}  # agy: text per step
        self.session_id: str | None = None
        self.aborted: str | None = None  # init refused (paid key / not membership)
        # attribution (Aura's code): only what THIS agent touched may be checked / restored
        self.touched: set[str] = set()  # ROOT-relative paths it edited / wrote / named in a writing command
        self.pending: dict = {}  # tool call id -> [paths]: hashed when that call completes
        self.left: dict[str, str | None] = {}  # path -> sha the agent left it with (None = it deleted it)
        self.lock_owner = f"aura-{self.job}-{imp}"

    provider = property(lambda self: self.plan.get("provider") or "claude")
    tag = property(lambda self: f"{'m' if self.job == 'mejora' else 'e'}{self.id}")
    tkey = property(lambda self: f"{self.job}:{self.id}")
    ev_kind = property(lambda self: "improvement" if self.job == "mejora" else "encargo")
    agent = property(lambda self: LABEL.get(self.provider, self.provider))

    @property
    def name(self) -> str:  # "la mejora m3" / "el encargo e4"
        return f"{'la mejora' if self.job == 'mejora' else 'el encargo'} {self.tag}"

    def prompt(self) -> str:
        if self.job == "mejora" and self.aura:
            return _os_text(PREAMBLE.replace("{agent}", self.agent)) + self.brief
        if WINDOWS:
            return _os_text(PREAMBLE_JOB.replace("{agent}", self.agent).replace("{cwd}", str(self.cwd))
                            .replace("{mode_rule}", MODE_RULE.get(self.mode, MODE_RULE["edit"]))) + self.brief
        return (PREAMBLE_JOB.replace("{agent}", self.agent).replace("{cwd}", str(self.cwd))
                .replace("{mode_rule}", MODE_RULE.get(self.mode, MODE_RULE["edit"])) + self.brief)

    def emit(self, kind: str, text: str, **data) -> None:
        data = {"id": self.id, "job": self.job, "tag": self.tag, "ev": kind, "text": text, "provider": self.provider,
                **data}
        store.event(self.ev_kind, data, f"[{kind}] {text}", task=self.tkey)
        for fn in (self.on_event, HOOKS.get("on_event")):
            if fn:
                try:
                    fn(kind, data) if fn is self.on_event else fn(self.id, kind, data)
                except Exception as exc:  # noqa: BLE001
                    LOG("on_event:", exc)
                break

    def set_state(self, state: str, **fields) -> None:
        self.state = state
        task_state = {"starting": "queued", "waiting": "queued", "running": "running", "checking": "running",
                      "done": "done",
                      "failed": "failed", "reverted": "failed", "cancelled": "cancelled"}[state]
        store.task_state(self.tkey, task_state, kind=self.job, last=fields.pop("last", None) or self.last or None,
                         **({"text": f"{self.job}: {self.reason}"} if state == "starting" else {}), **fields)
        _update(self.id, state=state)


def _os_text(text: str) -> str:
    """The preambles name Linux and its paths; on Windows they name Windows and the venv's Python."""
    if not WINDOWS:
        return text
    return (text.replace("Linux Mint X11/Cinnamon", "Windows 11").replace("(Linux\nMint)", "(Windows)")
            .replace("`/usr/bin/python3 -m py_compile`", "`.venv\\Scripts\\python.exe -m py_compile`")
            .replace("`python3 aura/store.py", "`.venv\\Scripts\\python.exe aura/store.py"))


RUNS: dict[int, Run] = {}
_lock = threading.Lock()


def _is_aura(path: Path) -> bool:
    try:
        p = Path(path).resolve()
        return p == ROOT or ROOT in p.parents
    except OSError:
        return False


def _update(imp: int, **cols) -> None:
    if not cols:
        return
    keys = [*cols]
    vals = [json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, builtins.list)) else v for v in cols.values()]
    store.call(lambda con: con.execute(f"UPDATE improvements SET {', '.join(k + ' = ?' for k in keys)} WHERE id = ?",
                                       (*vals, imp)))


def _tests_in(brief: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"(?m)^\s*(?:TEST|PRUEBA):\s*(.+)$", brief)]


def _active() -> list[Run]:
    return [r for r in RUNS.values() if r.state in ACTIVE]


def _begin(brief: str, reason: str, on_event, tests, *, job: str, cwd: Path, force: bool, auto: bool,
           provider: str | None, kind: str | None, model: str | None, effort: str | None) -> int:
    """Shared by start() (mejora) and delegate() (encargo): refuse or plan, insert the row, run in background."""
    brief = (brief or "").strip()
    if not brief:
        raise RuntimeError("Falta el encargo.")
    aura = _is_aura(cwd)
    with _lock:
        act = _active()
        if aura and any(r.aura for r in act):
            r = next(r for r in act if r.aura)
            raise RuntimeError(f"Ya hay {r.name} cambiando el código de Aura: espera a que termine o cancélala.")
        if len(act) >= SETTINGS["max_jobs"]:
            raise RuntimeError(f"Ya hay {len(act)} trabajos en marcha ({', '.join(r.tag for r in act)}): espera.")
        if provider and provider not in RUNNERS:
            raise RuntimeError(f"No sé usar {provider} para esto (sé: {', '.join(LABEL[p] for p in RUNNERS)}).")
        plan = plan_delegation(brief, kind, provider=provider, model=model, effort=effort, auto=auto, job=job)
        chain = plan["chain"]
        if not chain and force:
            plan = plan_delegation(brief, kind, provider=provider, model=model, effort=effort, auto=False, job=job,
                                   record=False)
            chain = plan["chain"] or [{"provider": provider or "claude", "model": model, "effort": effort,
                                       "max_turns": None, "mode": plan["mode"], "kind": plan["kind"], "ctx": None,
                                       "brief_tokens": SETTINGS["brief_tokens_unknown"]}]
        if not chain:
            raise RuntimeError(plan["reason"])
        reason = (reason or brief.splitlines()[0])[:160]
        mode = "edit" if job == "mejora" else plan["mode"]
        brief = fit_brief(brief[:60000], chain[0]["brief_tokens"])
        top = chain[0]
        imp = store.call(lambda con: con.execute(
            "INSERT INTO improvements(ts, reason, brief, state, provider, model, data, job, cwd, kind, effort) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (_now(), reason, brief, "starting", top["provider"], top["model"],
             json.dumps({"chain": [{k: c.get(k) for k in ("provider", "model", "effort", "score")} for c in chain],
                         "why_provider": plan["reason"], "mode": mode, "pref_note": plan.get("pref_note") or ""},
                        ensure_ascii=False),
             job, str(cwd), plan["kind"], top["effort"])).lastrowid).result(5)
        run = Run(imp, brief, reason, on_event, [*(tests or []), *_tests_in(brief)], chain, job=job, cwd=cwd,
                  mode=mode, kind=plan["kind"])
        RUNS[imp] = run
        run.set_state("starting")
        run.thread = threading.Thread(target=_work, args=(run,), name=f"aura-{job}-{imp}", daemon=True)
        run.thread.start()
    return imp


def start(brief: str, reason: str = "", on_event=None, tests: list[str] | None = None, force: bool = False,
          auto: bool = False, provider: str | None = None, kind: str | None = None, model: str | None = None,
          effort: str | None = None) -> int:
    """Improve Aura's own code in the background. Returns its id. Raises RuntimeError (Spanish) if refused.
    provider/model/effort None: plan_delegation() picks (membership with margin, model fit for the job)."""
    return _begin(brief, reason, on_event, tests, job="mejora", cwd=ROOT, force=force, auto=auto, provider=provider,
                  kind=kind or ("bug_investigation" if re.search(r"(?m)^## Evidencia", brief or "") else None),
                  model=model, effort=effort)


def work_dir(imp_hint: str = "") -> Path:
    base = Path(os.path.expanduser(SETTINGS["work_dir"]))
    name = imp_hint or time.strftime("%Y%m%d-%H%M%S")
    base.mkdir(parents=True, exist_ok=True)
    for i in range(1, 1000):  # one fresh folder per encargo, even two in the same second
        d = base / (name if i == 1 else f"{name}-{i}")
        try:
            d.mkdir()
            return d
        except FileExistsError:
            continue
    raise RuntimeError("No pude crear la carpeta de trabajo.")


def delegate(pedido: str, carpeta: str | None = None, tipo: str | None = None, on_event=None,
             provider: str | None = None, model: str | None = None, effort: str | None = None,
             auto: bool = False, tests: list[str] | None = None) -> int:
    """Any coding / research job, handed to the best membership agent in the background (encargo). carpeta: the
    folder it works in (default: a new folder under SETTINGS["work_dir"]). A job about AURA'S OWN CODE (it names
    her, her modules, her voice/ear, aura_diagnostico... or the folder is inside her project) runs in her project
    with the mejora lifecycle instead: snapshot -> run -> compile/tests -> auto-restore (job "mejora" when it may
    edit; read-only review/research stay "encargo" in her folder). Research / review / questions run read-only."""
    if tipo and tipo not in KINDS:  # free text from the model ("investigación", "revisar"...)
        g = guess_kind(tipo)
        tipo = g if g not in ("feature", "small_question") or re.search(r"(?i)a[ñn]ad|crea|implementa", tipo) else None
    kind = tipo or guess_kind(pedido)
    reason = pedido.strip().splitlines()[0] if pedido.strip() else ""
    made = None
    if carpeta:
        cwd = Path(os.path.expanduser(str(carpeta))).resolve()
        if not cwd.is_dir():
            if cwd.parent.is_dir():
                cwd.mkdir()
            else:
                raise RuntimeError(f"No existe la carpeta {cwd}.")
    elif about_aura(pedido):
        cwd = ROOT
    else:
        cwd = made = work_dir()
    if _is_aura(cwd) and KINDS[kind][2] == "edit":  # her own code, with edit rights: only as a mejora
        return start(pedido, reason, on_event=on_event, tests=tests, auto=auto, provider=provider, kind=kind,
                     model=model, effort=effort)
    try:
        return _begin(pedido, reason, on_event, tests, job="encargo", cwd=cwd, force=False, auto=auto,
                      provider=provider, kind=kind, model=model, effort=effort)
    except RuntimeError:
        if made is not None:
            try:
                made.rmdir()  # refused: do not leave an empty work folder behind
            except OSError:
                pass
        raise


_AURA_RX: list = []


def about_aura(text: str) -> bool:
    """Is this request about Aura's own code? (her name, her modules or files, her voice / ear, her tools)"""
    if not _AURA_RX:
        stems = sorted({f.stem for f in Path(__file__).resolve().parent.glob("*.py")})  # her real modules
        distinct = [x for x in stems if "_" in x or x in ("mejoras", "rutinas", "popover", "companion", "hud", "tts",
                                                          "overlay", "vocab")]
        _AURA_RX.append(re.compile(
            r"(?i)\baura\b|\baura_\w+|\btu (propio )?c[oó]digo|\b(sus|tus) (m[oó]dulos|archivos|herramientas)|"
            r"\baura/|\b(la )?voz\b|\bo[ií]do\b|\b(" + "|".join(map(re.escape, stems)) + r")\.py\b"
            + (r"|\b(" + "|".join(map(re.escape, distinct)) + r")\b" if distinct else "")))
    return bool(_AURA_RX[0].search(text or ""))


def _model_args(run: Run, model_flag: str = "--model", effort_flag: str | None = "--effort") -> list[str]:
    out = []
    if run.plan.get("model"):
        out += [model_flag, str(run.plan["model"])]
    if run.plan.get("effort") and effort_flag:
        out += [effort_flag, str(run.plan["effort"])]
    return out


def _nice(exe: str) -> list[str]:
    """Linux: `nice -n 10 exe`. Windows: the priority comes from the job (BELOW_NORMAL); only the program."""
    return _argv0(exe) if WINDOWS else ["nice", "-n", "10", exe]


def _cmd_claude(run: Run) -> list[str]:
    exe = _exe(CLAUDE_BIN, "~/.local/bin/claude") or CLAUDE_BIN
    cmd = [*_nice(exe), "-p", run.prompt(), "--output-format", "stream-json", "--verbose"]
    cmd += ["--permission-mode", "plan"] if run.mode == "plan" else ["--dangerously-skip-permissions"]
    if SETTINGS.get("lean", True):
        cmd += ["--safe-mode", "--strict-mcp-config"]
    if run.plan.get("max_turns"):
        cmd += ["--max-turns", str(run.plan["max_turns"])]
    return cmd + _model_args(run)


def _cmd_grok(run: Run) -> list[str]:
    exe = _exe(GROK_BIN, "~/.local/bin/grok") or GROK_BIN
    cmd = [*_nice(exe), "-p", run.prompt(), "--output-format", "stream-json", "--cwd", str(run.cwd),
           "--no-memory"]
    cmd += ["--permission-mode", "plan"] if run.mode == "plan" else ["--always-approve"]
    if run.plan.get("max_turns"):
        cmd += ["--max-turns", str(run.plan["max_turns"])]
    return cmd + _model_args(run, effort_flag="--reasoning-effort")


def _cmd_agy(run: Run) -> list[str]:
    exe = _exe(AGY_BIN, "~/.local/bin/agy") or AGY_BIN
    # --no-server: its own embedded server, gone with the process group (nothing left running)
    cmd = [*_nice(exe), "-p", run.prompt(), "--output-format", "stream-json", "--no-server",
           "--disable-slash-commands", "--print-timeout", f"{SETTINGS['timeout_min']}m"]
    cmd += ["--mode", "plan"] if run.mode == "plan" else ["--mode", "auto", "--dangerously-skip-permissions"]
    return cmd + _model_args(run)


RUNNERS = {"claude": _cmd_claude, "grok": _cmd_grok, "agy": _cmd_agy}


def _cmd(run: Run) -> list[str]:
    return RUNNERS[run.provider](run)


def _summ_input(name: str, inp: dict) -> str:
    inp = inp or {}
    for k in ("file_path", "path", "target_file", "TargetFile", "AbsolutePath", "filename", "notebook_path", "command",
              "cmd", "CommandLine", "pattern", "url", "query", "description", "prompt"):
        if inp.get(k):
            v = str(inp[k])
            if k in ("file_path", "path", "target_file", "TargetFile", "AbsolutePath", "filename", "notebook_path"):
                v = _relto(v, None)
            return " ".join(v.split())[:140]
    return ""


def _relto(path: str, run: Run | None) -> str:
    if not os.path.isabs(str(path)):
        return str(path)
    p = Path(path)
    for base in ([run.cwd] if run else []) + [ROOT]:
        try:
            return str(p.resolve().relative_to(base))
        except (ValueError, OSError):
            continue
    return str(p)


RX_EDIT_TOOL = re.compile(r"(?i)^(edit|write|delete|multiedit|notebookedit|strreplace|editnotebook)$|edit_file|"
                          r"write_file|write_to_file|str_replace|search_replace|create_file|apply_patch|delete_file|"
                          r"replace_in_file|replace_file_content|sed_file|notebook_edit|insert")


RX_SHELL_TOOL = re.compile(r"(?i)^(bash|shell|run_command|run_terminal_cmd|run_terminal_command|execute|terminal)$")
RX_WRITES = re.compile(r"sed\s+(-\w*i|--in-place)|>|\btee\b|\bmv\b|\bcp\b|\brm\b|\bpatch\b|\bperl\s+-\w*i|"
                       r"\btruncate\b|\btouch\b|\bpython3?\b|\bgit\s+(checkout|restore|apply|stash|reset)|\bln\b")
RX_WRITES_WIN = re.compile(r"(?i)\b(set-content|add-content|out-file|remove-item|copy-item|move-item|new-item|"
                           r"rename-item|clear-content|del|copy|move|ren|python(\.exe)?|py)\b")


def _key(run: Run, path: str) -> str | None:
    """ROOT-relative key of a path the agent named (only inside Aura's project; None otherwise)."""
    if not path:
        return None
    p = Path(path) if os.path.isabs(path) else run.cwd / path
    try:
        return str(p.resolve().relative_to(ROOT.resolve()))
    except (ValueError, OSError):
        return None


def _shell_targets(run: Run, cmd: str) -> list[str]:
    """Files of Aura's project a shell command may write (sed -i, >, tee, mv, cp, rm, python...)."""
    if not cmd or not (RX_WRITES.search(cmd) or (WINDOWS and RX_WRITES_WIN.search(cmd))):
        return []
    try:
        toks = shlex.split(cmd, posix=not WINDOWS)  # Windows: backslashes are path separators, not escapes
    except ValueError:
        toks = cmd.split()
    if WINDOWS:
        toks = [t.strip("'\"") for t in toks]
    out = []
    for t in toks:
        for part in re.split(r"[<>|;&]+", t.lstrip(">")):
            if "/" in part or (WINDOWS and "\\" in part) or re.search(r"\.(py|md|sh|json|txt|toml|cfg|ini|svg)$", part):
                k = _key(run, part)
                if k and k not in out and ((ROOT / k).exists() or re.search(r"\.\w{1,5}$", k)) \
                        and " " not in part:
                    out.append(k)
    return out


def _attribute(run: Run, keys: list[str], call_id) -> None:
    """The agent is about to write these files: remember them, save a 'before' copy of any file the start
    snapshot did not cover (so a restore never deletes a file that existed), hash them when the call completes."""
    if not run.aura:
        return
    fresh = {}
    for k in keys:
        if k not in run.touched:
            run.touched.add(k)
            if k not in run.before:
                f = ROOT / k
                if _in_scope(f):  # the start snapshot covers it and it was not there: it did not exist
                    run.before[k] = None  # (read now, the agent may already have written it)
                    continue
                try:
                    fresh[k] = f.read_bytes() if f.is_file() else None
                except OSError:
                    continue
                run.before[k] = _sha(fresh[k]) if fresh[k] is not None else None
    if fresh:
        _save_versions(run.id, "before", fresh)
    run.pending.setdefault(call_id, []).extend(keys)


def _settle(run: Run, call_id=None, everything: bool = False) -> None:
    """A tool call finished: record the sha it left each of its files with."""
    for cid in ([*run.pending] if everything else [call_id]):
        for k in run.pending.pop(cid, []):
            f = ROOT / k
            try:
                run.left[k] = _sha(f.read_bytes()) if f.is_file() else None
            except OSError:
                pass


def _tool_use(run: Run, name: str, inp, call_id=None) -> None:
    if isinstance(inp, str):
        try:
            inp = json.loads(inp)
        except ValueError:
            inp = {"input": inp}
    inp = inp if isinstance(inp, dict) else {}
    what = _summ_input(name, inp)
    run.last = f"{name} {what}".strip()[:160]
    if name in EDIT_TOOLS or RX_EDIT_TOOL.search(name or ""):
        path = next((inp.get(k) for k in ("file_path", "path", "target_file", "TargetFile", "AbsolutePath",
                                          "filename", "notebook_path") if inp.get(k)), "")
        rel = _relto(str(path), run) if path else ""
        if rel and rel not in run.edited:
            run.edited.append(rel)
        k = _key(run, str(path)) if path else None
        _attribute(run, [k] if k else [], call_id)
        run.emit("file_edited", f"Editando {rel or '?'}", path=rel, key=k, tool=name, input=inp)
    else:
        targets = []
        if RX_SHELL_TOOL.search(name or ""):
            targets = _shell_targets(run, str(inp.get("command") or inp.get("cmd") or inp.get("CommandLine") or ""))
            _attribute(run, targets, call_id)
        run.emit("tool", run.last, tool=name, input=inp, **({"targets": targets} if targets else {}))


def _thinking(run: Run, txt: str) -> None:
    txt = (txt or "").strip()
    if txt:
        run.last = " ".join(txt.split())[:160]
        run.emit("thinking", run.last, full=txt)


def _started(run: Run, session_id, model, **extra) -> None:
    run.session_id = session_id
    _update(run.id, session_id=session_id, model=model or run.plan.get("model"), provider=run.provider)
    what = "empezó" + (" (solo lectura)" if run.mode == "plan" else "")
    run.emit("started", f"{run.agent} ({model or run.plan.get('model') or 'modelo por defecto'}) {what} "
                        f"{run.name}: {run.reason}", session_id=session_id, model=model, effort=run.plan.get("effort"),
             mode=run.mode, cwd=str(run.cwd), **extra)


def _llm(run: Run, model, tin: int, hit: int, tout: int) -> None:
    store.event("llm_call", {"model": model, "provider": f"{run.provider}-membresia", "in": int(tin or 0),
                             "hit": int(hit or 0), "out": int(tout or 0), "cost": 0.0}, None, task=run.tkey)


def _on_agy(run: Run, d: dict) -> None:
    """agy stream-json: {"event": init | step_update | result, ...} (format captured from agy 1.6.1)."""
    ev = d.get("event")
    if ev == "init":
        i = d.get("init") or {}
        _started(run, d.get("conversation_id"), run.plan.get("model"), tools=len(i.get("tools") or []),
                 permission=i.get("permission_mode"))
        return
    if ev == "step_update":
        s = d.get("step_update") or {}
        idx, st, typ = s.get("step_index"), str(s.get("state") or ""), str(s.get("step_type") or "")
        if typ == "user_input":
            return
        if typ in ("agent_response", "planner_response", "thinking", "text"):
            run.steps[idx] = run.steps.get(idx, "") + str(s.get("text_delta") or s.get("text") or "")
            if st == "DONE":
                _thinking(run, run.steps.pop(idx, ""))
        elif idx not in run.steps or st in ("DONE", "ERROR", "FAILED", "CANCELED"):
            if idx not in run.steps:  # a tool step: once when it starts
                run.steps[idx] = ""
                tool = s.get("tool_name") or s.get("tool") or typ
                args = s.get("arguments") or s.get("args") or s.get("input") or s.get("tool_input") or {}
                _tool_use(run, str(tool if isinstance(tool, str) else (tool or {}).get("name") or typ), args,
                          call_id=("agy", idx))
            if st in ("DONE", "ERROR", "FAILED", "CANCELED"):
                _settle(run, ("agy", idx))
            if st in ("ERROR", "FAILED"):
                err = s.get("error") or s.get("text_delta") or st
                run.emit("tool_error", " ".join(str(err).split())[:160], full=err, step=typ)
        u = s.get("usage")
        if st == "DONE" and isinstance(u, dict):
            _llm(run, run.plan.get("model"), u.get("input_tokens"), u.get("cache_read_tokens"),
                 (u.get("output_tokens") or 0) + (u.get("thinking_tokens") or 0))
        return
    if ev == "result":
        r = d.get("result") or {}
        okr = str(r.get("status") or "").upper() == "SUCCESS"
        run.result = {"subtype": "success" if okr else "error", "is_error": not okr, "result": r.get("response"),
                      "error": r.get("error"), "usage": r.get("usage"), "num_turns": r.get("num_turns"),
                      "duration_ms": int(float(r.get("duration_seconds") or 0) * 1000)}
        return


GROK_TOOL_NAMES = {"readToolCall": "read", "shellToolCall": "shell", "editToolCall": "edit", "writeToolCall": "write",
                   "deleteToolCall": "delete", "grepToolCall": "grep", "lsToolCall": "ls", "globToolCall": "glob"}


def _grok_tool(run: Run, d: dict) -> None:
    """Grok stream-json tool events (its docs, 14-headless-mode.md): {"type": "tool_call", "subtype":
    "started"|"completed", "call_id", "tool_call": {<key>: {...}}} where <key> is readToolCall / shellToolCall
    ({"args": {...}, "result": ...}) or "function" ({"name", "arguments": "<json>", "result": ...})."""
    tc = d["tool_call"]
    key = next((k for k in tc if k == "function" or k.endswith("ToolCall")), None)
    body = tc.get(key) if key and isinstance(tc.get(key), dict) else {}
    if key == "function":
        name, args = str(body.get("name") or "?"), body.get("arguments") or {}
    else:
        name = GROK_TOOL_NAMES.get(key or "", (key or "?").removesuffix("ToolCall"))
        args = body.get("args") or {}
    cid = ("grok", d.get("call_id"))
    if d.get("subtype") != "completed":
        _tool_use(run, name, args, call_id=cid)
        return
    _settle(run, cid)
    res = body.get("result")
    if not isinstance(res, dict):
        return
    bad = res.get("error") or res.get("spawnError") or res.get("failure")
    if bad is None:
        return
    if isinstance(bad, dict):
        code = bad.get("exitCode")
        msg = bad.get("errorMessage") or bad.get("error") or (
            f"código {code}: {str(bad.get('stdout') or '')[-200:]}" if code is not None else bad.get("stdout")) or bad
    else:
        msg = bad
    msg = msg if isinstance(msg, str) else json.dumps(msg, ensure_ascii=False)
    run.emit("tool_error", f"{name}: {' '.join(msg.split())[:150]}", full=msg[:2000], tool=name)


def _on_line(run: Run, d: dict) -> None:
    """One stream-json event of Claude Code, Grok CLI or agy -> store + on_event."""
    if None in run.pending:  # a write without a call id: done by the time the next line arrives
        _settle(run, None)
    if "event" in d and "type" not in d:
        _on_agy(run, d)
        return
    typ = d.get("type")
    if typ == "system":
        sub = d.get("subtype")
        if sub == "init":
            src = d.get("apiKeySource")
            if not _membership_source(src):
                run.aborted = f"{run.agent} usaría una clave de API ({src}), no la membresía"
                run.result = {"is_error": True, "error": run.aborted}
                _kill(run)
                return
            _started(run, d.get("session_id"), d.get("model"), tools=len(d.get("tools") or []),
                     permission=d.get("permissionMode"), version=d.get("claude_code_version"), auth=src)
        elif sub and not sub.startswith("hook"):
            run.emit("system", sub, raw=d)
        return
    if typ == "thinking":  # Grok: deltas, then "completed"
        if d.get("subtype") == "delta":
            run.think.append(str(d.get("text") or ""))
        else:
            _thinking(run, "".join(run.think))
            run.think = []
        return
    if typ == "tool_call" and isinstance(d.get("tool_call"), dict):
        _grok_tool(run, d)
        return
    if typ in ("tool_use", "tool_call"):  # other flat tool events (future CLIs)
        tool = d.get("tool") if isinstance(d.get("tool"), dict) else {}
        _tool_use(run, d.get("name") or d.get("tool_name") or tool.get("name") or "?",
                  d.get("input") or d.get("arguments") or d.get("args") or tool.get("input") or {})
        return
    if typ == "tool_result":
        if d.get("is_error") or d.get("error"):
            txt = d.get("content") or d.get("error") or ""
            txt = txt if isinstance(txt, str) else json.dumps(txt, ensure_ascii=False)
            run.emit("tool_error", " ".join(str(txt).split())[:160], full=txt)
        return
    if typ == "assistant":
        msg = d.get("message") or {}
        for block in msg.get("content") or []:
            if not isinstance(block, dict):
                continue
            bt = block.get("type")
            if bt in ("text", "thinking"):
                _thinking(run, block.get("text") or block.get("thinking") or "")
            elif bt in ("tool_use", "tool_call", "function_call"):
                fn = block.get("function") if isinstance(block.get("function"), dict) else {}
                _tool_use(run, block.get("name") or fn.get("name") or "?",
                          block.get("input") or block.get("arguments") or fn.get("arguments") or {},
                          call_id=("claude", block.get("id")) if block.get("id") else None)
        if msg.get("usage") and msg.get("id") not in run.msg_ids:  # one event per content block: count once
            run.msg_ids.add(msg.get("id"))
            u = msg["usage"]
            _llm(run, msg.get("model"), (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0),
                 u.get("cache_read_input_tokens"), u.get("output_tokens"))
        return
    if typ == "user":
        for block in (d.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("tool_use_id"):
                _settle(run, ("claude", block["tool_use_id"]))
            if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                c = block.get("content")
                txt = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
                run.emit("tool_error", " ".join(str(txt).split())[:160], full=txt)
        return
    if typ == "rate_limit_event":
        info = d.get("rate_limit_info") or {}
        if run.provider == "claude":
            _record_rate_limit(info)
        run.emit("usage", f"Membresía: {info.get('rateLimitType')} al {round(float(info.get('utilization') or 0) * 100)}"
                          f" % ({info.get('status')})", info=info)
        return
    if typ == "result":
        run.result = d
        if run.provider == "claude":  # learn the real context window of the model used
            for canon, mu in (d.get("modelUsage") or {}).items():
                if isinstance(mu, dict) and mu.get("contextWindow"):
                    learned = store.kv_get("claude_ctx") or {}
                    if learned.get(canon) != mu["contextWindow"]:
                        store.kv_set("claude_ctx", {**learned, canon: mu["contextWindow"]})
        elif d.get("usage"):  # Grok reports tokens once, at the end (camelCase)
            u = d["usage"]
            _llm(run, None, u.get("inputTokens"), u.get("cacheReadTokens"), u.get("outputTokens"))
        return


def _kill(run: Run) -> None:
    p = run.proc
    if p is None or p.poll() is not None:
        return
    if WINDOWS:  # the CLI and everything it started, at once (no polite TERM for a windowless tree)
        job = getattr(run, "winjob", None)
        if job is None or not job.terminate(1):
            p.kill()
        return
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return

    def hard():
        try:
            p.wait(4)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    threading.Thread(target=hard, daemon=True).start()


def _compile(paths: list[str]) -> dict[str, str]:
    """{rel path: error} for the .py files that do not compile (system Python, nothing written to disk)."""
    py = [str(ROOT / p) for p in paths if p.endswith(".py") and (ROOT / p).exists()]
    if not py:
        return {}
    code = ("import sys, json\nbad = {}\nfor f in sys.argv[1:]:\n    try:\n"
            "        compile(open(f, encoding='utf-8').read(), f, 'exec')\n"
            "    except Exception as e:\n        bad[f] = f'{type(e).__name__}: {e}'\nprint(json.dumps(bad))")
    try:
        p = subprocess.run([SYS_PY, "-c", code, *py], capture_output=True, text=True, timeout=60, **_QUIET)
        bad = json.loads(p.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return {"*": f"no pude compilar: {exc}"}
    return {_rel(Path(k)): v for k, v in bad.items()}


def _run_tests(run: Run) -> list[dict]:
    out = []
    for cmd in run.tests[:8]:
        t0 = time.monotonic()
        try:
            if WINDOWS:  # PowerShell in its own kill-on-close job: a timeout stops the whole tree
                import rutinas
                p = proc_win.run(rutinas._ps_argv(rutinas._ps_command(cmd)), cwd=run.cwd, env=clean_env(),
                                 capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
                                 encoding="utf-8", errors="replace")
            else:
                p = subprocess.run(["nice", "-n", "10", "bash", "-c", cmd], cwd=run.cwd, env=clean_env(),
                                   capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
            rc, txt = p.returncode, (p.stdout + p.stderr)[-1500:]
        except subprocess.TimeoutExpired:
            rc, txt = -9, "timeout 300 s"
        out.append({"cmd": cmd, "rc": rc, "ok": rc == 0, "secs": round(time.monotonic() - t0, 1), "tail": txt})
    return out


SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".cache", "dist", "build", ".mypy_cache"}


def _scan(base: Path, limit: int = 20000) -> dict[str, tuple]:
    """{rel: (mtime_ns, size)} of a work folder (not Aura's code): what an encargo created or changed."""
    out: dict[str, tuple] = {}
    for dirpath, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            p = os.path.join(dirpath, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out[os.path.relpath(p, base)] = (st.st_mtime_ns, st.st_size)
            if len(out) >= limit:
                return out
    return out


def _state_now(run: Run) -> dict:
    return _current() if run.aura else _scan(run.cwd)


def _launch(run: Run) -> int:
    """Run the current provider's CLI to the end, translating its events. Returns the exit code."""
    run.result, run.aborted, run.think, run.steps, run.session_id = {}, None, [], {}, None
    run.stderr = []
    cmd = _cmd(run)
    if WINDOWS:  # suspended -> into a kill-on-close job (below normal, no window) -> resumed
        run.winjob = proc_win.Job(kill_on_close=True)
        run.proc = proc_win.spawn(cmd, run.winjob, cwd=run.cwd, env=clean_env(), stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
                                  encoding="utf-8", errors="replace")
    else:
        run.proc = subprocess.Popen(cmd, cwd=run.cwd, env=clean_env(), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
                                    start_new_session=True)
    _update(run.id, pid=run.proc.pid, started=_now(), provider=run.provider, model=run.plan.get("model"),
            effort=run.plan.get("effort"))
    run.set_state("running", last=f"arrancando {run.agent}")

    def errs(proc=run.proc):
        for ln in proc.stderr:
            run.stderr.append(store.redact(ln.rstrip())[:300])
            del run.stderr[:-40]
    threading.Thread(target=errs, daemon=True).start()
    deadline = _now() + SETTINGS["timeout_min"] * 60

    def watchdog(proc=run.proc):
        while proc.poll() is None:
            if _now() > deadline:
                run.result = {"is_error": True, "error": f"pasó de {SETTINGS['timeout_min']} min"}
                _kill(run)
                return
            time.sleep(2)
    threading.Thread(target=watchdog, daemon=True).start()
    for line in run.proc.stdout:
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            store.event(run.ev_kind, {"id": run.id, "ev": "raw", "provider": run.provider}, line[:500],
                        task=run.tkey)
            continue
        if isinstance(d, dict):
            try:
                _on_line(run, d)
            except Exception as exc:  # noqa: BLE001
                LOG("line:", type(exc).__name__, exc)
    rc = run.proc.wait()
    if WINDOWS and getattr(run, "winjob", None) is not None:  # what it left running goes with it (process group)
        run.winjob.terminate(rc or 1)
        run.winjob.close()
        run.winjob = None
    return rc


def _limit_hit(run: Run, rc: int) -> bool:
    res = run.result or {}
    text = " ".join([str(res.get("error") or ""), str(res.get("result") or "") if res.get("is_error") else "",
                     " ".join(run.stderr[-5:]) if rc else ""])
    return bool(RX_LIMIT.search(text))


def _mine_changed(run: Run) -> list[str]:
    """Aura's files THIS agent touched (its edit tools / writing commands) whose content differs from before."""
    out = []
    for k in sorted(run.touched):
        f = ROOT / k
        try:
            now = _sha(f.read_bytes()) if f.is_file() else None
        except OSError:
            continue
        if now != run.before.get(k):
            out.append(k)
    return out


def _work(run: Run) -> None:
    locked = False
    try:
        if run.aura and run.mode == "edit":
            locked = _wait_lock(run)
            if not locked:
                if run.cancelled:
                    _update(run.id, error="cancelado antes de empezar", ended=_now())
                    run.emit("cancelled", f"Cancelé {run.name} (no había empezado).")
                    run.set_state("cancelled", result="cancelado")
                else:
                    err = (run.result or {}).get("error") or "no pude tomar el cerrojo de mi código"
                    _update(run.id, error=err, ended=_now())
                    run.emit("failed", f"{run.name.capitalize()} no empezó: {err}.", error=err)
                    run.set_state("failed", result=err)
                return
            threading.Thread(target=_keep_lock, args=(run,), daemon=True, name=f"aura-lock-{run.id}").start()
        if run.aura:  # after the lock: whatever another writer finished is the baseline, not ours
            run.before = snapshot(run.id)
            _update(run.id, data={**_row_data(run.id), "files": len(run.before)})
        else:
            run.before = _scan(run.cwd)
        rc = 0
        for i, plan in enumerate(run.chain):
            run.plan = plan
            rc = _launch(run)
            if run.cancelled:
                break
            touched = bool(_mine_changed(run)) if run.aura else _state_now(run) != run.before
            failed = not (rc == 0 and (run.result or {}).get("subtype") == "success"
                          and not (run.result or {}).get("is_error"))
            limited = failed and _limit_hit(run, rc)
            if limited:
                _mark_limited(run.provider, None, "avisó de límite")
            # fall back down the list only when this one could not even work (limit / paid key) and changed nothing
            if failed and (limited or run.aborted) and not touched and i + 1 < len(run.chain):
                nxt = run.chain[i + 1]
                run.emit("fallback", f"{run.agent} no pudo ({(run.result or {}).get('error') or 'límite'}); sigo con "
                                     f"{LABEL.get(nxt['provider'], nxt['provider'])}.", next=nxt["provider"])
                continue
            break
        _finish(run, rc)
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"
        LOG("run:", msg)
        _update(run.id, error=msg, ended=_now())
        run.emit("failed", f"{run.name.capitalize()} falló: {msg[:120]}", error=msg)
        run.set_state("failed", result=msg)
    finally:
        if locked:
            release_lock(run.lock_owner)


# ------------------------------------------------------------------ edit lock (one writer of Aura's code at a time)

def lock_path() -> Path:
    return CODE / ".aura-edit.lock"


def _pid_alive(pid) -> bool:
    if WINDOWS:  # OpenProcess + GetExitCodeProcess: os.kill(pid, 0) would TERMINATE the process here
        return proc_win.alive(pid)
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except (PermissionError, ValueError, TypeError, OverflowError):
        return True  # exists (another user's) or unknown: assume alive, the expiry still frees it


def lock_info() -> dict | None:
    """Who holds the edit lock of Aura's code: {"owner", "pid", "host", "since", "expires", "what"} or None
    (free, expired, or its process on this machine is gone)."""
    try:
        # Windows: read sharing delete, so the holder's refresh (os.replace) never fails because we are reading
        d = json.loads(proc_win.read_shared(lock_path()) if WINDOWS else lock_path().read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or float(d.get("expires") or 0) < _now():
        return None
    if d.get("pid") and d.get("host", socket.gethostname()) == socket.gethostname() and not _pid_alive(d["pid"]):
        return None
    return d


def acquire_lock(owner: str, minutes: float = 30, what: str = "", pid="self") -> tuple[bool, dict | None]:
    """Take (or refresh, if already ours) the edit lock. -> (ok, holder when refused). Atomic (O_EXCL).
    pid: "self" (this process: the lock dies with it), a pid, or None (only the expiry frees it)."""
    f = lock_path()
    rec = {"owner": owner, "pid": os.getpid() if pid == "self" else pid, "host": socket.gethostname(),
           "since": _now(), "expires": _now() + minutes * 60, "what": what[:200]}
    for _ in range(3):
        cur = lock_info()
        if cur and cur.get("owner") != owner:
            return False, cur
        if cur:  # ours: refresh
            rec["since"] = cur.get("since", rec["since"])
            tmp = f.with_name(f.name + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(rec))
            _replace(tmp, f)
            return True, None
        try:  # free or stale
            if f.exists():
                if lock_info() is not None or _being_written(f):  # someone just took it (maybe half written): again
                    time.sleep(0.05)
                    continue
                f.unlink()
            fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue  # someone was faster: look again
        except OSError as exc:
            if WINDOWS and isinstance(exc, PermissionError):  # someone is writing or reading it right now
                time.sleep(0.05)
                continue
            LOG("lock:", exc)
            return False, {"owner": f"error: {exc}"}
        with os.fdopen(fd, "w") as fh:
            fh.write(json.dumps(rec))
        return True, None
    return False, lock_info()


def release_lock(owner: str) -> bool:
    """Free the lock if `owner` holds it (expired or not). Never frees someone else's."""
    try:
        if json.loads(proc_win.read_shared(lock_path()) if WINDOWS else lock_path().read_text()).get("owner") != owner:
            return False
        _retry(lock_path().unlink)
        return True
    except (OSError, ValueError, AttributeError):
        return False


def _being_written(f: Path) -> bool:
    """Before deleting a lock file that looked free: is it in fact held (read again, now complete) or still being
    written by the taker that just created it (empty / half written, a few seconds old)? Then it is not stale.
    (Every system: two takers could both win when one saw the other's half-written file as stale.)"""
    try:
        d = json.loads((proc_win.read_shared(f) if WINDOWS else f.read_bytes()) or b"null")
    except (OSError, ValueError):
        d = None
    if isinstance(d, dict) and d.get("owner"):
        dead = d.get("pid") and d.get("host", socket.gethostname()) == socket.gethostname() \
            and not _pid_alive(d["pid"])
        return float(d.get("expires") or 0) >= _now() and not dead
    try:
        return time.time() - f.stat().st_mtime < 5
    except OSError:
        return False


def _retry(fn, *args):
    """Windows: a file someone has open (a reader of the lock, an antivirus) cannot be replaced or deleted for a
    moment: retry briefly. Linux: once, as before."""
    for i in range(20 if WINDOWS else 1):
        try:
            return fn(*args)
        except PermissionError:
            if not WINDOWS or i == 19:
                raise
            time.sleep(0.05)


def _replace(src, dst) -> None:
    _retry(proc_win.replace if WINDOWS else os.replace, src, dst)


def _holder_text(h: dict | None) -> str:
    if not h:
        return "otro"
    return f"{h.get('owner') or 'otro'}" + (f": {h['what']}" if h.get("what") else "") + \
        f", hasta las {time.strftime('%H:%M', time.localtime(float(h.get('expires') or 0)))}"


def _wait_lock(run: Run) -> bool:
    """Before a sub-agent may edit Aura's code: take the edit lock, waiting (queued) while another writer holds
    it. False if cancelled or it waited too long."""
    t0, told = _now(), False
    while True:
        ok, holder = acquire_lock(run.lock_owner, SETTINGS["lock_ttl_min"], f"{run.name}: {run.reason}"[:200])
        if ok:
            if told:
                run.emit("resumed", f"El otro terminó: empiezo {run.name}.")
            return True
        if not told:
            told = True
            run.set_state("waiting", last="esperando a que acabe otro")
            run.emit("waiting", f"Hay otro trabajando en mi código ({_holder_text(holder)}); empiezo {run.name} "
                                f"cuando termine.", holder=holder)
        if run.cancelled:
            return False
        if _now() - t0 > SETTINGS["lock_wait_min"] * 60:
            run.result = {"is_error": True, "error": f"el otro no soltó mi código en {SETTINGS['lock_wait_min']} min"}
            return False
        time.sleep(SETTINGS["lock_poll_s"])


def _keep_lock(run: Run) -> None:
    """While the run lives: refresh the lock so it does not expire under a long job."""
    while run.state in ACTIVE and not run.cancelled:
        time.sleep(min(60.0, SETTINGS["lock_ttl_min"] * 30))
        if run.state in ACTIVE:
            acquire_lock(run.lock_owner, SETTINGS["lock_ttl_min"], f"{run.name}: {run.reason}"[:200])


def _grok_session_usage(session_id: str | None) -> dict | None:
    """Tokens and cost Grok recorded for one session (`grok usage <id>`; cost in USD ticks of 1e-10)."""
    exe = _exe(GROK_BIN, "~/.local/bin/grok")
    if not exe or not session_id:
        return None
    rc, out = _run([exe, "usage", session_id], 15)
    try:
        d = json.loads(out[out.index("{"):out.rindex("}") + 1])
    except ValueError:
        return None
    s = d.get("session") or {}
    ticks = s.get("costUsdTicks")
    return {"tokens_in": s.get("inputTokens"), "tokens_out": s.get("outputTokens"),
            "cache_read": s.get("cachedReadTokens"), "model_calls": s.get("modelCalls"), "turns": s.get("turnCount"),
            "model": s.get("primaryModelId"), "cost_usd_list": round(ticks / 1e10, 4) if ticks else None}


def _restore_mine(run: Run, paths: list[str]) -> tuple[list[str], list[str]]:
    """Restore only what the agent left as it left it; a file someone edited after the agent is not touched.
    -> (restored, kept because another writer changed it afterwards)."""
    keep = []
    for k in paths:
        if k in run.left:
            f = ROOT / k
            try:
                now = _sha(f.read_bytes()) if f.is_file() else None
            except OSError:
                now = "?"
            if now != run.left[k]:
                keep.append(k)
    return _restore(run.id, [k for k in paths if k not in keep]), keep


def _finish(run: Run, rc: int) -> None:
    res = run.result or {}
    ok_agent = (rc == 0 and res.get("subtype") == "success" and not res.get("is_error")) and not run.cancelled
    others: list[str] = []
    if run.aura:  # attribution: only what this agent touched; other writers' changes are reported, never undone
        _settle(run, everything=True)
        changed = _mine_changed(run)
        cur = _current()
        others = sorted(p for p in set(cur) | set(run.before) if p not in run.touched and cur.get(p) != run.before.get(p))
    else:
        now_files = _state_now(run)
        changed = sorted({p for p in set(now_files) | set(run.before) if now_files.get(p) != run.before.get(p)})
    if run.aura:
        after = {}
        for rel in changed:
            p = ROOT / rel
            after[rel] = p.read_bytes() if p.exists() else None
        if after:
            _save_versions(run.id, "after", after)
    usage_ = {"usage": res.get("usage"), "modelUsage": res.get("modelUsage"), "num_turns": res.get("num_turns"),
              "duration_ms": res.get("duration_ms"), "provider": run.provider, "model": run.plan.get("model"),
              "effort": run.plan.get("effort")}
    cost = res.get("total_cost_usd")
    if run.provider == "grok":
        gu = _grok_session_usage(run.session_id)
        if gu:
            usage_["grok"] = gu
            cost = gu.get("cost_usd_list")
    if run.provider == "agy":
        _cache.pop("agy_usage", None)  # the next headroom() reads it again
    summary = " ".join(str(res.get("result") or "").split())
    _update(run.id, ended=_now(), result=str(res.get("result") or "")[:4000], cost_usd=cost,
            usage=usage_, changed=changed[:500], provider=run.provider)
    restore = run.aura
    kept: list[str] = []

    def undo() -> list[str]:
        nonlocal kept
        if not (restore and changed):
            return []
        done, kept = _restore_mine(run, changed)
        return done

    def note() -> str:
        return ((f" No toqué {', '.join(kept[:5])}: alguien lo cambió después del agente." if kept else "")
                + (f" ({len(others)} archivos los cambió otro mientras tanto; no son de {run.tag}.)" if others else ""))
    if run.cancelled:
        restored = undo()
        _update(run.id, error="cancelado", checks={"restored": restored, "kept": kept, "others": others[:50]})
        run.emit("cancelled", f"Cancelé {run.name}" + (f" y deshice {len(restored)} cambios." if restored else ".")
                 + note(), restored=restored, kept=kept, others=others[:50])
        run.set_state("cancelled", result="cancelado")
        return
    if not ok_agent:
        err = res.get("error") or (res.get("result") if res.get("is_error") else None) or (
            f"{run.agent} terminó con {res['subtype']}" if res.get("subtype") not in (None, "success") else None) or \
            f"salió con código {rc}: {' | '.join(run.stderr[-3:]) or 'sin resultado'}"
        restored = undo()
        _update(run.id, error=str(err)[:1000], checks={"restored": restored, "kept": kept, "others": others[:50]})
        run.emit("failed", f"{run.name.capitalize()} no terminó bien ({str(err)[:100]})"
                 + (f"; deshice {len(restored)} archivos." if restored else ".") + note(), error=str(err)[:1000],
                 restored=restored, kept=kept, others=others[:50], result=summary[:1500])
        run.set_state("failed", result=str(err)[:300])
        return
    if run.aura or run.tests:
        run.state = "checking"
        run.emit("checking", f"Compruebo {len(changed)} archivos cambiados.", changed=changed[:50])
        store.task_state(run.tkey, "running", last="comprobando")
    bad = _compile(changed) if run.aura else {}
    tests = _run_tests(run) if not bad else []
    failed_tests = [t for t in tests if not t["ok"]]
    checks = {"compile": bad or "ok", "tests": tests, "others": others[:50]}
    if run.aura and (bad or (failed_tests and SETTINGS.get("revert_on_test_fail", True))):
        restored = undo()
        checks["kept"] = kept
        why = (f"no compila: {', '.join(bad)}" if bad else f"fallan {len(failed_tests)} pruebas: "
               + ", ".join(t["cmd"][:60] for t in failed_tests))
        checks["restored"] = restored
        _update(run.id, checks=checks, error=why)
        run.emit("reverted", f"{run.name.capitalize()} {why}; la deshice sola." + note(), checks=checks)
        run.set_state("reverted", result=why)
        return
    _update(run.id, checks=checks)
    word = "lista" if run.job == "mejora" else "listo"
    run.emit("finished", f"{run.name.capitalize()} {word} ({run.agent}): {summary[:220] or 'sin resumen'}",
             changed=changed[:50], cost_usd=cost, num_turns=res.get("num_turns"),
             needs_restart=bool(changed) and run.aura, checks=checks, result=summary[:1500], cwd=str(run.cwd),
             failed_tests=len(failed_tests))
    run.set_state("done", result=summary[:500] or "hecho")


def _row(imp: int) -> dict | None:
    rows = store.query("SELECT id, ts, reason, state, provider, model, effort, kind, job, cwd, session_id, started, "
                       "ended, result, cost_usd, changed, checks, error FROM improvements WHERE id = ?", (imp,))
    if not rows:
        return None
    r = rows[0]
    for k in ("changed", "checks"):
        if isinstance(r.get(k), str):
            try:
                r[k] = json.loads(r[k])
            except ValueError:
                pass
    return r


def _resolve(imp, job: str | None = None) -> int | None:
    if imp in (None, ""):
        rows = store.query("SELECT max(id) AS id FROM improvements" + (" WHERE coalesce(job, 'mejora') = ?"
                                                                       if job else ""), (job,) if job else ())
        return rows[0]["id"] if rows and rows[0]["id"] else None
    m = re.search(r"\d+", str(imp))
    return int(m.group()) if m else None


def status(imp=None, job: str | None = None) -> dict:
    imp = _resolve(imp, job)
    noun = "encargos" if job == "encargo" else "mejoras"
    if imp is None:
        return {"text": f"No hay {noun} todavía."}
    store.flush(1)
    r = _row(imp)
    if r is None:
        return {"text": f"No existe {imp}."}
    tag = f"{'e' if r.get('job') == 'encargo' else 'm'}{imp}"
    agent = LABEL.get(r.get("provider") or "", r.get("provider") or "?")
    run = RUNS.get(imp)
    if run and run.state in ACTIVE:
        r.update(state=run.state, last=run.last, edited=run.edited, secs=round(_now() - run.started))
        r["text"] = (f"{tag} ({run.agent}) en marcha hace {r['secs'] // 60} min ({run.state}); ahora: "
                     f"{run.last or '…'}; archivos tocados: {', '.join(run.edited[:8]) or 'ninguno aún'}.")
    else:
        word = {"done": "terminado", "failed": "fallido", "reverted": "deshecho", "cancelled": "cancelado",
                "running": "interrumpido (Aura se reinició)", "starting": "interrumpido"}.get(r["state"], r["state"])
        if r.get("job") != "encargo":  # la mejora
            word = re.sub(r"\b(terminad|fallid|cancelad|interrumpid)o\b", r"\1a", word).replace("deshecho", "deshecha")
        ch = r.get("changed") or []
        r["text"] = (f"{tag} {word} ({agent}): {r.get('reason')}. "
                     + (f"Cambió {', '.join(ch[:8])}{' …' if len(ch) > 8 else ''}. " if ch else "")
                     + (f"Carpeta: {r['cwd']}. " if r.get("job") == "encargo" and r.get("cwd") else "")
                     + (f"{(r.get('result') or '')[:600]} " if r["state"] == "done" else "")
                     + (f"Motivo: {r['error'][:160]}" if r.get("error") else ""))
    return r


def cancel(imp=None, job: str | None = None) -> str:
    imp = _resolve(imp, job) if imp else next((r.id for r in _active() if not job or r.job == job), None)
    run = RUNS.get(imp) if imp else None
    if not run or run.state not in ACTIVE:
        return f"{imp} no está en marcha." if imp else "No hay nada en marcha."
    run.cancelled = True
    _kill(run)
    return f"Cancelando {run.name}" + (" (deshago lo que haya cambiado)." if run.aura else ".")


def revert(imp=None, force: bool = False) -> str:
    """Put back the files as they were before improvement `imp`. Refuses (unless force) when a later change
    touched the same files, so a newer improvement is not silently undone."""
    imp = _resolve(imp, "mejora")
    r = _row(imp) if imp else None
    if not r:
        return "No encuentro esa mejora."
    if r.get("cwd") and not _is_aura(Path(r["cwd"])):
        return f"{imp} no cambió el código de Aura: no hay copia que restaurar."
    run = RUNS.get(imp)
    if run and run.state in ACTIVE:
        return f"La mejora m{imp} sigue en marcha: cancélala."
    changed = r.get("changed") or []
    if not changed:
        return f"La mejora m{imp} no cambió archivos."
    after = {x["path"]: x["sha"] for x in store.query(
        "SELECT path, sha FROM file_versions WHERE improvement = ? AND phase = 'after'", (imp,))}
    cur = _current()
    moved = [p for p in changed if cur.get(p) != after.get(p)]
    if moved and not force:
        return (f"Desde la mejora m{imp} cambiaron también {', '.join(moved)}; si la revierto pierdo esos cambios. "
                "Pídemelo con forzar.")
    restored = _restore(imp, changed)
    snap = {}
    for rel in restored:
        p = ROOT / rel
        snap[rel] = p.read_bytes() if p.exists() else None
    if snap:
        _save_versions(imp, "reverted", snap)
    _update(imp, state="reverted")
    store.event("improvement", {"id": imp, "ev": "reverted", "restored": restored, "manual": True},
                f"[reverted] mejora m{imp} revertida: {', '.join(restored)}", task=f"mejora:{imp}")
    return f"Revertí la mejora m{imp}: {', '.join(restored) or 'nada que cambiar'}. Reinicia Aura para aplicarlo."


def list(n: int = 10, job: str | None = "mejora") -> list[dict]:  # noqa: A001  (the contract's name)
    rows = store.query("SELECT id, datetime(ts, 'unixepoch', 'localtime') AS time, state, reason, provider, model, "
                       "coalesce(job, 'mejora') AS job, cost_usd, changed FROM improvements "
                       + ("WHERE coalesce(job, 'mejora') = ? " if job else "") + "ORDER BY id DESC LIMIT ?",
                       ((job, int(n)) if job else (int(n),)))
    for r in rows:
        run = RUNS.get(r["id"])
        if run and run.state in ACTIVE:
            r["state"] = run.state
    return rows


def active_rows() -> list[dict]:
    """Running mejoras and encargos in the shape of tasks.Task.row(), for [Tareas ahora] and the UI."""
    return [{"id": r.tag, "state": "running", "text": f"{r.job} ({r.agent}): {r.reason}", "hands": False,
             "last": r.last, "kind": r.job} for r in _active()]


# ------------------------------------------------------------------ deciding when to improve (no LLM)

RX_EXPLICIT = re.compile(r"\b(mej[oó]rate|arr[eé]glate|arregla tu c[oó]digo|aprende a|deber[ií]as (?:poder|saber)|"
                         r"no sabes (?:hacer|c[oó]mo)|mejora (?:eso|esto|tu)|automej[oó]r)", re.I)


def _fmt_ev(r: dict) -> str:
    t = time.strftime("%m-%d %H:%M:%S", time.localtime(r["ts"]))
    data = r.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            pass
    extra = ""
    if isinstance(data, dict) and data.get("args"):
        extra = f" args={json.dumps(data['args'], ensure_ascii=False)[:200]}"
    return f"- #{r['id']} {t} {r['kind']} {r.get('task') or ''}: {' '.join(str(r.get('text') or '').split())[:400]}{extra}"


def _trail(task: str, limit: int = 40) -> list[str]:
    rows = store.query("SELECT id, ts, kind, task, text, data FROM events WHERE task = ? AND kind != 'llm_call' "
                       "ORDER BY id LIMIT ?", (task, limit))
    return [_fmt_ev(r) for r in rows]


def evidence(hours: float = 24, limit: int = 12) -> str:
    """Recent failures, loops and corrections, as exact events from the DB (for a brief)."""
    since = _now() - hours * 3600
    rows = store.query("SELECT id, ts, kind, task, text, data FROM events WHERE ts >= ? AND ("
                       "(kind = 'tool' AND json_extract(data, '$.ok') = 0) OR kind IN ('error', 'correction') OR "
                       "(kind = 'task_state' AND json_extract(data, '$.state') = 'failed')) "
                       "AND coalesce(task, '') NOT LIKE 'mejora:%' AND coalesce(task, '') NOT LIKE 'encargo:%' "
                       "ORDER BY id DESC LIMIT ?", (since, limit))
    return "\n".join(_fmt_ev(r) for r in reversed(rows))


def should_improve(hours: float = 24, now: float | None = None) -> dict | None:
    """A proposed improvement (reason + brief with the exact events) or None. Cheap: a few indexed SQL queries."""
    now = now or _now()
    since = now - hours * 3600
    if any(r.aura for r in _active()) or lock_info():  # we or another writer are changing her code
        return None
    last = store.query("SELECT max(coalesce(ended, ts)) AS t FROM improvements WHERE coalesce(job, 'mejora') = "
                       "'mejora'")[0]["t"]
    if last and now - last < SETTINGS["cooldown_min"] * 60:
        return None
    done_sigs = store.kv_get("mejora_sigs") or {}
    cands: list[tuple[int, str, str, list[dict]]] = []  # (priority, signature, reason, events)

    # 1. explicit request in what the user said
    for r in store.query("SELECT id, ts, kind, task, text, data FROM events WHERE kind = 'utterance' AND ts >= ? "
                         "ORDER BY id DESC LIMIT 200", (since,)):
        if r.get("text") and RX_EXPLICIT.search(r["text"]):
            cands.append((0, f"pedido:{r['id']}", f"el usuario lo pidió: «{r['text'][:100]}»", [r]))
            break
    # 2. the same tool failing for the same target >= 2 times (and not working since)
    groups: dict[tuple, list] = {}
    for r in store.query("SELECT id, ts, kind, task, text, data, json_extract(data, '$.name') AS name, "
                         "json_extract(data, '$.target') AS target, json_extract(data, '$.ok') AS ok FROM events "
                         "WHERE kind = 'tool' AND ts >= ? ORDER BY id", (since,)):
        key = (r["name"], store.norm(r["target"] or ""))
        if r["ok"] == 0:
            groups.setdefault(key, []).append(r)
        elif key in groups:
            groups[key] = []  # it worked afterwards
    for (name, target), evs in groups.items():
        if len(evs) >= 2:
            cands.append((1, f"tool:{name}:{target}", f"{name} falló {len(evs)} veces con «{target or '(sin destino)'}»",
                          evs))
    # 3. loop guard / engine errors
    errs = store.query("SELECT id, ts, kind, task, text, data FROM events WHERE kind = 'error' AND ts >= ? AND "
                       "(json_extract(data, '$.what') IN ('loop', 'bucle') OR text LIKE '%bucle%') ORDER BY id",
                       (since,))
    if errs:
        cands.append((2, f"loop:{store.norm(errs[-1].get('text') or '')[:60]}",
                      f"el freno de bucles saltó {len(errs)} {'vez' if len(errs) == 1 else 'veces'}", errs))
    # 4. corrections from the user
    cors = store.query("SELECT id, ts, kind, task, text, data FROM events WHERE kind = 'correction' AND ts >= ? "
                       "ORDER BY id", (since,))
    if len(cors) >= 2:
        cands.append((3, f"corr:{cors[-1]['id']}", f"el usuario me corrigió {len(cors)} veces", cors))
    cands = [c for c in cands if c[1] not in done_sigs]
    if not cands:
        return None
    cands.sort(key=lambda c: c[0])
    prio, sig, reason, evs = cands[0]
    lines = [f"# Mejora de Aura: {reason}", "",
             "## Evidencia: eventos exactos de la base de datos de Aura (~/.local/share/aura/aura.db)",
             *[_fmt_ev(e) for e in evs[-12:]]]
    tasks = []
    for e in evs:
        if e.get("task") and e["task"] not in tasks and not str(e["task"]).startswith(("mejora:", "encargo:")):
            tasks.append(e["task"])
    for t in tasks[-2:]:
        lines += ["", f"## Trayectoria completa de la tarea {t}", *_trail(t)]
    shown = {e["id"] for e in evs[-12:]}
    other = "\n".join(ln for ln in evidence(hours).splitlines() if int(ln.split()[1][1:]) not in shown)
    if other:
        lines += ["", "## Otros fallos recientes (contexto)", other]
    lines += ["", "## Qué hacer",
              "Encuentra por qué pasa y arréglalo en el código de Aura (aura/). Si es un fallo de una herramienta "
              "con un destino concreto, haz que la herramienta lo resuelva de forma general (no solo ese caso).",
              f"Más detalle: `python3 aura/store.py task {tasks[-1]}`" if tasks else ""]
    return {"signature": sig, "reason": reason, "brief": "\n".join(lines), "events": [e["id"] for e in evs],
            "priority": prio}


def mark_handled(signature: str) -> None:
    sigs = store.kv_get("mejora_sigs") or {}
    sigs[signature] = _now()
    store.kv_set("mejora_sigs", sigs)


def start_proposal(p: dict, on_event=None, auto: bool = False) -> int:
    """Start what should_improve() proposed (and never propose the same thing again)."""
    imp = start(p["brief"], p["reason"], on_event=on_event, auto=auto)
    mark_handled(p["signature"])
    return imp


def can_autostart() -> tuple[bool, str]:
    """For mode "auto": Aura may start an improvement alone only with clear membership margin."""
    return budget_ok(auto=True)


def decide(mode: str = "normal") -> dict:
    """One call for MOTOR after a task fails (or every few idle minutes): what to do about self-improvement.
    -> {"action": "start" | "propose" | "none", "proposal": {...} | None, "why": str}
    manual: never on her own (only when the user asks: tool `mejora`); normal: propose (ask the user);
    auto: start alone if the membership has clear margin (announce it in one sentence), else propose."""
    if mode == "manual":
        return {"action": "none", "proposal": None, "why": "modo manual"}
    p = should_improve()
    if not p:
        return {"action": "none", "proposal": None, "why": "nada que mejorar"}
    if mode == "auto":
        ok, why = can_autostart()
        if ok:
            return {"action": "start", "proposal": p, "why": why}
        return {"action": "propose", "proposal": p, "why": why}
    ok, why = budget_ok()
    return {"action": "propose" if ok else "none", "proposal": p, "why": why}


def recover() -> list[str]:
    """At startup: improvements left running by a previous Aura (it was restarted or crashed). Stops a leftover
    sub-agent, undoes its changes if they do not compile, marks it interrupted. Also records the crashes and
    tracebacks of the previous runs (self_tools.crash_scan over the rotated gui.log.N). Returns what it did."""
    out = []
    try:
        import self_tools
        out += self_tools.crash_scan()
    except Exception as exc:  # noqa: BLE001
        LOG("crash_scan:", exc)
    for r in store.query("SELECT id, pid, coalesce(job, 'mejora') AS job, cwd FROM improvements "
                         "WHERE state IN ('starting', 'waiting', 'running', 'checking')"):
        imp, pid = r["id"], r["pid"]
        if imp in RUNS:
            continue
        if pid and not WINDOWS:  # Windows: its kill-on-close job died with the previous Aura (nothing to stop)
            try:
                os.killpg(int(pid), signal.SIGTERM)
                out.append(f"{r['job']} {imp}: paré el proceso {pid}")
            except (ProcessLookupError, PermissionError, OSError):
                pass
        if r["job"] != "mejora" and not (r.get("cwd") and _is_aura(Path(r["cwd"]))):
            _update(imp, state="failed", ended=_now(), error="interrumpido (Aura se reinició)")
            store.task_state(f"{r['job']}:{imp}", "failed", result="interrumpido")
            out.append(f"e{imp}: interrumpido")
            continue
        before = {x["path"]: x["sha"] for x in store.query(
            "SELECT path, sha FROM file_versions WHERE improvement = ? AND phase = 'before'", (imp,))}
        # only what that agent touched (its file_edited / writing-command events), never other writers' work
        mine = set()
        for e in store.query("SELECT data FROM events WHERE task = ? AND kind IN ('improvement', 'encargo')",
                             (f"{r['job']}:{imp}",)):
            d = e["data"] if isinstance(e["data"], dict) else json.loads(e["data"] or "{}")
            if d.get("key"):
                mine.add(d["key"])
            mine.update(d.get("targets") or [])
        cur = _current()
        changed = sorted(k for k in mine if cur.get(k) != before.get(k) and (k in cur or k in before))
        bad = _compile(changed)
        restored = _restore(imp, [k for k in changed if k in before or k in cur]) if bad else []
        _update(imp, state="failed", ended=_now(), changed=changed,
                error="interrumpida (Aura se reinició)" + (f"; no compilaba: deshecha" if bad else ""))
        try:
            if (lock_info() or {}).get("owner") == f"aura-{r['job']}-{imp}":
                lock_path().unlink()  # its lock died with it
        except OSError:
            pass
        store.task_state(f"{r['job']}:{imp}", "failed", result="interrumpida")
        out.append(f"m{imp}: interrumpida" + (f", deshice {', '.join(restored)}" if restored else ""))
    return out


def failures_text(limit: int = 12, hours: float = 72) -> str:
    """Recent failed tasks / failing tool calls from the store (replaces the tasks.log scan)."""
    since = _now() - hours * 3600
    rows = store.query("SELECT key, text, state, result, created FROM tasks WHERE created >= ? AND key NOT LIKE "
                       "'mejora:%' AND key NOT LIKE 'encargo:%' AND (state = 'failed' OR key IN (SELECT DISTINCT task FROM events WHERE kind = "
                       "'tool' AND ts >= ? AND json_extract(data, '$.ok') = 0)) ORDER BY created DESC LIMIT ?",
                       (since, since, limit))
    out = []
    for r in reversed(rows):
        fails = store.query("SELECT text FROM events WHERE task = ? AND kind = 'tool' AND json_extract(data, '$.ok') = 0 "
                            "ORDER BY id LIMIT 4", (r["key"],))
        head = (f"=== {time.strftime('%m-%d %H:%M', time.localtime(r['created']))} [{r['key']}] «{r['text']}» → "
                f"{r['state']}: {(r['result'] or '')[:160]}")
        out.append("\n".join([head, *[f"  [FALLO] {f['text'][:300]}" for f in fails]]))
    return "\n\n".join(out) or "Sin fallos registrados."


# ------------------------------------------------------------------ self-location (the folder may move or be renamed)

def self_locate() -> dict:
    """At startup (cheap, never raises): where Aura lives now. Writes ~/.config/aura/location.json (root, python,
    venv) and points the menu launcher (~/.local/share/applications/aura.desktop) at
    <root>/aura/restart_aura.sh if the folder was moved or renamed.
    -> {"root", "moved_from", "fixed": [what it rewrote], "errors": [...]}"""
    home = Path.home()
    cfg = rutas.config("location.json")
    apps = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "applications"
    venv = ROOT / ".venv"
    restart = CODE / ("arrancar.py" if WINDOWS else "restart_aura.sh")
    out: dict = {"root": str(ROOT), "moved_from": None, "fixed": [], "errors": []}
    loc = {"root": str(ROOT), "code": str(CODE), "python": SYS_PY if os.path.exists(SYS_PY) else sys.executable,
           "venv": str(venv) if venv.is_dir() else None,
           "venv_python": (str(rutas.VENV_PY) if rutas.VENV_PY.exists() else None) if WINDOWS else
           (str(venv / "bin" / "python") if (venv / "bin" / "python").exists() else None),
           "restart": str(restart), "db": str(store.DB_PATH)}
    try:
        old = json.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}
    except (OSError, ValueError):
        old = {}
    prev_root = old.get("root")
    if prev_root and prev_root != str(ROOT):
        out["moved_from"] = prev_root
    if {k: old.get(k) for k in loc} != loc:
        try:
            cfg.parent.mkdir(parents=True, exist_ok=True)
            tmp = cfg.with_suffix(".tmp")
            tmp.write_text(json.dumps({**loc, "updated": _now()}, ensure_ascii=False, indent=1), encoding="utf-8")
            _replace(tmp, cfg)
            out["fixed"].append(str(cfg))
        except OSError as exc:
            out["errors"].append(f"location.json: {exc}")
    # menu launcher
    desk = apps / "aura.desktop"
    if desk.exists() and not WINDOWS:  # Windows: the Start menu shortcut is the installer's (install.ps1)
        try:
            txt = desk.read_text()
            want = f'Exec={_desktop_quote(str(restart))}'
            new = re.sub(r"(?m)^Exec=.*$", want, txt, count=1) if re.search(r"(?m)^Exec=", txt) else \
                txt.rstrip("\n") + "\n" + want + "\n"
            if new != txt:
                tmp = desk.with_suffix(".tmp")
                tmp.write_text(new)
                os.replace(tmp, desk)
                out["fixed"].append(str(desk))
        except OSError as exc:
            out["errors"].append(f"aura.desktop: {exc}")
    if out["moved_from"] or out["fixed"]:
        store.event("system", {"ev": "self_locate", **out}, f"Aura está en {ROOT}"
                    + (f" (antes {out['moved_from']})" if out["moved_from"] else "")
                    + (f"; actualicé {len(out['fixed'])} rutas" if out["fixed"] else ""))
    return out


def _desktop_quote(path: str) -> str:
    """Exec= value per the Desktop Entry spec (quoted only when needed)."""
    if re.fullmatch(r"[\w./\-+]+", path):
        return path
    return '"' + re.sub(r'(["`$\\])', r"\\\1", path) + '"'


# ------------------------------------------------------------------ tools

def R(text: str, ok: bool = True, **kw) -> dict:
    return {"text": text, "ok": ok, **kw}


def _yes(v) -> bool:
    return str(v or "").strip().lower() in ("si", "sí", "true", "1", "yes")


def _who(a: dict) -> tuple[str | None, str | None]:
    """(provider asked for in the tool call or None, error sentence)."""
    raw = (a.get("proveedor") or a.get("agente") or "").strip()
    if not raw:
        return None, None
    p = norm_provider(raw)
    if not p:
        return None, f"No conozco el agente «{raw}». Conozco: Claude, Grok, Antigravity."
    if p not in RUNNERS:
        return None, f"{LABEL.get(p, p)} no está instalado o no sé usarlo para esto (sé: " \
                     f"{', '.join(LABEL[x] for x in RUNNERS)})."
    return p, None


def _started_text(n: int, prefix: str) -> str:
    run = RUNS.get(n)
    if not run:
        return f"{prefix} {n}."
    note = (_row_data(n).get("pref_note") or "")
    held = lock_info() if run.aura and run.mode == "edit" else None
    if held and held.get("owner") != run.lock_owner:
        note = (note + "; " if note else "") + f"hay otro trabajando en mi código ({_holder_text(held)}): empiezo " \
                                               f"cuando termine"
    return (f"{prefix} {run.tag} a {run.agent} ({run.plan.get('model') or 'modelo por defecto'}, "
            f"{'solo lectura' if run.mode == 'plan' else 'puede editar'})"
            + (" en mi propio código, con copia y vuelta atrás si algo falla" if run.aura else f" en {run.cwd}")
            + (f". Ojo: {note}" if note else "") + ". Te aviso al terminar.")


def _row_data(n: int) -> dict:
    try:
        d = store.query("SELECT data FROM improvements WHERE id = ?", (n,))[0]["data"] or {}
        d = json.loads(d) if isinstance(d, str) else d
        return d if isinstance(d, dict) else {}
    except (IndexError, ValueError, TypeError):
        return {}


def mejora_tool(a: dict) -> dict:
    acc = store.norm(a.get("accion") or "estado")
    imp = a.get("id")
    who, err = _who(a)
    if err:
        return R(err, False)
    if acc.startswith("inic") or acc.startswith("empez"):
        pedido = (a.get("pedido") or "").strip()
        if not pedido:
            p = should_improve()
            if not p:
                return R("Falta el pedido (no veo fallos repetidos que arreglar).", False)
            try:
                n = start(p["brief"], p["reason"], provider=who)
                mark_handled(p["signature"])
            except RuntimeError as exc:
                return R(str(exc), False)
            return R(_started_text(n, "Empecé la mejora"))
        ev = evidence(24)
        brief = f"# Lo que pide el usuario\n{pedido}\n" + (
            f"\n## Fallos recientes de Aura (eventos exactos de su base de datos)\n{ev}\n" if ev else "")
        try:
            n = start(brief, pedido[:160], provider=who)
        except RuntimeError as exc:
            return R(str(exc), False)
        return R(_started_text(n, "Empecé la mejora"))
    if acc.startswith("cancel"):
        return R(cancel(imp, "mejora"))
    if acc.startswith("revert") or acc.startswith("deshac"):
        return R(revert(imp, force=_yes(a.get("forzar"))))
    if acc.startswith("list"):
        rows = list(5)
        if not rows:
            return R("No hay mejoras todavía.")
        return R("\n".join(f"m{r['id']} {r['time']} {r['state']} ({r.get('provider') or '?'}): {r['reason'][:80]}"
                           for r in rows))
    return R(status(imp, "mejora").get("text", ""))


def encargo_tool(a: dict) -> dict:
    acc = store.norm(a.get("accion") or "estado")
    if acc.startswith("prefer"):  # "prefiero Claude": persists for every later job (not just one)
        return R(set_preferred(a.get("proveedor") or a.get("agente") or a.get("pedido"), "herramienta"))
    who, err = _who(a)
    if err:
        return R(err, False)
    imp = a.get("id") or (a.get("pedido") if re.fullmatch(r"\s*[eEmM]?\d+\s*", str(a.get("pedido") or "")) else None)
    if acc.startswith("inic") or acc.startswith("empez"):
        pedido = (a.get("pedido") or "").strip()
        if not pedido:
            return R("Falta el pedido.", False)
        tipo = (a.get("tipo") or "").strip() or None
        try:
            n = delegate(pedido, a.get("carpeta") or None, tipo, provider=who)
        except RuntimeError as exc:
            return R(str(exc), False)
        run = RUNS[n]
        lead = "Es sobre mi propio código: lo hago como mejora" if run.job == "mejora" else "Encargo"
        return R(_started_text(n, lead), id=run.tag, cwd=str(run.cwd), provider=run.provider)
    if acc.startswith("cancel"):
        return R(cancel(imp, "encargo"))
    if acc.startswith("list"):
        rows = list(5, job="encargo")
        if not rows:
            return R("No hay encargos todavía.")
        return R("\n".join(f"e{r['id']} {r['time']} {r['state']} ({r.get('provider') or '?'}): {r['reason'][:80]}"
                           for r in rows))
    return R(status(imp, "encargo").get("text", ""))


def uso_tool(a: dict) -> dict:
    return R(usage(probe=_yes(a.get("actualizar")))["texto"])


def P(**props):
    req = [k for k, v in props.items() if not v.startswith("?")]
    out = {k: ({"type": "string", "description": v.lstrip("?")} if v.lstrip("?") else {"type": "string"})
           for k, v in props.items()}
    sch = {"type": "object", "properties": out}
    if req:
        sch["required"] = req
    return sch


# Kept short: sent (and paid) on every model call.
TOOLS = {
    "mejora": (mejora_tool, "Mejora tu código con un agente de la membresía (en segundo plano; se deshace si falla).",
               P(accion="iniciar|estado|cancelar|revertir|lista", pedido="?", id="?", proveedor="?")),
    # Small: estado/cancelar take the id ("e4") in pedido; tipo (free text) is accepted but the router guesses it;
    # preferir + proveedor persists the user's choice ("prefiero Claude"), proveedor alone is for this job only.
    "encargo": (encargo_tool, "Delega código o investigación a un agente.",
                P(accion="iniciar|estado|cancelar|lista|preferir", pedido="?", carpeta="?", proveedor="?")),
    "uso_membresia": (uso_tool, "Cuánto queda de cada membresía (Claude, Grok, Antigravity).", P(actualizar="?si")),
}


if __name__ == "__main__":  # the edit lock, for agents working on Aura's code from outside (see AGENTS.md)
    _a = sys.argv[1:]
    if _a[:1] == ["lock"] and len(_a) >= 2:
        _ok, _h = acquire_lock(_a[1], float(_a[2]) if len(_a) > 2 else 30, " ".join(_a[3:]),
                               pid=int(os.environ["AURA_LOCK_PID"]) if os.environ.get("AURA_LOCK_PID") else None)
        print("ok" if _ok else f"ocupado: {json.dumps(_h, ensure_ascii=False)}")
        sys.exit(0 if _ok else 1)
    if _a[:1] == ["unlock"] and len(_a) >= 2:
        print("ok" if release_lock(_a[1]) else "no era tuyo (o no había cerrojo)")
        sys.exit(0)
    if _a[:1] == ["lock-status"]:
        print(json.dumps(lock_info(), ensure_ascii=False) if lock_info() else "libre")
        sys.exit(0)
    print("uso: python3 aura/mejoras.py lock <dueño> [minutos] [qué] | unlock <dueño> | lock-status")
    sys.exit(2)
