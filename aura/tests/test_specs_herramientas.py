"""Every tool the model sees has a real parameter schema: the late tools (navegador, medios, novedades,
aura_interfaz; conector from conectores) build theirs with desktop.P or their own. Until 1.5.0 the desktop modules did not re-export P, so those specs
went out with "parameters": null and the model called navegador with {} first on every browser task (one wasted
model call each). Also: the streamed tool call is assembled exactly as DeepSeek sends it (raw SSE captured in a
real run with `correr.py --real --depurar`), so a {} really is the model's, not ours.
No network, no desktop actions, no paid API. AURA_DB is a temp file.

Run: /usr/bin/python3 aura/tests/test_specs_herramientas.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.TemporaryDirectory()
os.environ["AURA_DB"] = str(Path(_tmp.name) / "aura.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import desktop  # noqa: E402
import engine  # noqa: E402

FAILS = 0


def check(name, cond, extra=""):
    global FAILS
    FAILS += not cond
    print(("[PASS] " if cond else "[FAIL] ") + name + (f"  {extra}" if extra else ""))


def register_late_tools() -> list[str]:
    """What the app registers at startup (aura_app), with the browser extension taken as connected."""
    import aura_browser
    import cambios
    import conectores
    import medios
    aura_browser.available = lambda fresh=False: True
    aura_browser.register(desktop)
    medios.register(desktop)
    conectores.register(desktop)
    cambios.register(desktop)
    names = ["navegador", "medios", "conector", "novedades"]
    try:  # whichever interface this Python can import (Qt everywhere, GTK on Linux)
        from ui_qt import interfaz
        interfaz.register(desktop, None)
        names.append("aura_interfaz")
    except Exception:  # noqa: BLE001
        try:
            import aura_ui
            aura_ui.register(desktop, None)
            names.append("aura_interfaz")
        except Exception:  # noqa: BLE001
            pass
    return names


def test_desktop_exports_p():
    check("desktop.P is the spec builder", getattr(desktop, "P", None) is not None)


def test_every_spec_has_parameters():
    names = register_late_tools()
    body = engine.Engine._body("deepseek-flash", {}, [{"role": "user", "content": "hola"}])
    specs = {s["function"]["name"]: s["function"] for s in body["tools"]}
    for n in names:
        check(f"{n} is in the request", n in specs)
    bad = [n for n, f in specs.items() if not isinstance(f.get("parameters"), dict)
           or f["parameters"].get("type") != "object"]
    check("every tool in the request has an object schema", not bad, str(bad))
    nav = (specs.get("navegador") or {}).get("parameters") or {}
    check("navegador requires accion", nav.get("required") == ["accion"], str(nav.get("required")))
    acc = ((nav.get("properties") or {}).get("accion") or {}).get("description", "")
    check("navegador's accion lists its actions", "leer" in acc and "pestañas" in acc, acc[:80])
    check("medios requires url", ((specs.get("medios") or {}).get("parameters") or {}).get("required") == ["url"])
    con = specs.get("conector") or {}
    check("conector: servicio, accion, args", set(((con.get("parameters") or {}).get("properties") or {})) ==
          {"servicio", "accion", "args"})
    check("conector: offered as a read tool that runs beside the hands", desktop.tool_class("conector") == "read"
          and "conector" in desktop.THREAD_SAFE)


def _chunk(delta: dict, finish=None, usage=None) -> bytes:
    ev = {"id": "x", "object": "chat.completion.chunk", "model": "deepseek-flash",
          "choices": [{"index": 0, "delta": delta, "logprobs": None, "finish_reason": finish}], "usage": usage}
    return ("data: " + json.dumps(ev, ensure_ascii=False) + "\n").encode()


def _stream(arg_pieces: list[str]) -> list[bytes]:
    """The shape DeepSeek streams (captured 2026-12-20): role, then the call with its name and arguments "", then
    the argument pieces, then finish_reason with the usage, then [DONE]."""
    out = [_chunk({"role": "assistant", "content": ""}),
           _chunk({"tool_calls": [{"index": 0, "id": "call_00_abc", "type": "function",
                                   "function": {"name": "navegador", "arguments": ""}}]})]
    out += [_chunk({"tool_calls": [{"index": 0, "function": {"arguments": p}}]}) for p in arg_pieces]
    out += [_chunk({"content": ""}, "tool_calls", {"prompt_tokens": 6118, "completion_tokens": 23}),
            b"data: [DONE]\n"]
    return out


def test_sse_assembly_as_deepseek_sends_it():
    msg = engine.read_sse(iter(_stream(["{\"", "acc", "ion", "\"", ": \"", "p", "est", "anas", "\"", "}"])))
    calls = msg.get("tool_calls") or []
    check("one call assembled", len(calls) == 1, str(calls))
    fn = calls[0]["function"] if calls else {}
    check("name kept from the first chunk", fn.get("name") == "navegador")
    check("argument pieces joined", json.loads(fn.get("arguments") or "null") == {"accion": "pestanas"},
          fn.get("arguments"))
    check("id kept", calls and calls[0]["id"] == "call_00_abc")
    check("usage read after finish_reason", msg.get("_usage", {}).get("prompt_tokens") == 6118)
    msg = engine.read_sse(iter(_stream(["{}"])))  # what the model sent while the spec had no parameters
    check("a {} from the model stays {} (nothing lost or invented)",
          msg["tool_calls"][0]["function"]["arguments"] == "{}")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"-- {name}")
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{name} raised {type(exc).__name__}: {exc}", False)
    print("FAILS:", FAILS)
    sys.exit(1 if FAILS else 0)
