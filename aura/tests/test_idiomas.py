"""The language is never hardcoded: settings/locale, hearing model, voice code, quick replies, fixed lines.
No network, no mic. The measured language head runs only when the local e5 model is installed."""
import json
import os
import re
import string
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

TMP = Path(tempfile.mkdtemp(prefix="aura-idiomas-"))
os.environ.update(AURA_DB=str(TMP / "aura.db"), XDG_CONFIG_HOME=str(TMP / "conf"), APPDATA=str(TMP / "conf"), AURA_INTENT_DIR=str(TMP / "intent"),
                  LANG="es_CO.UTF-8", LC_ALL="", LC_MESSAGES="")
os.environ.pop("AURA_LANGUAGES", None)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import idioma  # noqa: E402
import intent  # noqa: E402
import textos  # noqa: E402
import tts  # noqa: E402

fails = 0


def check(what, got, want=True):
    global fails
    if got != want:
        fails += 1
        print("[FAIL]", what, "->", repr(got), "wanted", repr(want))


def speak(*langs):
    idioma.reset()
    intent.LAST_LANG = ""
    if langs:
        idioma.set_configured(list(langs))


# settings and locale
check("locale", idioma.system_language(), "es")
check("default", idioma.configured(), ["es"])
(TMP / "conf/aura").mkdir(parents=True)
(TMP / "conf/aura/ui.json").write_text(json.dumps({"idiomas": ["en-US", "fr", "en"]}))
idioma.reset()
check("ui.json", idioma.configured(), ["en", "fr"])
os.environ["AURA_LANGUAGES"] = "de"
idioma.reset()
check("env for workers", idioma.configured(), ["de"])
os.environ.pop("AURA_LANGUAGES")
(TMP / "conf/aura/ui.json").unlink()
os.environ["LANG"] = "ja_JP.UTF-8"
idioma.reset()
check("japanese locale", idioma.configured(), ["ja"])
os.environ["LANG"] = "es_CO.UTF-8"
idioma.reset()

# hearing: what is installed, nothing downloaded
E = idioma.ear_choice
check("es as today", E(["es"], True, True), ("canary", "es"))
check("fr canary", E(["fr"], True, True), ("canary", "fr"))
check("es+en: canary main, cloud hears all", E(["es", "en"], True, True), ("canary", "es"))
check("pt cloud, never parakeet", E(["pt"], True, True), ("cloud", ""))
check("ja cloud", E(["ja"], True, True), ("cloud", ""))
check("ja+es cloud", E(["ja", "es"], True, True), ("cloud", ""))
check("ja+es no key", E(["ja", "es"], True, False), ("canary", "es"))
kind, why = E(["ja"], True, False)
check("says what is missing", (kind, "japonés" in why, "GEMINI_API_KEY" in why), ("none", True, True))
check("spanish cloud hint unchanged", idioma.cloud_hint(["es"]), "habla español; puede mezclar palabras en inglés")
check("german hint", "alemán" in idioma.cloud_hint(["de"]))
speak("es")
check("noise in other alphabet", idioma.foreign_script("продолжение следует"))
check("spanish is fine", idioma.foreign_script("¿qué tal, niño?"), False)

# language of a text
check("japanese script", idioma.decide("今何時ですか", None), "ja")
check("russian script", idioma.decide("который час", None), "ru")
check("unsure keeps", idioma.decide("ok", {"es": .3, "it": .6}), "es")
check("sure leaves", idioma.decide("what time is it", {"es": .05, "en": .95}), "en")
speak("nl")
check("language unknown to the head", idioma.decide("hoe laat is het", {"de": .5, "en": .4, "es": .1}), "")

# voice
cls = next(c for c in vars(tts).values() if isinstance(c, type) and hasattr(c, "lang_code"))
for spoken, last, want in ((["es"], "", "es-US"), (["ja"], "", "ja-JP"), (["es"], "ko", "ko-KR"),
                           (["es"], "ca", ""), (["de"], "xx", "de-DE")):
    speak(*spoken)
    intent.LAST_LANG = last
    check(f"tts {spoken} {last}", cls.lang_code(SimpleNamespace(settings={})), want)

# quick replies only where there is a template
speak("es")
check("no french clock", intent.clock_reply("fr"), "")
check("no french date", intent.date_reply("fr"), "")
check("spanish clock", intent.clock_reply("es")[:4] in ("Es l", "Son "))

# catalogue
fields = lambda s: sorted(f for _, f, _, _ in string.Formatter().parse(s) if f)  # noqa: E731
for k, row in textos._T.items():
    check(f"{k}: six languages", len(row), 6)
    check(f"{k}: same fields", all(fields(x) == fields(row[0]) for x in row))
check("spanish source", textos.t("yes"), "¿Sí?")
check("follows the conversation", (speak("es"), setattr(intent, "LAST_LANG", "fr"), textos.t("yes"))[2], "Oui ?")
check("fallback english", textos.t("back", lang="ja"), "I'm back.")
speak("fr")
check("ui falls back to english", textos.ui("Abrir bóveda"), "Open vault")
speak("es")
check("ui spanish", textos.ui("Abrir bóveda"), "Abrir bóveda")
import router  # noqa: E402
speak("de")
check("router line", __import__("textos").t("self_manual").startswith("Nicht"))
# the model is told the language only when it is not the one of her own instructions (English asked, Spanish answered)
import idioma  # noqa: E402
import engine as motor  # noqa: E402
from types import SimpleNamespace as _NS  # noqa: E402
real_of, idioma.of_text = idioma.of_text, lambda t, wait=0: {"close it": "en", "ciérralo": "es", "what?": "en"}.get(t, "")
check("told: English", "contesta en inglés" in motor.Engine._en_su_idioma(_NS(text="close it", source="voice")), True)
check("told: under a Spanish header too", "contesta en inglés" in motor.Engine._en_su_idioma(
    _NS(text="[Mensaje de Claude Code, id 1. Contesta breve.] what?", source="claude")), True)
check("Spanish: nothing added", motor.Engine._en_su_idioma(_NS(text="ciérralo", source="voice")), "")
check("cannot tell: nothing added", motor.Engine._en_su_idioma(_NS(text="Grok Bot", source="voice")), "")
idioma.of_text = real_of
real_p = intent.language_probs
intent.language_probs = lambda t, wait=0: {"draw a circle in Blender": {"en": 0.65, "es": 0.18}, "Grok Bot": {"en": 0.6, "es": 0.3},
                                          "dibuja un círculo": {"es": 0.99, "pt": 0.01}}.get(t)
real_c, idioma.configured = idioma.configured, lambda: ["es"]
dice = lambda t: motor.Engine._en_su_idioma(_NS(text=t, source="voice"))  # noqa: E731
check("in doubt: she decides by the message", "Parece que te habla en inglés" in dice("draw a circle in Blender"), True)
check("a name alone: nothing added", dice("Grok Bot"), "")
check("surely Spanish: nothing added", dice("dibuja un círculo"), "")
check("detector not ready: nothing added", dice("open the door please"), "")
intent.language_probs, idioma.configured = real_p, real_c
# every Ajustes text that is a literal has its English
src = (HERE.parent / "aura_app.py").read_text()
a, b = src.index('section("IDIOMA")'), src.index("def _quota_line")
lit = r'(?:label|section|switch|combo|row)\(((?:\s*"(?:[^"\\]|\\.)*")+)'
missing = [s for s in ("".join(re.findall(r'"((?:[^"\\]|\\.)*)"', m)) for m in re.findall(lit, src[a:b]))
           if s and s not in textos._EN_UI and s != "Artemis"]
check("untranslated settings", missing, [])

# the language head, measured
speak("es")
if (intent.MODEL_DIR / "tokenizer.json").exists():
    intent.build(force=True)
    held = [json.loads(x) for f in ("intent_heldout.jsonl", "idioma_heldout.jsonl")
            for x in (HERE / f).read_text().splitlines() if x.strip()]
    h = intent._load_head()
    intent._State.head = h
    V = intent._embed_batch([r["t"] for r in held])
    P = [intent._lang_probs(((v - h["mu"]) / h["sd"] * intent.EMB_SCALE), h) for v in V]
    for lang, floor in (("es", .99), ("en", .98), ("pt", .9), ("fr", .85), ("de", .8), ("it", .8)):
        rows = [(r, p) for r, p in zip(held, P) if r["lang"] == lang]
        raw = sum(max(p, key=p.get) == lang for _, p in rows) / len(rows)
        speak("es", lang) if lang != "es" else speak("es")
        two = sum(idioma.decide(r["t"], p) == lang for r, p in rows) / len(rows)
        speak("es")
        out = [idioma.decide(r["t"], p) for r, p in rows]
        print(f"{lang}: {len(rows)} phrases, head {raw:.0%}; configured [es,{lang}] {two:.0%}; "
              f"only es: followed {sum(o == lang for o in out)}, wrong language {sum(o not in (lang, 'es') for o in out)}")
        check(f"accuracy {lang}", raw >= floor)
        if lang == "es":
            check("spanish never leaves", set(out), {"es"})
else:
    print("(e5 model not installed: language head not measured)")
print("FAILS:", fails)
sys.exit(1 if fails else 0)
