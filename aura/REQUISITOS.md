# Requisitos de Artemis

Leer antes de tocar el código. Marcar [x] solo lo verificado de verdad; [~] = hecho pero sin probar en uso real.

## Identidad y aspecto
- [x] Se llama **Artemis** (no Nova ni Bizzy). Responde a «Artemis» (y a «Ura», como a veces lo transcribe).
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
- [~] Windows con altavoces (20/12 noche): su propio eco, lo que solo «oyó» la nube y las voces lejanas no llegan
      como si le hablaran (salvo su nombre); fin de la voz → texto 0,69 s de mediana (antes 2,3 s); la nube solo
      si lo local no basta. Medido offline con sus turnos reales: `aura/tests/banco_oido.py`. Falta probarlo en vivo.
- [~] Todo lo oído queda en Ajustes → «Lo que oí» (texto, por qué se descartó, ▶). Los interruptores del micrófono
      en Windows hacen lo que dicen o dicen que no aplican; la cancelación de eco avisa si no arrancó.
- [~] Oído 1.6.0 (de la copia de Linux 1.0.10–1.0.12, en Linux y Windows): solo despierta con su nombre
      (interruptor), ventana de seguimiento encadenada que cuenta desde que él EMPIEZA a hablar (15 s si ella
      preguntó), «Artemis» sola → «¿Sí?», su nombre mientras habla la calla, «Auda/Ahora, …» cuenta si es una orden
      (por significado), nunca «Artemis»→«Laura», frases cortas y tramos sin palabras confirmados con la nube sin
      conversación abierta, lo dicho sin «Artemis» en 2 min como contexto, anillo/destello verde en el puntero (Qt y
      GTK). Probado con tests (Windows; en WSL lo que no necesita el clasificador). Falta probarlo en vivo.
- [~] Supresor DeepFilterNet + puerta de ruido: Linux en PipeWire (LADSPA, encendido); Windows dentro del oído
      (DeepFilterNet3 ONNX oficial, en tiempo real) pero APAGADO de serie: con sus turnos de Windows el transcriptor
      empeoraba (44 % → 68 % de errores) y la puerta a −24 dB borraba sus frases bajas. Pendiente: una puerta
      relativa a su nivel aprendido y repetir la medida con su voz en vivo.
- [x] Voz de respuesta configurable (Gemini Zephyr por defecto, OpenAI, o la local).
- [x] Cuidar el gasto: nunca streaming de pantalla ni de audio continuo a la nube.

## Motor
- [x] Motor configurable aparte de la voz (DeepSeek por defecto; Gemini, OpenAI, Anthropic, OpenRouter).
- [x] Extremadamente rápido: APIs del sistema, sin capturas en bucle (capturas solo como último recurso).
- [x] Recuerda la conversación y en qué ventana se trabaja; recibe el estado real del escritorio.
- [~] Con varias conversaciones abiertas no se pierde ni se cruza ningún bloque (historial, reinicio y panel;
      tests/test_bloques.py).
- [x] Hace solo lo pedido; no curiosea terminales, archivos ni ejecuta comandos no pedidos.
- [x] Freno contra bucles (la misma acción repetida).

## Escritorio
- [x] Ventanas: listar, distinguir varios navegadores/terminales, enfocar, maximizar, pantalla completa, cerrar.
- [x] Barra de tareas: saber qué hay, anclar, desanclar, mover iconos.
- [x] Señalar dónde está algo (la gota vuela ahí).
- [~] Señalar/dibujar la ventana (por xid, «título» o nombre) en el monitor donde esté, no su icono de la barra; con
      pantallas de distinta escala la marca cae en su sitio; se borra sola; un id que no existe dice cuáles valen.
      (test_senalar_ventana, test_dibujo_pantallas con dos pantallas virtuales; falta verlo en las pantallas reales)
- [~] Abrir webs y buscar (YouTube, Google...), escribir en campos y pulsar botones de páginas.
- [ ] Pantalla completa de Netflix sin que se quite sola.
- [~] Si una app no se deja manejar de fondo, puede usar el ratón y teclado del usuario.
- [~] Bóveda (21/12, traída de la copia de Linux 1.0.11/1.0.12): cuentas y tarjetas cifradas en el almacén del
      sistema (mismo que los conectores, espacio «Aura-Boveda:»), Ajustes → Bóveda y «abre la bóveda»; las escribe sin
      que el modelo, los registros ni la voz vean los valores; cuenta solo en sus sitios https; tarjeta pregunta siempre
      diciendo el sitio; sin capturas 15 min tras una tarjeta. También en incógnito/InPrivate y apps de escritorio
      (AT-SPI en Linux; en Windows UI Automation con el patrón Value, sin teclado). Probado con páginas y datos falsos:
      test_boveda (Windows: Administrador de credenciales real con un nombre de prueba; Linux: llavero desechable),
      test_boveda_qt, test_formularios_windows (Edge InPrivate + app Qt), test_navegador_windows, y en WSL con Chrome
      test_boveda_navegador y test_incognito. Falta probarla en su escritorio con una cuenta suya.
- [~] Comandos que nunca esperan un teclado (paginador, «[S/n]», git/GCM pidiendo contraseña) y nunca ven las claves
      de Artemis, en Linux y Windows; sudo en Linux por la ventana de contraseña del sistema (askpass), Windows por UAC.
      (test_comando_stream y test_comando_rutina en WSL con sudo y zenity falsos; test_comando_windows. Sin probar un
      sudo real en el Mint.)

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

## Windows, macOS y publicación (20/12)
- [~] Un solo código para Linux, Windows y macOS: APIs nativas de cada sistema (Windows: DLLs vía ctypes/comtypes:
      user32, UI Automation, Core Audio, winmm), nunca capturas salvo último recurso.
- [~] Windows: manos y ojos (desktop_windows.py), oído y voz (audio_win.py, eco cancelado con el procesador de voz de
      Windows: aec_win.py), arranque/reinicio (arrancar.py), instalador (install.ps1 -Desinstalar), interfaz Qt.
- [ ] Windows: probar de verdad con su voz (abrir el micrófono solo con su permiso) y una orden real con sus claves.
- [ ] Windows: tareas de fondo, mejoras, instalaciones y el puente del navegador (en curso).
- [ ] macOS: cuando haya una Mac para probar.
- [x] Interfaz Qt igual en todos los sistemas; los dibujos son transparentes y dejan pasar los clics (probado en pantalla).
- [x] La gota nunca se pone encima de lo que señala o dibuja; el puntero real solo se mueve para un clic y vuelve.
- [x] Publicar en GitHub como `Bizzgrowth/Aura` (con mayúscula), público, UN solo commit nuestro (sin historial ni
      nada de terceros). El repo viejo `Bizzgrowth/aura` se renombra a `aura-anterior` y queda privado (sus PRs de
      dependabot guardan el historial viejo y GitHub no deja borrarlos). Solo cuando todo esté integrado y probado.
- [x] `main` de `Bizzgrowth/Aura` protegida: solo `ldikay99` y `DayanneRojas` pueden subir cambios; sin force-push ni
      borrado; la regla también vale para los administradores.
- [ ] README como página de producto: poco texto, imágenes reales de la interfaz actual (sin datos de prueba).
- [ ] Migrar su PC con Linux a la versión publicada (script de una vez, fuera del repo: mueve ajustes, memoria y
      modelos a ~/.config/aura y ~/.local/share/aura/models, deja la carpeta vieja de respaldo).
- [x] Sin GitHub Actions (no hay saldo; no añadir CI).

## Plan «super asistente» (20/12) — en este orden
Lo que pidió: manejar cualquier app, terminal, programas de fondo y el navegador con SUS mismos permisos, rápido y
casi sin capturas; pedir permiso solo por los 3 modos (manual/normal/auto); lo que exige administrador va por el
canal del sistema (UAC en Windows, pkexec en Linux) y lo aprueba él, nunca saltárselo; recordar todo consultando
(nunca compactar); igualar o superar a Skydive en velocidad, tokens, memoria y contexto, medido con números;
mejoras que se aplican solas y solo avisan cuando ya están hechas; orquestar varias tareas y agentes y estar
siempre disponible; identidad y comportamiento firmes; aprender de cada error.
1. [x] Banco de pruebas propio (~30 tareas cotidianas en apps de prueba, Windows y Linux): mide tiempo hasta
       terminar, llamadas al modelo, tokens, capturas y aciertos. Es la vara de todo y para compararse con Skydive.
       Línea base 20/12 (real, Windows, DeepSeek, 8 tareas): 7/8 bien, mediana 4,5 s, 5,6 llamadas al modelo por
       tarea, 0 en una sola llamada, 0 capturas, 93 % de tokens en caché, 0,014 USD. Skydive (prensa): ~2 min por
       tarea larga de OSWorld; sin datos publicados de tokens ni llamadas. Corrida real 20/12 19:40 (Linux, 10 tareas incl. navegador): 9/10, mediana 3,6 s, 0 capturas, 0,008 USD; navegador
       8/8 con 3,25 llamadas por tarea (antes 4,5). Falla aún: la calculadora (escribió y quedó «32» en vez de 42, 11
       llamadas) — corregido el 20/12: el modelo pulsó «2» por «3» y nada lo mostraba; ahora pulsar dice lo que
       muestra la pantalla y escribir comprueba el campo antes de Intro (corrida real: 42, test_calculadora_real).
       Frenos que encontró (en corrección, 20/12):
       - [~] Una sola acción por llamada al modelo: el motor ya ejecuta varias por respuesta y la calculadora escribe
             «12+30» de una vez (ya no falla), pero DeepSeek sigue mandando una herramienta por respuesta (pendiente).
       - [x] Una llamada extra para releer lo que la herramienta ya confirmó: una orden de una sola acción que la
             herramienta comprueba (cerrar ventana, guardar en memoria…) termina con su propio resultado. Real 17:05:
             «cierra la ventana de prueba 2» y «recuerda que…» en 1 llamada (antes 2).
       - [x] PowerShell tardaba ~1,5 s por comando: ahora hay uno siempre listo (0,01–0,3 s).
       - [x] Apps Qt: pulsar espera a que el clic haga efecto; las pulsaciones seguidas cuentan todas.
       - [x] Windows: pulsar una fila de una lista la selecciona.
       - [x] Windows: PowerShell lee y escribe UTF-8.
       - [x] Ya no confunde ventanas con nombres parecidos (se reconocen por sus palabras propias).
       - [x] Linux: leer una ventana Qt da etiquetas y valores; el desplegable sale con su etiqueta.
       - [ ] Windows: si el usuario está escribiendo en otra app, Windows no deja traer una ventana al frente
             («No pude poner delante»). Visto 20/12 con la terminal en uso: hacerlo robusto sin quitarle el control.
       - [x] La primera tarea tras arrancar esperaba ~2,6 s antes de llamar al modelo (ahora 0,19 s).
       - [x] Al arrancar metía la propia petición en el historial como si hubiera quedado sin responder.
       - [x] Dos tareas a la vez hacían más lentas las llamadas al modelo (ahora ~0,8 s cada una, a la vez).
       Corrida real tras el motor (20/12 16:07): 8/8 bien, 4,4 llamadas por tarea (antes 5,6), 42,6 s en total (antes
       65,4 s), 0,011 USD (antes 0,014). Falta: que el modelo agrupe acciones y responda junto con la herramienta.
       - [~] Motor: empujar a agrupar acciones desde los resultados de las herramientas (pistas cortas, pulsar varios
             ids), y terminar sin otra llamada cuando el resultado ya responde lo pedido. Hecho (20/12): termina sin
             otra llamada si el pedido era esa sola acción, la herramienta comprueba su efecto, salió bien sin
             salvedades y nada del pedido queda sin cubrir (nunca con preguntas, dos cosas o correcciones; los 3
             modos igual); pista de 1 línea tras elementos/leer con ids, archivos buscar y abrir app/web (~25 tokens
             por tarea). Corrida real 17:05: 2 tareas en una sola llamada (antes 0); en las 6 tareas sin fallos de
             foco 4,0 llamadas por tarea (antes 4,5), 17,1 s de modelo (antes 24,7), 0,0073 USD (antes 0,0077). Las
             pistas NO cambiaron a DeepSeek: sigue mandando una herramienta por respuesta y sin frase final. Esa
             corrida dio 6,0 llamadas por tarea y 7/8 porque Windows no dejó traer ventanas al frente (calculadora y
             navegador: «No pude poner delante», ver arriba) y pulsar/escribir tardan ~2 s cada uno.
       - [x] Proveedor: comparar con el banco (mismas 8 tareas, corrida real) los modelos con clave disponible
             (DeepSeek, Gemini Flash, GPT mini, Claude Haiku…): aciertos, llamadas, tiempo y costo; elegir el de
             serie o una mezcla (rápido y barato para lo simple, más capaz si falla). Costo de la comparación < 0,20 USD.
             Hecho (20/12, Linux en WSL, Xvfb; claves solo de DeepSeek y Gemini: OpenAI, Anthropic y OpenRouter
             vacías). Tareas: calc_abrir_sumar, form_nombre_guardar, form_completo, ventana_cerrar2,
             arch_abrir_informe, cmd_tamano_descargas, mem_guardar, multi_dos_pedidos; una corrida por modelo
             (resultados 2026-12-20_1713..1718_real_linux; en la de DeepSeek Flash cmd_tamano_descargas se repitió
             sola tras arreglar la guardia del banco, que bloqueaba «du -sh» como si fuera «sh»). Coste a precio de
             lista (DeepSeek en hora punta; esa noche era hora valle: pagó la mitad).
             | modelo | ok | llamadas/tarea | en 1 llamada | herr./respuesta | mediana s | total s | modelo s | tokens in (caché) / out | USD |
             |---|---|---|---|---|---|---|---|---|---|
             | deepseek-flash | 8/8 | 5,4 | 2 | 1,06 | 4,8 | 49,0 | 47,3 | 278.766 (94 %) / 1.884 | 0,0088 |
             | deepseek-v4-pro | 7/8 | 4,3 | 2 | 1,22 | 5,7 | 50,6 | 49,3 | 220.075 (92 %) / 2.004 | 0,0410 |
             | gemini-3.8-flash | 7/8 | 3,5 | 2 | 1,48 | 6,0 | 59,4 | 59,0 | 153.403 (43 %) / 880 | 0,0739 |
             | gemini-3.5-flash-lite | 6/8 | 3,6 | 2 | 1,45 | 2,8 | 26,7 | 21,8 | 159.310 (44 %) / 1.124 | 0,0319 |
             | mezcla flash→v4-pro tras 5 pasos | 8/8 | 4,5 | 2 | 1,28 | 4,0 | 44,7 | 41,7 | 230.539 (96 %) / 1.846 | 0,0106 |
             Fallos: form_completo (ciudad Bogotá en vez de Medellín) en v4-pro y 3.8 Flash; Flash-Lite escribió
             encima sin borrar en form_completo y dejó la calculadora en «Error» en multi_dos_pedidos. Decisión: DeepSeek
             Flash sigue de serie (único 8/8 solo, 4-8 veces más barato y más rápido por llamada: ~0,9 s frente a
             ~1,6 s de v4-pro y ~2,8 s de 3.8 Flash). Gemini agrupa más acciones por respuesta (menos llamadas) pero
             su caché implícita solo sirvió el 43 % y cuesta 8 veces más (y dobla su precio el 1/1/2027). La mezcla
             (engine.escalate, apagada de serie) acertó 8/8, pero en las dos tareas donde escaló fue más lenta (calc
             17,2 s frente a 14,5; multi 9,6 frente a 5,7) aunque calc bajó de 12 a 7 llamadas: la mejora del total
             viene de tareas que no escalaron (ruido de una sola corrida). Gasto de la comparación ≈ 0,167 USD a precio
             de lista (≈ 0,14 pagado).
2. [~] Memoria que acelera (memory.py + store.py v3; pruebas test_memoria_lugares/recetas/lecciones con modelo
       falso y sin el modelo e5, que no está descargado: falta verlo en su escritorio real y con embeddings):
       - [~] Rutas y lugares (carpetas, archivos, apps, webs, ventanas): los guarda; si ya no están, busca; si no
             encuentra, pregunta.
       - [~] Recetas: la secuencia de herramientas que funcionó para un pedido; la próxima vez la repite casi sin
             pensar (menos pasos de modelo, menos tokens). Medido en pruebas: «abre el informe de ventas» 3 llamadas
             al modelo la 1ª vez, 0 al repetirlo.
       - [~] Lecciones: qué falló, por qué y cómo se arregló; se consultan antes de actuar para no repetir el error.
3. [~] Mejoras que terminan aplicadas: diagnosticar → corregir → verificar (compila, pruebas, reproducir el fallo)
       → aplicar → comprobar que la versión en marcha ya lo tiene. Si un intento falla, reintenta con el error a la
       vista u otro agente. Avisa «hecho y aplicado: …»; solo tras agotar intentos dice la causa concreta y qué
       hará. El semáforo de cada mejora llega siempre a la conversación (fallas vistas: sin turnos y sin cambios,
       cambio sin aplicar esperando un momento tranquilo que no llega, «falló» sin causa).
       (mejoras.py + aura_app; test_mejoras_ciclo con agentes falsos en Linux y Windows: falta una mejora real con
       su membresía y un reinicio real de la app)
4. [~] Orquestación: cada tarea en su propio hilo/proceso; las «manos» solo el instante de teclado/ratón; trabajos
       largos y sub-agentes en segundo plano con semáforo visible; ninguna espera bloquea la interfaz (hoy hay
       esperas de hasta 60 s en el hilo de la interfaz); ella siempre responde.
       Hecho (20/12; test_orquesta en Windows y Linux, banco categoría «concurrencia» seco en los dos y una corrida
       real en Windows de 0,008 USD). Falta verlo en la app real con su voz (el vigía y la ruta fuera de la interfaz
       solo están probados con una app falsa):
       - [x] Interfaz sin esperas: vigía del hilo de la interfaz (bucle.Vigia; evento «stall» > 100 ms con la pila,
             ajuste vigia_ms). Quitados, medidos en Windows: la lista de nombres del PC se rehacía en la interfaz cada
             90 s (1,9 s congelada), cada petición miraba escritorio + nombres en ella (52 + 176 ms), el router
             semántico esperaba al modelo de embeddings en ella (hasta 350 ms), guardar ajustes, leer el panel y los
             trabajos de fondo en cada frase; `_main` desde la propia interfaz se esperaba a sí mismo 60 s y la
             aprobación pedida en ella la hacía girar hasta 70 s. Banco seco: 0 bloqueos > 100 ms en 36 tareas
             (Windows) y 33 (Linux); real: 0 en 170 latidos del vigía.
       - [x] Manos solo el instante: se toman en cada paso de teclado/ratón (una ráfaga de una misma respuesta va
             junta) y se sueltan al pensar, esperar una ventana o una aprobación. Medido (misma escena, motor de antes
             y de ahora): la tarea de la app las retenía 2,6 s (hasta 1,1 s seguidos) y otra esperaba 1,06 s; ahora
             0,5 s en ráfagas de ≤ 0,2 s y 0 de espera. Banco real: máx 207 ms por paso.
       - [x] Varias a la vez: aceptada en ~1–4 ms y en marcha a la vez; con teclado solo espera el paso en curso de
             otra (el router ya no la pone en cola por usar manos). Tres peticiones a 0,5 s (comando largo, acción en
             la calculadora, pregunta): la pregunta contestada al momento (1,04 s seco / 1,77 s real) con las otras en
             marcha, total = la más larga (seco 3,17 s; en fila serían ~4,0 s). «Para» lo termina todo en 0,06–0,36 s
             (también un paso atascado en el sistema: el motor la da por cancelada a los 0,35 s), manos libres.
             «¿Cómo vas?» lista tareas, rutinas, vigilancias, mejoras, encargos y comandos de fondo (store.live()).
       - [x] Ella orquesta: un pedido con partes independientes va en partes a la vez con UNA respuesta (herramienta
             paralelo; lo decide el modelo: en la corrida real DeepSeek la eligió solo para «cuenta los archivos… y
             mientras tanto multiplica…»); un comando que sigue a los 20 s pasa a segundo plano y avisa al acabar o
             fallar (fondo_s); programar o investigar a fondo va a encargo (pista en el prompt).
       - [x] Robustez: un paso que falla o se cuelga, o una tarea cancelada, nunca deja las manos tomadas (vigía del
             motor: manos > 45 s = esa tarea se cancela); una tarjeta «trabajando» sin tarea detrás se cierra sola.
       - [~] Linux: la lista de nombres ya no se arma en el hilo de GTK: allí solo se leen las ventanas (Wnck) y el
             resto (apps instaladas, barra de Cinnamon por gdbus, pestañas, nombres cortos) va en un hilo de fondo que
             luego reemplaza la caché (vocab.py). Medido 20/12 en WSL, Xvfb + wm_minimo (test_vocab_hilos): con 80
             ventanas 2,5 ms de mediana y 3,0 ms de máximo en la interfaz (antes todo en GTK: 11 / 26 ms), con 300
             ventanas 7,1 / 8,6 ms (antes 9 / 29 ms); vigía: 0 bloqueos > 100 ms. Arreglado de paso: en Linux la lista
             se quedaba sin las apps instaladas. Falta medirlo en su Mint (allí gdbus a Cinnamon sí tarda).
       - [~] Comandos de fondo como rutinas: un comando corre desde el principio como trabajo del reactor de rutinas
             (tipo «fondo»), así que pasado fondo_s sigue tal cual y un reinicio de Artemis lo retoma; «para» lo detiene y
             el aviso de fin/fallo es el de siempre (también si terminó con Artemis cerrada). Windows, todos los comandos
             (20/12): el PowerShell caliente y su anfitrión ya no son hijos de Artemis (un lanzador que sale al momento:
             `taskkill /T` de arrancar.py no los alcanza; antes se llevaba hasta los de rutinas_worker), el anfitrión
             escribe el registro de cada comando al entregarlo y, si Artemis falta, su salida, su código y el tiempo
             máximo (que cuenta desde que PowerShell puede ejecutarlo); al arrancar, rutinas adopta esos registros y el
             motor los tiene antes de que init() vuelva. Órdenes cortas igual de rápidas (~8–10 ms en caliente).
             test_comando_reinicio_windows (Artemis hija real matada con taskkill /T como arrancar.py, comando con el
             timeout normal: resultado «listo» tras reiniciar, «para» tras reiniciar y en la sesión, rutinas_worker)
             5/5 seguidas con la CPU al 25–100 %; test_comando_rutina en Linux. Falta un reinicio real de la app.
5. [~] Permisos de administrador por el camino oficial (UAC / pkexec) y los 3 modos como único filtro de riesgo.
       (comando admin=si; probado sin abrir el aviso real; falta una prueba real con su aprobación)
6. [ ] Navegador y apps a fondo: más acciones directas por la extensión y por accesibilidad; captura solo como
       último recurso, contada en el banco de pruebas.
       - [x] Navegador por la extensión, sin capturas (verificado 20/12 con navegadores de prueba: Edge en Windows,
             test_navegador_windows; Chrome y Firefox en Linux, test_browser_bridge): pestañas sin tocar las suyas,
             lectura con títulos, tablas y etiquetas (también sin <label>, shadow DOM y marcos de la misma web),
             pulsar/escribir/subir por número o por texto visible/etiqueta (ambiguo → pregunta), rellenar varios campos
             y enviar comprobado (obligatorios, servidor), archivo adjuntado o soltado, avisos nativos de la página y
             ventanas emergentes como pestaña, esperar a que algo aparezca y desplazar hasta él, vídeo verificado,
             descargas comprobadas en disco; contraseñas/tarjetas solo por número (permiso). Spec 2318 → 2151 caracteres.
       - [ ] Lo mismo con sus webs reales (Gmail, YouTube, Netflix…) y su navegador de diario. En este PC Chrome está
             administrado y no deja cargar extensiones sin publicar (Edge sí): publicarla o permitirla por política.
       - [~] Publicar la extensión en Chrome Web Store, Edge Add-ons y Firefox (en Chrome gestionado no deja cargarla
             sin tienda); pasos para Jonathan con la cuenta de BizzGrowth. Hecho 20/12: 1.3.1 (es/en, homepage_url,
             Firefox declara websiteContent + browsingActivity, mín. 142), zips de las tres tiendas
             (`browser_build.py --tiendas` → dist/extension/, web-ext lint 0/0/0), fichas, justificaciones,
             respuestas de privacidad, imágenes y clic a clic en docs/tiendas/README.md; `STORE_IDS` en
             browser_install.py para los IDs que den Chrome y Edge. Falta: cuentas, subirla y pegar esos IDs.
       - [x] El banco carga la extensión en su navegador desechable (Edge en Windows, Chrome en Linux; versión de
             prueba por el relevo WebSocket de banco/relevo.py, el mismo de test_navegador_windows, con el
             browser_host.py real; sin tocar el registro ni los manifiestos del usuario) y `navegador` está registrada
             en las tareas del navegador. 8 tareas por la extensión (4 nuevas: rellenar con etiquetas, tabla, enlace a
             pestaña nueva, descarga) + 1 de accesibilidad aparte (web_precio_pro_uia). Seco 20/12: Windows 8/8 (con
             la sesión bloqueada; la de accesibilidad se omite porque necesita traer la ventana delante), Linux (WSL,
             Chrome 159) 8/8. Falta una corrida real (de pago).
       - [x] Etiquetas de estado para «rellenar» y «subir» en la app; revisar la regla del prompt «relee tras cada cambio»
             ahora que cada acción devuelve «ahora: …».
       - [~] Regla del prompt: «relee solo si su resultado no muestra ya el cambio («ahora: …», ✓, navegó) o te faltan
             los n de una página nueva» (prompt 7164 de 7200 caracteres; falta verla en una corrida real).
       - [x] Apps que no publican nada por accesibilidad (juegos, lienzos propios): elementos/leer/pulsar/escribir/esperar
             por el texto de la propia imagen de la ventana, leído en el PC (Windows: Windows.Media.Ocr con
             PrintWindow; Linux: RapidOCR con la imagen de X), también tapada; un clic en x,y va a la ventana donde se
             vio (la sigue si se movió, no si se cerró o la tapan); ver_pantalla de una ventana = solo su imagen.
             Verificado 21/12 con ventanas Tk de prueba: tests/test_app_muda_windows.py 14/14, tests/test_app_muda.py
             (WSL, Xvfb + metacity) 13/13. Falta con un juego real (Minecraft) y un lanzador CEF.
       - [x] Apps Electron: Linux las abre (y reabre si ya estaban sin ella) con --force-renderer-accessibility antes de
             «--»; Windows no lo necesita (Chromium arma su árbol cuando UI Automation pregunta; verificado con VS Code).
             leer en VS Code da el archivo o el proyecto que muestra (nunca .env ni credenciales). tests/test_electron_flag,
             test_leer_electron (Windows y WSL). Falta probarlo con una app Electron real en Linux.
       - [x] Archivos: índice propio de la carpeta personal (buscar.py; Linux plocate/updatedb, Windows y Linux sin
             plocate su propio SQLite con trigramas), cada 30 min a baja prioridad; palabras en cualquier orden, sin
             tildes, contenido (rg o recorrido acotado); OneDrive solo en la nube nunca se abre. tests/test_buscar.py
             (Windows; WSL con plocate y sin él). En este PC: 276 000 entradas en ~30 s, búsquedas de 10–150 ms.
       - [x] Capturas: 20 por tarea y 200 al día, en Ajustes y en vivo (0 = sin límite); tests/test_capturas_limite.py.
       - [~] Tareas que actúan: hasta pasos_max (30, Ajustes) mientras avanzan; correcciones y quejas van a la tarea en
             marcha (regla del router); la conversación se encadena y cuenta desde que empieza a hablar; borrar dice qué;
             automejora con la verdad (modo + trabajos de fondo). Pruebas sin modelo: test_engine_lotes,
             test_conversacion_cadena, test_automejora_verdad. Falta verlo con voz real.

## Pasar a este repo lo que se hizo en el Linux de Jonathan (21/12)
Su Linux sigue con la copia vieja (linux-ui, versiones 1.0.8–1.0.12 del 20/12, hechas allí por otras sesiones de
Claude) que no está aquí. Se pasa todo, para Linux y Windows, cada frente en su worktree (Aura-wt/<frente>):
- [x] Micrófono y oído (21/12, 0da376e; falta probarlo en vivo): DeepFilterNet + puerta de ruido (Windows por ONNX), solo despierta con su nombre, seguimiento
      encadenado, «Artemis» suelto → «¿Sí?», nombre mientras habla la calla, Artemis≠Laura, frases cortas confirmadas, Omitido,
      voz que no se pierde, anillo verde del puntero. (port-oido)
- [x] Bóveda de cuentas y tarjetas (21/12, a15e307), extensión 1.2.5/1.2.6, sudo con ventana del sistema, comandos que nunca esperan
      teclado ni ven las claves, incógnito. (port-boveda)
- [x] Capturas 20/tarea y 200/día (21/12, b64e48c) ajustables, índice propio de archivos, ventana delante antes de capturar, apps
      Electron con accesibilidad, OCR, permisos que dicen qué borran, corregir la tarea en marcha, 30 pasos, honestidad
      de mejoras. (worktree del agente)
- [ ] Después: migrar su Linux a este repo (scratch migrar_linux.sh) para que haya una sola copia.

## Conectores (20/12) — conectar en 1 a 3 clics
Lo que pidió: que Artemis use los servicios por su API, no por el navegador (revisar Gmail por el navegador es lento y
torpe): Google (Gmail, Calendar, Drive, Contactos, Tasks, Docs/Sheets…), Outlook/Microsoft 365, GitHub, Azure,
Vercel, Render, Notion, Obsidian y muchos más; los mismos que tiene Claude (Gmail, Calendar, Drive, Notion, Canva,
Figma, Miro, Lucid, Shopify, Typeform, Vercel, Hostinger, Stripe, Atlassian, Slack, Linear, Microsoft 365…). El
usuario solo pulsa «Conectar» y aprueba en la página del servicio. Lista completa con calificación de cada uno
(probado, clics, qué puede hacer) y validar todos. Decirle a Jonathan qué debe hacer con sus cuentas de empresa
(registrar apps OAuth, verificaciones) para que a ningún usuario se le complique.
- [~] Catálogo completo y calificado (servicio, vía: MCP remoto con OAuth / API con OAuth / clave / local, clics).
      (conectores/catalogo.json + CATALOGO.md: 49 servicios, sondas sin cuenta del 20/12)
- [~] Núcleo: OAuth 2.1 con PKCE y vuelta a 127.0.0.1 (sin secretos en el repo), registro dinámico para MCP
      remotos, tokens cifrados en el almacén del sistema (Credential Manager / Secret Service), renovación sola.
      (test_conectores con servidores falsos en Windows y Linux; Secret Service sin probar: WSL no tiene llavero)
- [~] Una herramienta compacta para el motor (no 100 herramientas en el prompt): descubrir y usar acciones bajo
      demanda; las acciones de riesgo (enviar, borrar, pagar) pasan por los 3 modos.
      (`conector`: registrada en aura_app en Windows y Linux; su descripción lista lo conectado. Probado real 20/12:
      calendario, correos sin leer y notificaciones de GitHub por voz, 2 llamadas y ~3 s cada una, 0,0005 USD)
- [~] Ajustes → Conectores: un botón por servicio, estado, desconectar. (test_conectores_ajustes, Qt sin pantalla)
- [ ] Probar cada conector con una cuenta real cuando Jonathan conecte la suya; sin eso queda [~].
- [x] Google con cuenta real (20/12): app OAuth «Artemis» en el proyecto BidStimate de solopvppro@gmail.com (modo
      Prueba, usuario de prueba solopvppro; 7 APIs habilitadas; 10 permisos declarados; cliente «Artemis escritorio»).
      client_id y secreto solo en %APPDATA%\Aura\conectores_clientes.json de su PC (nunca en el repo). Validado:
      Calendar próximos, Gmail buscar, Drive buscar, Contactos buscar, Tasks listas, Docs leer, Sheets leer.
      Fallo hallado y corregido: Google muestra una casilla por servicio; sin marcarla Artemis decía «conectado» y
      todo daba 403. Ahora compara lo concedido con lo pedido y lo dice (test_conectores_permisos).
      Falta para el público: marca (logo, inicio y política en bizzgrowth.com, dominio verificado), revisión de
      Google (sensibles) y CASA (Gmail/Drive completos); el secreto de escritorio tendría que ir en el instalador.
      Usuarias de prueba: solopvppro@gmail.com y dayannerojas44@gmail.com (dayannerojas@bizzgrowth.co no es cuenta de
      Google: Google la rechaza). Publicar fuera de «Prueba» pide página de inicio y política en un dominio propio
      (bizzgrowth.co, cuando la web sea prioridad).
- [x] Google en producción (20/12, 23:xx): dominio bizzgrowth.github.io verificado en Search Console (archivo en el repo
      Bizzgrowth/bizzgrowth.github.io), marca con inicio/privacidad/términos de GitHub Pages, app publicada «En
      producción»: cualquier cuenta de Google puede conectar (aviso «app no verificada» y tope de 100 usuarios hasta
      la verificación); se acabó el reconectar cada 7 días. Falta: enviar a verificación (video + CASA para Gmail/Drive).
- [~] Cuentas reales (20/12): Trello, Miro, Canva, Supabase, Render (clave de solo lectura) validados. Spotify: app
      registrada, pero la Web API exige Premium al dueño (cuenta ncrgr). Atlassian: el sitio de Dayanne pide que su
      administrador autorice «Atlassian MCP». Stripe y PayPal: piden la contraseña de Jonathan (Stripe creó una cuenta
      vacía acct_1Uox4BFrod2rxqce al entrar con Google).
- [x] GitHub con cuenta real (20/12): OAuth App «Artemis» de la organización Bizzgrowth, Device Flow, client_id público
      Ov23liR6eyFYGZw4bzN8 en catalogo.json (sin secreto). Validado con ldikay99: repos y notificaciones.
- [~] Códigos por correo (pedido de Jonathan, 20/12): con Gmail/Outlook conectado, cuando una vinculación o un inicio
      de sesión pide un código enviado por correo, Artemis lo busca ella misma (solo el correo de ese servicio, de los
      últimos minutos, durante una tarea que el usuario pidió), lo escribe y sigue; nunca lo dice en voz alta ni lo
      reenvía. Probado a mano el 20/12 con Vercel (2 códigos leídos con el conector de Gmail; Vercel conectado y
      validado: proyectos y despliegues). Hecho 20/12: acción «codigo» en Gmail/Outlook (solo devuelve el código, enmascarado «••••••» en registros,
      memoria, recetas y respuestas; real: código de Vercel encontrado). Falta verlo usado solo en una vinculación real.
- [x] Notion con cuenta real (20/12): MCP oficial; Artemis entró con el código de correo que leyó de Gmail; búsqueda OK.
- [~] Los 9 sin vía (20/12): Asana, HubSpot y Figma con clave (hechos, sin cuenta real); Shopify tiene el CIMD
      publicado y espera acceso de socio de Shopify; Spotify espera registrar su app (client_id); Slack y Zoom piden app revisada
      (Marketplace / App Review); Box sin vía sin secreto; Keep sin API para cuentas personales.
- [x] Vercel con cuenta real (20/12): clave «Artemis» de 1 año, todos los proyectos; proyectos y despliegues leídos.
- [x] Web pública en GitHub Pages (20/12, rama main /docs): https://bizzgrowth.github.io/Aura/ (inicio), privacidad.html
      (Uso Limitado de Google), terminos.html y el CIMD cliente.json (application/json) = cimd_url; todo HTTP 200.
      Falta: verificar bizzgrowth.github.io en Search Console para la marca de Google; Shopify responde
      unauthorized_client al CIMD (acceso anticipado: pedir acceso de socio).
- [ ] Microsoft: SoloPvPPro@hotmail.com no tiene directorio; Entra dice «La capacidad de crear aplicaciones fuera de
      un directorio está en desuso. Para obtener su propio directorio, puede unirse al programa para desarrolladores
      de M365 o registrarse en Azure.» Falta un directorio (Microsoft 365 de BizzGrowth o cuenta gratis de Azure).
- [ ] Varias cuentas de un mismo servicio a la vez (hoy, una por servicio).

## Recuperar lo cerrado y otros sistemas
- [x] Lo que se cierra (pestaña, ventana, app, documento, terminal), lo cierre ella o él, se puede volver a abrir (`reabrir`,
      tests/test_reabrir.py: apps, Brave, Firefox, con y sin extensión; probado en Linux, en Windows aún no).
- [ ] Safari: solo existe en macOS. Aquí se reconoce su nombre y se dice la verdad. La versión de macOS debe manejarlo como a
      los demás: extensión web de Safari (la misma de browser_ext, empaquetada con Xcode) y AXUIElement en lugar de AT-SPI.
