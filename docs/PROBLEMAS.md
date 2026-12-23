# Si algo falla

Lo primero: pregúntale a ella. «¿Qué falló?» revisa sus propios registros.

| Pasa esto | Prueba |
|---|---|
| **No me oye** | Usa «Escucharme en tiempo real» en su menú. Si no te oyes, revisa el micrófono del sistema. Si te corta, baja el umbral de la puerta de ruido. |
| **Le contesta a la tele** | Sube el umbral de la puerta de ruido y deja «Solo despierta con su nombre». |
| **No habla, pero escribe** | Se acabó el cupo diario de voz de Gemini; vuelve a medianoche del Pacífico, o antes con facturación o una `GEMINI_TTS_API_KEY` propia. |
| **«Falta DEEPSEEK_API_KEY»** | Pon la clave en `.env` y reiníciala. |
| **Me oye a trozos con el equipo cargado** | El sonido puede correr sin prioridad. `aura/install.sh --comprobar` lo dice y `aura/install.sh --sistema` lo arregla; después cierra sesión y vuelve a entrar. |
| **El teclado no escribe en ningún sitio** | Otro programa lo tiene cogido: «Artemis, mira qué pasa con el teclado». |
| **No maneja mis páginas** | El icono de la extensión debe estar azul. Recárgala en la página de extensiones y ejecuta `python3 aura/browser_install.py`. |
| **No ve los botones de una app** | Ciérrala del todo y pídele a Artemis que la abra: así arranca con accesibilidad. Si no publica nada, leerá su texto. |
| **No conecta Google** | Falta importar `conectores_clientes.json` en Ajustes → Conectores. |
| **No arranca** | Ejecuta `aura/install.sh`: dice qué paquete falta. Después mira `~/.config/aura/gui.log`. |

## Mirar por dentro

```sh
python3 aura/store.py tail -n 40          # lo último que pasó
python3 aura/store.py tail tool -n 20     # sus últimas acciones y cómo salieron
python3 aura/store.py search "correo"     # buscar en el historial
```

Al pedir ayuda, revisa lo que copias: el historial contiene tus conversaciones.
