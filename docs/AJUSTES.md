# Ajustes

Se abren desde el menú de Artemis (icono de la bandeja) → Ajustes. Casi todo se aplica al momento.

## Comportamiento

| Ajuste | Para qué |
|---|---|
| Mostrar la gota · también cuando está libre | Su puntero en pantalla. |
| Leer las respuestas en voz alta | Hablar o solo escribir. |
| Micrófono abierto | Escuchar siempre. Apagado, usa Ctrl+Espacio o el botón. |
| Modo | Manual, normal o automático: [cuánto pregunta](USO.md#cuánto-pregunta). |
| Tiempo para aprobar | Sin respuesta en ese tiempo, no lo hace. |

## Conversación

| Ajuste | De serie |
|---|---|
| Seguir hablando sin decir «Artemis» tras su respuesta | 5 s |
| Esperar tu respuesta si ella te preguntó | 15 s |
| Después de ese tiempo, entender si sigues hablando con ella | 30 s |
| Solo despierta con su nombre | sí |
| Revisar en la nube las frases cortas | hasta 4 palabras |

## Micrófono

**«Escribir en vivo lo que digo»** muestra tus palabras mientras hablas. Usa el reconocimiento de Google Chrome, gratis: tu voz va
a Google mientras hablas con Artemis, y los primeros 3 segundos de lo demás, para saber si la llamas. Apagado, se transcribe en
tu equipo o en la nube que tengas configurada, y el texto sale al terminar.

El sonido pasa por cancelación de eco, supresor de ruido y puerta de ruido antes de llegar a Artemis. Actívalos y muévelos
mientras usas **«Escucharme en tiempo real»** (con audífonos): oyes exactamente lo que le llega a ella.

- **Intensidad del supresor**: ventiladores, teclado, calle.
- **Puerta de ruido**: corta lo que suene más bajo que el umbral. Es lo que calla la tele y a quien está lejos. Si te corta a
  ti, baja el umbral; si le llega la tele, súbelo.
- **Quitar también la música y los vídeos del PC**: para cuando los oyes por altavoces.

## Límites y gasto

| Ajuste | De serie |
|---|---|
| Capturas de pantalla por tarea / por día (cada una se paga) | 20 / 200 |
| Pasos seguidos por tarea | 30 |
| Avisar en voz si un comando tarda | 12 s |
| Mejoras de su código por su cuenta, tras no hablarle | 15 min |

En «Motor» y «Voz» eliges proveedor y modelo, y ves lo gastado.

## El archivo `.env`

Está en la carpeta del proyecto, solo tú puedes leerlo y nunca entra en el repositorio.

| Clave | Uso |
|---|---|
| `DEEPSEEK_API_KEY` | Motor de serie. |
| `GEMINI_API_KEY` | Transcripción en la nube, voz y capturas. |
| `GEMINI_TTS_API_KEY` | Opcional: la voz con su propio cupo. |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY` | Opcionales: otros motores. |

Tras cambiarlo, reinicia Artemis.

## Dónde guarda las cosas

| Carpeta | Contenido |
|---|---|
| `~/.config/aura/` | `ui.json` (ajustes), `perfil.json` y `personas.json` (quién la usa y nombres de la casa), `gui.log`. |
| `~/.local/share/aura/` | `aura.db` (historial y memoria), modelos, filtros del micrófono, trabajos en curso. |
| `~/.cache/aura/` | Voz ya generada y las 30 últimas frases oídas. |
| Llavero del sistema | Permisos de los conectores, cuentas y tarjetas. |
