"""Chrome Web Store package: no "key" (a new item is refused with it), same files as the dev build, and Artemis's
native host accepts the store ID once browser_ext/ids.json has it."""
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import browser_build  # noqa: E402
import browser_install  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


out = Path("/tmp") / f"aura-tienda-test-{__import__('os').getpid()}"
res = browser_build.build(out)
with zipfile.ZipFile(res["chrome_store_zip"]) as z:
    m = json.loads(z.read("manifest.json"))
    names = set(z.namelist())
check("no key in the store manifest", "key" not in m)
check("description fits the store (<= 132)", len(m["description"]) <= 132, str(len(m["description"])))
check("has the scripts and icons", {"background.js", "content.js", "popup.html", "icons/128.png"} <= names)
dev = json.loads((res["chromium"] / "manifest.json").read_text())
check("dev build keeps its key (stable unpacked ID)", "key" in dev)

orig = browser_install.store_id
browser_install.store_id = lambda: "a" * 32
try:
    o = browser_install.host_manifest("chromium")["allowed_origins"]
    check("host accepts dev and store IDs", len(o) == 2 and f"chrome-extension://{'a' * 32}/" in o, str(o))
finally:
    browser_install.store_id = orig
check("without a store ID only the dev one", len(browser_install.host_manifest("chromium")["allowed_origins"]) == 1)
import shutil  # noqa: E402
shutil.rmtree(out, ignore_errors=True)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
