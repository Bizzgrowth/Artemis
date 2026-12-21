"""A provider that grants less than asked (Google's per-service checkboxes left unticked) must not count as connected.

Seen for real on 20/12: Calendar «connected» with only openid+email, and every call then failed with 403.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from conectores import nucleo as n  # noqa: E402

FAILS = 0


def check(name, ok, extra=""):
    global FAILS
    FAILS += 0 if ok else 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {extra}")


cal = n.servicio("gcalendar")
check("google: calendar unticked → denied", n._scopes_negados(cal, {"scope": "openid https://www.googleapis.com/auth/userinfo.email"}) == ["https://www.googleapis.com/auth/calendar.events"])
check("google: calendar ticked → ok", n._scopes_negados(cal, {"scope": "openid email https://www.googleapis.com/auth/calendar.events"}) == [])
check("no scope in the token → trusted", n._scopes_negados(cal, {}) == [])
ms = next((s for s in n.servicios() if s.get("proveedor") == "microsoft" and s.get("scopes")), None)
if ms:
    dado = " ".join(x.rsplit("/", 1)[-1] for x in ms["scopes"]) + " openid profile"
    check("microsoft: short scope names count as granted", n._scopes_negados(ms, {"scope": dado}) == [], ms["id"])
gh = n.servicio("github")
if gh and gh.get("scopes"):
    check("github: comma-separated grants", n._scopes_negados(gh, {"scope": ",".join(gh["scopes"])}) == [])
print("FAILS:", FAILS)
sys.exit(1 if FAILS else 0)
