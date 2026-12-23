"""Gmail in bulk: every mail of a search to the bin in few calls, back again, and what is said when some are left. A fake account.
Also the loop guard: three different mails to the bin are three things done; the same look three times is a loop."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from conectores import nativos as nv  # noqa: E402

MAL = []


def check(name, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {extra}"), flush=True)
    ok or MAL.append(name)


class R:
    ok, status = True, 200


class C:
    def __init__(self, n):
        self.ids, self.post, self.get = [f"m{i}" for i in range(n)], [], []

    def json(self, met, url, params=None, json_body=None, **k):
        self.get.append(params)
        i = int(params.get("pageToken") or 0)
        return {"messages": [{"id": x} for x in self.ids[i:i + 500]], **({"nextPageToken": str(i + 500)} if i + 500 < len(self.ids) else {})}

    def pedir(self, met, url, json_body=None, **k):
        self.post.append((url, json_body))
        return R()


c = C(1230)
r = nv.gm_papelera(c, {"q": "in:inbox category:promotions"})
check("1230 mails in two calls, none left out", r.startswith("1230 a la papelera") and [len(b["ids"]) for _u, b in c.post] == [1000, 230] and c.post[0][1]["addLabelIds"] == ["TRASH"], (r, len(c.post)))
c = C(nv.TOPE + 700)
r = nv.gm_papelera(c, {"q": "older_than:1y"})
check("too many: it says there are more", r.startswith(str(nv.TOPE)) and "Quedan más" in r, r)
c = C(0)
check("nothing found: nothing moved, and it says so", "no moví nada" in nv.gm_papelera(c, {"q": "x"}) and not c.post)
c = C(0)
check("one, or a few by id", nv.gm_papelera(c, {"id": "a1"}).startswith("1 ") and nv.gm_papelera(c, {"ids": ["a", "b"]}).startswith("2 ") and not c.get)
c = C(3)
check("spam: Gmail hides it unless asked", nv.gm_papelera(c, {"q": "in:spam"}).startswith("3 ") and c.get[0].get("includeSpamTrash") == "true", c.get)
c = C(3)
check("and back to the inbox", nv.gm_recuperar(c, {"q": "in:trash from:x"}).startswith("3 de vuelta") and c.post[0][1] == {"ids": ["m0", "m1", "m2"], "addLabelIds": ["INBOX"], "removeLabelIds": ["TRASH"]}, c.post)
import engine  # noqa: E402

e = engine.Engine.__new__(engine.Engine)
e._safe_cmd = lambda *_a: False
check("the bin changes things, a search does not", e._cambia("conector", {"servicio": "gmail", "accion": "papelera", "args": '{"id": "1"}'}) and not e._cambia("conector", {"servicio": "gmail", "accion": "buscar", "args": "{}"})
      and not e._cambia("leer", {}))
print("FAILS:", len(MAL))
sys.exit(bool(MAL))
