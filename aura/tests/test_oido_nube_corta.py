"""The cloud's text that keeps less than half of a sentence the local model heard whole is not used."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import voice  # noqa: E402

local = "Okay, ahora será que ahora si puedes leer bien las terminales y saber dónde estás"
assert voice.cloud_dropped_words("Artemis", local)
assert voice.cloud_dropped_words("Claude", "Ah, sí sabes cuál es mi chat")
assert not voice.cloud_dropped_words("Ok, ahora sí puedes leer bien las terminales y saber dónde estás", local)
assert not voice.cloud_dropped_words("Artemis, para", "Artemis para ya")       # short turns: the cloud decides
assert not voice.cloud_dropped_words("perro", "Claro, sí")
assert not voice.cloud_dropped_words("Hola Artemis", "")                      # nothing local: handled elsewhere
assert not voice.cloud_dropped_words("abre la terminal de mi proyecto", "abre la terminal")
print("ok")
