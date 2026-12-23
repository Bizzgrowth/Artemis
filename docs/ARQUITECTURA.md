# Arquitectura

```mermaid
flowchart LR
  mic([Micrófono]) --> filtros[Eco · supresor · puerta<br><code>mic_chain.py</code>]
  filtros --> oido[Oído<br><code>ear_worker.py</code>]
  oido --> ruta{¿Es para ella?<br><code>router.py · intent.py</code>}
  ruta -- no --> omitido[Omitido]
  ruta -- sí --> motor[Motor<br><code>engine.py</code>]
  motor <--> permiso[Permisos<br><code>tasks.py</code>]
  motor <--> manos[Manos y ojos<br><code>desktop.py</code>]
  motor <--> memoria[(Historial y memoria<br><code>store.py · memory.py</code>)]
  manos --> nav[Navegadores] & apps[Aplicaciones] & serv[Conectores] & term[Terminal y archivos]
  motor --> voz[Voz <code>tts.py</code><br>o texto <code>cintillo.py</code>]
```

## Los procesos

| Proceso | Python | Qué hace |
|---|---|---|
| `aura_app.py` | el del sistema | Interfaz GTK, conversación, motor, herramientas. |
| `ear_worker.py` | `.venv` | Micrófono, detección de voz y transcripción local. |
| `dictado.py` | `.venv` | Tus palabras en vivo, con un Chrome sin ventana. Solo si está encendido. |
| `embed_worker.py` | `.venv` | Significado de las frases, para memoria e intención. |
| `ocr_worker.py` | `.venv` | Lee el texto de una ventana; se cierra tras 3 minutos sin uso. |
| `browser_host.py` | el del sistema | Puente entre cada navegador y Artemis. |
| `aura_supervisor.sh` | — | La levanta si se cae. |

La interfaz usa el Python del sistema porque ahí están las bibliotecas del escritorio. Los modelos van en un entorno propio
con versiones fijas (`pyproject.toml`).

## De la voz a la acción

1. **Oír.** Silero decide qué es voz. El reconocimiento de Google Chrome la va escribiendo mientras hablas (`dictado.py`); si está
   apagado o falla, Canary la transcribe aquí y, si parece para ella, también Gemini.
2. **Decidir si es para ella.** Su nombre, el tiempo de seguimiento y el significado de la frase, medido con un modelo local. No
   hay listas de palabras: funciona en cualquier idioma.
3. **Entender qué es.** Orden nueva, corrección de la tarea en marcha, respuesta, pausa o «para».
4. **Actuar.** El motor elige herramientas y las encadena. Cada una dice qué cambió de verdad; si nada cambió, busca otra vía en
   lugar de repetir.
5. **Responder.** La voz empieza con la primera frase, mientras el resto se genera.

## Decisiones que conviene respetar

- **Interfaces del sistema antes que capturas.** Accesibilidad (AT-SPI), ventanas (Wnck), extensión del navegador, D-Bus. Las
  capturas son el último recurso, de pago y con tope.
- **El coste manda.** Instrucciones y herramientas tienen un tamaño máximo, comprobado por `test_engine_latency.py`.
- **La interfaz no espera a nadie.** Lo lento va en otro hilo y todo lo de GTK, en el suyo; lo vigila `test_gtk_threads.py`.
- **Los secretos no llegan al modelo.** Van del llavero al campo, y las salidas pasan por un filtro.
- **Decir la verdad.** Ninguna herramienta dice «hecho» sin haber comprobado el resultado.
- **Nada de nombres ni rutas de una persona en el código.** Van en `~/.config/aura/`.

## Automejora

Cuando acumula correcciones o fallos de su versión actual, y nadie le habla, Artemis encarga el arreglo a un agente de
programación con tu membresía, nunca con claves de pago. Va primero a Claude Code y después a Codex; los demás, solo si ninguno puede.
Cada mejora se hace en una copia con su propia rama. Se pone al día con el código de ese momento, se prueba otra vez y solo
entonces se une. Pueden trabajar varias a la vez, y lo que pidas después sigue en la misma sesión, con su contexto.
