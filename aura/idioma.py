"""The user's language, never hardcoded: system locale, the languages he set (ui.json "idiomas"), the language of
a text and the one the conversation is in now. No word lists: the OS locale, Unicode scripts and the language head
of intent.py (local e5). Stdlib only (the workers import it too)."""

from __future__ import annotations

import json
import os
import sys
import unicodedata
from pathlib import Path

# ISO 639-1 -> the name, in Spanish (for prompts and messages in Spanish).
NAMES = {
    "es": "español", "en": "inglés", "pt": "portugués", "fr": "francés", "de": "alemán", "it": "italiano",
    "ca": "catalán", "gl": "gallego", "eu": "euskera", "nl": "neerlandés", "sv": "sueco", "da": "danés",
    "nb": "noruego", "no": "noruego", "fi": "finés", "pl": "polaco", "cs": "checo", "sk": "eslovaco",
    "sl": "esloveno", "hr": "croata", "sr": "serbio", "bg": "búlgaro", "ro": "rumano", "hu": "húngaro",
    "el": "griego", "ru": "ruso", "uk": "ucraniano", "lt": "lituano", "lv": "letón", "et": "estonio",
    "mt": "maltés", "tr": "turco", "ar": "árabe", "he": "hebreo", "fa": "persa", "hi": "hindi", "bn": "bengalí",
    "ta": "tamil", "te": "telugu", "mr": "maratí", "ur": "urdu", "th": "tailandés", "vi": "vietnamita",
    "id": "indonesio", "ms": "malayo", "zh": "chino", "ja": "japonés", "ko": "coreano", "sw": "suajili",
    "tl": "filipino", "af": "afrikáans",
}
CANARY = ("en", "de", "es", "fr")  # Canary 180M flash: these only, and the language must be given
MODELS_DIR = Path.home() / ".local/share/aura/models"
# Unicode script (first word of a letter's name) -> languages written in it; anything else is Latin.
SCRIPTS = {"CYRILLIC": ("ru", "uk", "bg", "sr"), "GREEK": ("el",), "ARABIC": ("ar", "fa", "ur"), "HEBREW": ("he",),
           "DEVANAGARI": ("hi", "mr"), "BENGALI": ("bn",), "TAMIL": ("ta",), "TELUGU": ("te",), "THAI": ("th",),
           "HANGUL": ("ko",), "HIRAGANA": ("ja",), "KATAKANA": ("ja",), "CJK": ("zh", "ja")}
SURE, SURE_ALONE = 0.8, 0.95  # leaving his configured languages takes this confidence (2+ words / one word)

_cache: dict = {}


def code(tag: str) -> str:
    """'es_CO.UTF-8' / 'es-ES' / 'ES' -> 'es'; '' for C, POSIX or nonsense."""
    c = str(tag or "").strip().replace("-", "_").split(".")[0].split("@")[0].split("_")[0].lower()
    return c if c.isalpha() and 2 <= len(c) <= 3 else ""


def system_language() -> str:
    """The system locale, read once. No locale at all (C/POSIX) keeps Spanish, as before."""
    if "system" not in _cache:
        found = ""
        for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
            if os.environ.get(var):
                found = code(os.environ[var])
                break
        _cache["system"] = found or "es"
    return _cache["system"]


def _parse(value) -> list[str]:
    items = value.split(",") if isinstance(value, str) else value if isinstance(value, list) else []
    return list(dict.fromkeys(c for c in (code(x) for x in items) if c))


def configured() -> list[str]:
    """The languages the user speaks, the main one first: env AURA_LANGUAGES (workers), else ui.json
    "idiomas", else the system's. Read once."""
    if "configured" not in _cache:
        langs = _parse(os.environ.get("AURA_LANGUAGES", ""))
        if not langs:
            conf = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "aura/ui.json"
            try:
                langs = _parse(json.loads(conf.read_text()).get("idiomas"))
            except (OSError, ValueError, AttributeError):
                langs = []
        _cache["configured"] = langs or [system_language()]
    return _cache["configured"]


def set_configured(value) -> list[str]:
    """The setting changed (Ajustes). Empty: back to the system's language."""
    _cache["configured"] = _parse(value) or [system_language()]
    return _cache["configured"]


def reset() -> None:
    _cache.clear()


def main_language() -> str:
    return configured()[0]


def current() -> str:
    """The language the conversation is in now: what he spoke last, else his main one."""
    intent = sys.modules.get("intent")
    return (intent.LAST_LANG if intent else "") or main_language()


def name(lang: str) -> str:
    return NAMES.get(lang, lang)


def _script(text: str) -> str:
    """The dominant non-Latin script of the text's letters, or ''."""
    seen: dict[str, int] = {}
    letters = 0
    for ch in text:
        if ch.isalpha():
            letters += 1
            s = unicodedata.name(ch, "").split(" ")[0]
            if s in SCRIPTS:
                seen[s] = seen.get(s, 0) + 1
    if not seen:
        return ""
    if seen.get("HIRAGANA") or seen.get("KATAKANA"):  # Japanese mixes kana with CJK characters
        return "HIRAGANA"
    top = max(seen, key=seen.get)
    return top if seen[top] * 2 >= letters else ""


def foreign_script(text: str, langs: list[str] | None = None) -> bool:
    """Written in an alphabet none of these languages use: what a transcriber invents out of noise."""
    s = _script(text)
    return bool(s) and not set(SCRIPTS[s]) & set(langs or configured())


def decide(text: str, probs: dict | None) -> str:
    """The language of an utterance, or '' when it cannot be told reliably (keep the conversation's).
    probs: {code: probability} from the language head (Latin-script languages only)."""
    mine = configured()
    s = _script(text)
    if s:
        return next((c for c in mine if c in SCRIPTS[s]), SCRIPTS[s][0])
    if not probs:
        return ""
    best = max(probs, key=probs.get)
    if best not in mine:
        sure = SURE if len(text.split()) >= 2 else SURE_ALONE
        if probs[best] >= sure:
            return best
    known = [c for c in mine if c in probs]
    if len(known) != len(mine):  # one of his languages is unknown to the head: no guessing among the rest
        return ""
    if best in mine:
        return best
    return max(known, key=probs.get) if len(known) > 1 else known[0]


def of_text(text: str, wait: float = 0.35) -> str:
    """The language of a text ('' unknown). Does not change the conversation's language."""
    import intent

    return decide(text, intent.language_probs(text, wait))


def in_doubt(text: str, wait: float = 0.35) -> str:
    """The language it sounds like, when it sounds like another language than the one of_text gives, not surely enough to say which («draw a circle in
    Blender»: English 0.65, and of_text says Spanish). Three words or more: a name alone sounds like anything."""
    import intent
    probs = intent.language_probs(text, wait) if len(text.split()) >= 3 and not _script(text) else None
    best = max(probs, key=probs.get) if probs else ""
    return best if best and best != decide(text, probs) else ""


def installed_canary() -> bool:
    return (MODELS_DIR / "canary-180m-flash/encoder-model.mix.onnx").exists()


def ear_choice(langs: list[str], canary: bool, cloud: bool) -> tuple[str, str]:
    """The local transcriber for these languages: ("canary", lang) / ("cloud", "") (no local one, every sentence
    goes to the cloud) / ("none", what is missing). Canary only knows en/de/es/fr and is told which one: with several
    languages it is the main one's, and the cloud hears every sentence (ear_worker's policy)."""
    mine = next((c for c in langs if c in CANARY), "")
    if canary and mine == langs[0]:
        return "canary", mine
    if cloud:
        return "cloud", ""
    if canary and mine:  # better one of his languages than none
        return "canary", mine
    names = ", ".join(name(c) for c in langs)
    return "none", (f"no tengo con qué transcribir {names}: falta una clave de Gemini (GEMINI_API_KEY) "
                    "o un modelo local de voz para ese idioma")


def cloud_hint(langs: list[str]) -> str:
    """What the cloud transcriber is told about the speaker's language (Spanish prompt)."""
    if langs == ["es"]:
        return "habla español; puede mezclar palabras en inglés"
    if len(langs) == 1:
        return f"habla {name(langs[0])}; puede mezclar algunas palabras de otro idioma"
    return (f"habla {' o '.join(name(c) for c in langs)}; transcribe en el idioma en que hable, sin traducir")
