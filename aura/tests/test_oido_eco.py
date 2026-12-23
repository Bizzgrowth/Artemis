"""The ear's guards against what was not said to her, and its turn budgets (20/12 night, Windows with speakers):
cloud-only inventions, her own voice back through the speakers, far voices, Canary's empty answers re-decoded,
every turn kept for «Lo que oí», the capture pipe saying whether echo cancellation runs, and the end-of-turn
silences. No microphone, no sound, no cloud.

    python3 aura/tests/test_oido_eco.py        (Windows: .venv\\Scripts\\python.exe aura\\tests\\test_oido_eco.py)
"""

import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("AURA_DB", str(Path(tempfile.mkdtemp()) / "aura.db"))

import voice  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("[PASS] " if ok else "[FAIL] ") + name, info)
    fails += 0 if ok else 1


# ------------------------------------------------------------------ acoustic verdict (voice.drop_reason)
dr = voice.drop_reason
check("solo la nube oyó palabras y no dice su nombre: fuera (20/12 «Ábreme la ventana por 17»)",
      dr("Ábreme la ventana por 17.", local="", stt="gemini").startswith("alucinación"))
check("solo la nube, pero con su nombre y sin eco: pasa («Hola, Artemis, ¿por qué hay tanta latencia?»)",
      dr("Hola, Artemis, ¿por qué hay tanta latencia?", local="", stt="gemini", named=True) == "")
check("solo la nube con su nombre sobre su voz: pasa (él la llama por encima; el local no pudo leerlo)",
      dr("Oye, Artemis, ¿por qué no te escucho?", local="", stt="gemini", named=True, echo=True) == "")
check("solo la nube sobre su voz y sin nombre: fuera", dr("Hay que tener en cuenta el preparo.", local="",
                                                          stt="gemini", echo=True) != "")
check("eco sin nombre ni orden de parar: fuera («Ay, mira esa temperatura actual»)",
      dr("Ah, eso es una condición.", local="Ah, eso es una condición.", stt="local", echo=True)
      == "eco: sonaba ella")
check("en conversación, solo la nube y a su volumen: pasa (21/12 «Hola, hola, ¿qué tal?», Canary no oyó nada)",
      dr("Hola, hola, ¿qué tal?", local="", stt="gemini", db=-27.1, his_db=-27.9, engaged=True) == "")
check("en conversación, solo la nube pero bajito: fuera",
      dr("Hola, hola, ¿qué tal?", local="", stt="gemini", db=-38.0, his_db=-27.9, engaged=True) != "")
check("en conversación, solo la nube sobre su voz: fuera",
      dr("Hola, hola, ¿qué tal?", local="", stt="gemini", db=-25.0, his_db=-27.9, engaged=True, echo=True) != "")
check("libre, solo la nube aunque fuerte: fuera",
      dr("Hola, hola, ¿qué tal?", local="", stt="gemini", db=-22.0, his_db=-27.9).startswith("alucinación"))
HER = ("No tengo esa clave guardada, así que no puedo validarte sola. Si la tienes a mano, la guardo en la bóveda "
       "y la uso yo sin que la escribas.")
check("sobre su voz, él le contesta con otra frase larga: pasa (21/12 «…ahí va la clave»)",
      dr("Es la cuenta, mira la cuenta que dice Azure Linktic, esa es la cuenta, ahí va la clave.",
         local="Es la cuenta, mira la cuenta que dice Azure Linktic, esa es la cuenta, ahí va la clave.",
         stt="local", echo=True, her=HER) == "")
check("sobre su voz, sus propias palabras de vuelta: fuera aunque sea larga",
      dr("si la tienes a mano la guardo en la bóveda y la uso yo", local="si la tienes a mano la guardo en la bóveda",
         stt="local", echo=True, her=HER) == "eco: sonaba ella")
check("sobre su voz, un fragmento corto distinto: fuera (su eco deformado)",
      dr("Ay, mira esa temperatura.", local="Ay, mira esa temperatura.", stt="local", echo=True, her=HER)
      == "eco: sonaba ella")
check("sobre su voz, frase larga que solo oyó la nube: fuera",
      dr("Es la cuenta, mira la cuenta que dice Azure, esa es la cuenta.", local="", stt="gemini", echo=True,
         her=HER) != "")
check("eco con su nombre: pasa (él la interrumpe)",
      dr("Artemis, espera.", local="Artemis, espera.", stt="local", echo=True, named=True) == "")
check("eco que es una orden de parar: pasa", dr("para", local="para", stt="local", echo=True, stop=True) == "")
check("voz muy baja respecto a la suya, sin nombre: fuera",
      dr("No", local="No", stt="local", db=-35.3, his_db=-16.0).startswith("voz lejana"))
check("voz a su nivel, sin nombre: pasa (el modelo decide si era para ella)",
      dr("¿y mañana?", local="¿y mañana?", stt="local", db=-24.0, his_db=-16.0) == "")
check("sin su nivel aprendido solo cae lo lejísimos (< -42 dBFS)",
      dr("¿Por dónde vives?", local="¿Por dónde vives?", stt="local", db=-45.9) != ""
      and dr("¿y mañana?", local="¿y mañana?", stt="local", db=-33.0) == "")
check("lo que el PC oyó (sin nube) y no es eco ni lejano: pasa",
      dr("abre YouTube.", local="abre YouTube.", stt="local", db=-20.0, his_db=-18.0) == "")

# ------------------------------------------------------------------ her name, also as Canary writes it
check("«Oye, arte mis, …» cuenta como su nombre, por cómo suena", voice.is_named("Oye, arte mis, ¿por qué no te escucho?"))
check("«Ahora abre Chrome» no es su nombre", not voice.is_named("Ahora abre Chrome."))
check("su nombre en el texto local aunque la nube lo cambie",
      voice.is_named("Okay, ahora pausa.", "Okay, Artemis, pausa."))

# ------------------------------------------------------------------ end of turn
tb = voice.turn_budget
check("frase completa: 0,7 s", tb("abre YouTube y busca música.")[0] == voice.END_MS == 700)
check("un sonido sin palabras tras una frase completa ya no espera 2 s",
      tb("¿Qué hora es?", thinking=True)[0] == voice.END_MS)
check("sin palabras aún: 1,35 s, no 2 s", tb("")[0] == (voice.END_MS + voice.THINK_MS) // 2 < voice.THINK_MS)
check("solo su nombre: espera la petición", tb("Hola, Artemis.")[0] > voice.END_MS and voice.only_name("Oye Artemis"))
check("frase sin terminar con un sonido: sigue pensando (2 s)",
      tb("abre YouTube y busca música", thinking=True)[0] == voice.THINK_MS)
check("muletilla al final: 2 s", tb("abre, eh...")[0] == voice.THINK_MS)
check("texto local completo no necesita la nube", voice.local_ok("Oye, Artemis, te estoy hablando."))
check("texto local vacío o cortado sí", not voice.local_ok("") and not voice.local_ok("abre el"))

# ------------------------------------------------------------------ ear pieces (need numpy)
try:
    import numpy as np
    import ear_worker
except Exception as exc:  # noqa: BLE001
    print(f"skip: piezas del oído ({type(exc).__name__}: {exc})")
    np = None
if np is not None:
    t = np.arange(16000) / 16000
    x = (0.3 * np.sin(2 * np.pi * 200 * t) + 0.3 * np.sin(2 * np.pi * 30 * t)) * 32767
    pcm = x.astype(np.int16).tobytes()
    y = np.frombuffer(ear_worker.brighten(pcm), np.int16).astype(np.float32)
    check("brighten mantiene el volumen", abs(np.sqrt(np.mean(y ** 2)) / np.sqrt(np.mean(x ** 2)) - 1) < 0.05)
    hp = ear_worker.HighPass()
    out = b"".join(hp(pcm[i:i + 1024]) for i in range(0, len(pcm), 1024))
    z = np.frombuffer(out, np.int16).astype(np.float32)
    low = np.abs(np.fft.rfft(z))[30] / np.abs(np.fft.rfft(x))[30]
    mid = np.abs(np.fft.rfft(z))[200] / np.abs(np.fft.rfft(x))[200]
    check("corte de graves: 30 Hz baja, 200 Hz queda", low < 0.4 and mid > 0.85,
          f"(30 Hz x{low:.2f}, 200 Hz x{mid:.2f})")
    d = tempfile.mkdtemp()
    ear_worker.UTT_DIR, ear_worker.UTT_KEEP, ear_worker.UTT_MAX_BYTES = d, 5, 10 ** 9
    stems = [ear_worker.save_utterance(pcm[:3200], f"t{i}", {"text": f"t{i}", "echo": i % 2 == 0}) for i in range(7)]
    wavs = sorted(f for f in os.listdir(d) if f.endswith(".wav"))
    check("cada turno se guarda (wav + texto + json) y se rota", len(wavs) == 5 and all(stems),
          f"({len(wavs)} wavs)")
    meta = json.loads(Path(d, wavs[-1][:-4] + ".json").read_text(encoding="utf-8"))
    check("el json dice qué oyó cada transcriptor", "text" in meta and "echo" in meta)
    ear_worker.UTT_KEEP, ear_worker.UTT_MAX_BYTES = 200, 15000
    ear_worker.save_utterance(pcm[:12000], "grande")
    wavs = [f for f in os.listdir(d) if f.endswith(".wav")]
    check("tope de tamaño: se borran los viejos, nunca el último", 1 <= len(wavs) <= 2, f"({len(wavs)})")
    src = (HERE / "ear_worker.py").read_text(encoding="utf-8")
    check("el oído dice si la cancelación de eco corre (y si falló, lo dice como error)",
          '"aec": False' in src and '"aec": True' in src and "cancelación de eco activa" in
          (HERE / "aec_win.py").read_text(encoding="utf-8"))
    check("la grabación de prueba (ffmpeg) no lee la entrada del oído", "-nostdin" in src)
    if sys.platform == "win32":  # «Escucharme» on Windows: the ear's own frames to waveOut (SILENCE here)
        import time
        mon = ear_worker.Monitor()
        for _ in range(8):
            mon.put(b"\0" * 1024)
            time.sleep(0.03)
        mon.close()
        import threading
        end = time.monotonic() + 5
        while time.monotonic() < end and any(t.name == "ear-monitor" and t.is_alive() for t in threading.enumerate()):
            time.sleep(0.05)
        check("escucharme (Windows): el oído reproduce lo que recibe y se cierra sin carreras",
              not any(t.name == "ear-monitor" and t.is_alive() for t in threading.enumerate()))
    check("su eco no va a la nube (solo una interrupción fuerte que el local no pudo leer)",
          '(echo and not (pol.get("barge")' in src)

print("FALLOS:", fails)
sys.exit(1 if fails else 0)
