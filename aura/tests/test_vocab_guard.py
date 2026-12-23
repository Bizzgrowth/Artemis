"""The cloud transcriber's vocab hint must not swap a word the local transcript heard (20/12 11:32: «Dani»
came back as «Dayanne», a name in the hint list, and she talked about the wrong person)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aura_app import vocab_guard  # noqa: E402

V = "Artemis, Claude Code, Jonathan Contreras, Dayanne Rojas, BizzGrowth, Brave"
cases = [
    ("Ok, cierra esa pestaña y devuélvete al vídeo de Dayanne que ya lo tenemos abierto.",
     "Okay, ah, Artemis, cierra esa vesta, esa pestaña y devuélvete al vídeo de Dani, que ya lo tenemos abierto.",
     "vídeo de Dani que"),
    ("Escríbele a Dayanne Rojas", "Escríbele a Dayanne Rojas", "Dayanne Rojas"),  # really said: kept
    ("abre Brave", "abre brave", "abre Brave"),
    ("play the video from Dayanne", "play the video from Danny", "from Danny"),
    ("Hola Artemis", "", "Hola Artemis"),  # no local transcript: untouched
]
fails = 0
for cloud, local, want in cases:
    got = vocab_guard(cloud, local, V)
    ok = want in got
    fails += not ok
    print(("[ok]  " if ok else "[FAIL]"), got)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
