"""Her voice is told the language he spoke last (20/12 12:02: the backup TTS model guessed and spoke English
or half English). voice.idiomas in settings overrides the regional variant."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import intent  # noqa: E402
import tts  # noqa: E402

cls = next(c for c in vars(tts).values() if isinstance(c, type) and hasattr(c, "lang_code"))
fails = 0
for last, settings, want in [("es", {}, "es-US"), ("en", {}, "en-US"), ("pt", {}, "pt-BR"),
                             ("", {}, "es-US"), ("es", {"voice": {"idiomas": {"es": "es-ES"}}}, "es-ES"),
                             ("xx", {}, "es-US")]:
    intent.LAST_LANG = last
    got = cls.lang_code(SimpleNamespace(settings=settings))
    ok = got == want
    fails += not ok
    print("[ok]  " if ok else "[FAIL]", last or "-", got)
print("FAILS:", fails)
sys.exit(1 if fails else 0)
