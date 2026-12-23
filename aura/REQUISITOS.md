# Requisitos de Artemis

Leer antes de tocar el código. Marcar [x] solo lo verificado de verdad; [~] = hecho pero sin probar en uso real.

## Identidad y aspecto
- [x] Se llama **Artemis**. Responde a «Artemis» (y a «Ura», como a veces lo transcribe).
- [x] Sabe que es de BizzGrowth y quién la programa (datos en perfil.json, nunca en el código).
- [~] Colores azul claro y fríos, tema claro, nada oscuro ni naranja (icono de bandeja y de app incluidos).
- [x] Habla español, breve y natural.

## Voz y oído
- [x] Micrófono siempre abierto; despierta con su nombre.
- [x] Transcripción local y gratis (Canary 180M).
- [~] Ruido: toses, golpes, teclado no deben cortar ni mandarse (Silero VAD + supresión de ruido WebRTC de PipeWire).
- [~] Si el usuario habla mientras Artemis habla: ella baja el volumen al instante y se apaga con un fundido corto
      solo si es voz de verdad (no una tos). Nunca se mezcla lo que él dice con lo que ella dice (eco cancelado).
- [~] Una frase con pausas no se parte: los pedazos se juntan, también si Artemis ya había empezado (respaldo del
      motor: otro pedazo en ≤1,5 s, si ella aún no habló ni actuó, anula lo primero y manda los dos juntos).
- [~] La respuesta va a la voz en UN bloque (una petición, un acento) si cabe en ~250 caracteres; si es más larga,
      dos como mucho. Los pasos intermedios solo se ven (una línea de estado si tarda más de 8 s sin decir nada).
- [~] Lo que dice se ve mientras habla (borrador local, gris y en cursiva, sin coste); si algo largo se descarta
      poco después de una conversación, se ve «no me dijiste «Artemis»». La ventana para seguir sin decir «Artemis» son
      20 s (ajuste followup_s) desde que TERMINA su voz.
- [~] Cada turno de voz deja un evento «latency» (fin de habla → texto → ruta → primer token → primer audio).
- [~] Un vídeo o la tele nunca se vuelven tareas: si un reproductor (MPRIS) está en «Playing», solo cuenta lo que
      lleva su nombre o una orden corta (≤ 8 palabras), también dentro de la ventana de seguimiento. Lo que no es
      para ella se contesta «[ignorar]» (o «era un vídeo»): sin voz, sin abrir la ventana. La ventana solo se abre
      tras un intercambio real (nunca por un mensaje de Claude ni por una coincidencia con el vocabulario del PC).
      Cada «utterance» para ella guarda su motivo («why»), nunca vacío (repetición de 1471–1581 con fakes).
- [~] Un comentario suyo en plena charla recibe respuesta, no silencio (en una llamada o si parece para otros, callada).
- [~] Un solo acento (latino neutro) y nunca lee en voz alta la instrucción de estilo: si el audio dura mucho más
      de lo que pide el texto, ese modelo va sin instrucción el resto del día (probado con servidor falso).
- [~] Sus palabras aparecen mientras habla (borrador local cada ~2 s, sin nube), también en frases de 30 s;
      y una frase larga nunca sale vacía (Canary se decodifica por trozos de ≤10 s).
- [ ] Lo que llega al motor es lo que el usuario dijo: medir la precisión de la transcripción con su voz real.
- [x] Voz de respuesta configurable (Gemini Zephyr por defecto, OpenAI, o la local).
- [x] Cuidar el gasto: nunca streaming de pantalla ni de audio continuo a la nube.

## Motor
- [x] Motor configurable aparte de la voz (DeepSeek por defecto; Gemini, OpenAI, Anthropic, OpenRouter).
- [x] Extremadamente rápido: APIs del sistema, sin capturas en bucle (capturas solo como último recurso).
- [~] Límite de capturas (ver_pantalla) más alto y ajustable en Ajustes: 20 por tarea y 200 por día, 0 = sin límite.
- [x] Recuerda la conversación y en qué ventana se trabaja; recibe el estado real del escritorio.
- [~] Con varias conversaciones abiertas no se pierde ni se cruza ningún bloque (historial, reinicio y panel;
      tests/test_bloques.py).
- [x] Hace solo lo pedido; no curiosea terminales, archivos ni ejecuta comandos no pedidos.
- [x] Freno contra bucles (la misma acción repetida).

## Escritorio
- [x] Ventanas: listar, distinguir varios navegadores/terminales, enfocar, maximizar, pantalla completa, cerrar.
- [x] Barra de tareas: saber qué hay, anclar, desanclar, mover iconos.
- [x] Señalar dónde está algo (la gota vuela ahí).
- [~] Abrir webs y buscar (YouTube, Google...), escribir en campos y pulsar botones de páginas.
- [ ] Pantalla completa de Netflix sin que se quite sola.
- [~] Si una app no se deja manejar de fondo, puede usar el ratón y teclado del usuario.

## Terminales y agentes
- [~] Claude Code siempre con `claude --dangerously-skip-permissions`; `-c` para seguir la última; `--resume`
      para elegir; conoce /resume, /clear, /compact, /model, Escape, Shift+Tab.
- [~] Nunca escribe en una terminal que el usuario no nombró.
      Un mensaje a quien la programa no se teclea: sale por el canal.
- [~] Puede depurar proyectos: leer salidas, ejecutar comandos, encargar a Claude Code.
- [~] Lo que Claude Code le escribe por el canal lo atiende por escrito (nunca en voz, sin sonidos): solo mira y
      lee, sin manos, comandos que cambien algo, instalaciones ni aprobaciones; su respuesta vuelve por el canal.

## Auto-mejora
- [~] Artemis puede ver sus fallos, errores y su código (aura_diagnostico).
- [~] Artemis puede proponer arreglos y mandarlos a Claude Code (mejora, accion=iniciar), que la edita y la reinicia.
- [~] No se manda a automejorar (ni lo anuncia) mientras le hablan o graban, y si una mejora está en marcha no dice que no se modifica sola.
- [~] Solo gasta una mejora en correcciones de verdad y del código que corre ahora: no cuenta el paso siguiente, ni
      «no, ya está bien», ni dos veces la misma, ni lo de versiones anteriores (probado con los eventos reales del 20/12).
- [~] Hablar de sus automejoras no es pedir una: solo un pedido suyo lanza trabajo, y una vez (con sus frases reales).
- [~] Si le falta una capacidad (cualquier entorno, app o página), se la pide a quien la programa por el canal,
      en su voz y de forma general (no tecleándolo en una terminal).
- [ ] Objetivo: en un sistema nuevo (otro OS, otra app, otra web) construir ella misma las herramientas que falten.

## Conectores
- [x] Gmail, Calendar, Drive, GitHub, Notion… por su API: herramienta `conector`, ventana Conectores, permisos en el
      llavero, riesgo según los 3 modos (pruebas con servidores falsos y elección de herramienta con el modelo real).
- [x] Gmail con cuenta real (los demás servicios de Google, sin probar con una cuenta).
- [ ] Varias cuentas de un mismo servicio a la vez (hoy, una por servicio).
- [ ] Microsoft (falta registrar la app), Slack y Zoom (piden app revisada).

## Recuperar lo cerrado y otros sistemas
- [x] Lo que se cierra (pestaña, ventana, app, documento, terminal), lo cierre ella o él, se puede volver a abrir (`reabrir`,
      tests/test_reabrir.py: apps, Brave, Firefox, con y sin extensión).
- [ ] Safari: solo existe en macOS. Aquí se reconoce su nombre y se dice la verdad. La versión de macOS debe manejarlo como a
      los demás: extensión web de Safari (la misma de browser_ext, empaquetada con Xcode) y AXUIElement en lugar de AT-SPI.
