"""Her name, recognised by its sound (nombre.py), and never in other people's words. No audio, no network.

The transcripts are what the real transcribers wrote for «Artemis» said by 8 voices in 4 languages."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import nombre as n  # noqa: E402
import voice  # noqa: E402

n._antes.cache_clear()
n._antes = lambda: n.ANTES
MAL = []


def check(name, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  {extra}"), flush=True)
    ok or MAL.append(name)


for t in ("Artemis, abre Spotify.", "Arte mis, abre Spotify", "Artemiss, ¿qué hora es?", "Oye Artemi, pausa", "Artémis, ouvre Spotify", "Hey Artimis, what time is it?",
          "hola, artemis", "Art emis, open Spotify", "Eh, oye, Artemis, sube el volumen", "Oye Aura, abre Brave"):
    check(f"called: {t}", n.fin_llamada(t) > 0 and voice.names_her(t), n.fin_llamada(t))
for t in ("Ahora vamos a comer.", "Laura, ven a la cocina.", "Es arte moderno.", "El arte más caro del mundo", "Martes y miércoles trabajo.", "The artist is here.", "Our team is winning.",
          "Il a remis le livre.", "L'artiste est là.", "Arte zeigt einen Film.", "a tres mil pesos", "hora de comer", ""):
    check(f"not her: {t}", not n.es_ella(t) and n.fin_llamada(t) == -1, n._busca(t, None, 1))
check("what is left is the order", voice.strip_name("Oye arte mis, ¿qué hora es?") == "¿qué hora es?" and voice.strip_name("Artemis: abre Brave") == "abre Brave", voice.strip_name("Oye arte mis, ¿qué hora es?"))
check("only her name stays as it is", voice.strip_name("Artemis.") == "Artemis.", voice.strip_name("Artemis."))
check("he sees her name written right, wherever it is", n.al_oido("dile a arte mis que pare, artemiss") == "dile a Artemis que pare, Artemis", n.al_oido("dile a arte mis que pare, artemiss"))
check("... the old one as he said it, and nothing else changes", n.al_oido("Aura, el arte es así") == "Aura, el arte es así")
print("FAILS:", len(MAL))
sys.exit(bool(MAL))
