# Cambios de Aura

Lo que cambió en Aura, lo más reciente arriba. Aura lo lee con su herramienta `novedades` para saber qué
puede hacer ahora y, si algo de esto falla, pedir la mejora (`mejora iniciar`). Quien cambie el código
(Claude Code, los agentes de mejora) añade aquí una línea por cambio visible: `- [área] qué cambió (cómo se usa)`.
Cada tanda nueva abre un encabezado `## X.Y.Z · AAAA-MM-DD` (sube Z por arreglos, Y por funciones nuevas).

## 1.3.0 · 2026-12-20
- [permisos] Comandos como administrador (admin=si): el sistema te pide permiso con su propio aviso (UAC en Windows, contraseña de polkit en Linux); Aura nunca se lo salta y sus 3 modos siguen decidiendo si pregunta antes.
- [memoria] Lugares: recuerda dónde está lo que abrió o encontró (archivos, carpetas, apps, webs, ventanas) con las palabras con que se lo pediste; antes de usarlo comprueba que sigue ahí y, si ya no está, lo busca y, si no aparece, te pregunta.
- [memoria] Recetas: lo que funcionó para un pedido se repite. Si pides exactamente lo mismo y son pasos seguros (abrir, enfocar, música, volumen), lo hace sin consultar al modelo (0 llamadas); si algo sale distinto, sigue pensando desde ahí. Para pedidos parecidos le llega una pista corta («Lo resolviste así antes: …»).
- [memoria] Lecciones: guarda qué falló, por qué y qué funcionó después (también cuando la corriges) y lo consulta antes de actuar en pedidos parecidos para no repetir el error.
- [mejoras] Una mejora que falla ya no avisa a la primera: lo reintenta sola con el error a la vista (más turnos y esfuerzo, luego otro agente; 2 reintentos, ajuste «mejora_reintentos»). Solo si se agotan dice en una o dos frases qué falló, qué probó y qué necesita.
- [mejoras] Cada mejora se verifica antes de darla por buena: que cambió algo, que compila, sus pruebas (TEST:, y las PRUEBA: que escriba el agente) y que el fallo ya no se reproduce (REPRO:); si no, se deshace y se reintenta.
- [mejoras] Se aplican de verdad: al terminar se reinicia en el siguiente momento tranquilo (como mucho 2 min sin conversación, nunca con una tarea, una pregunta o mientras habla), y al arrancar comprueba que lo que corre es el cambio y dice «Hecho y aplicado: …»; si no, se reinicia una vez más y, si sigue sin estar, lo dice con la causa.
- [mejoras] El semáforo de cada mejora llega siempre a la conversación (reintentos, lista, reiniciándose, aplicada); lo que no alcanzó a decir lo repite. «¿Qué pasó con la mejora?» se contesta desde su registro (intentos, pruebas, causa); «reintenta la mejora mN» la vuelve a lanzar.

## 1.2.0 · 2026-12-20
- [windows] Aura funciona en Windows con las APIs del propio sistema: ventanas, botones y campos (UI Automation), teclado y ratón, volumen y lo que suena (Core Audio), barra de tareas, apps del menú Inicio y comandos de PowerShell.
- [windows] Oído y voz en Windows: micrófono y altavoces por winmm, con la cancelación de eco del propio Windows (su voz y lo que suena en el PC no le llegan al micrófono).
- [interfaz] Nueva interfaz en Qt, igual en todos los sistemas: la gota, las ondas, los dibujos (transparentes y sin bloquear clics), el menú, Ajustes, la tarjeta de aprobación y la bandeja.
- [ajustes] «Abrir Aura al iniciar sesión» (Windows y Linux).
- [windows] Instalador (aura\install.ps1, con -Desinstalar) y arranque con reinicio automático si se cae (aura\arrancar.py).
- [windows] Rutinas, descargas e instalaciones en segundo plano: cada trabajo se para junto con todo lo que lanzó, con prioridad baja; comandos en PowerShell; instalaciones con winget para tu usuario primero (lo de todo el equipo pasa por tu aprobación y el aviso de administrador de Windows).
- [windows] Los encargos y mejoras con Claude Code, Grok CLI y agy funcionan en Windows y se paran junto con todo lo que lanzaron.
- [windows] Puente con el navegador: conexión local con clave, registrado para Chrome, Edge, Brave, Vivaldi, Opera y Firefox.
- [interfaz] La gota ya no se pone encima de lo que señala o dibuja: se aparta al lado libre más cercano.
- [mejoras] El cerrojo de edición ya no puede quedar en manos de dos a la vez (también en Linux).
- [permisos] Un `curl -X POST` o `-F` cuenta como «enviar» (antes pasaba como comando normal).
## 1.1.0 · 2026-12-20
- [producto] Aura es su único nombre en todo: código, ajustes, carpetas, lanzador y la presentación del producto (README con su imagen e icono).
- [ajustes] Fuera opciones heredadas que no hacían nada (modo Control, leer con la voz del sistema, la línea del modelo antiguo); queda «Cambiar claves (.env)».
- [datos] Ajustes y registros en ~/.config/aura; modelos locales (oído, detección de voz, memoria) en ~/.local/share/aura/models.
- [instalación] aura/install.sh prepara el entorno del oído con uv, descarga los modelos locales y crea el lanzador «Aura».

## 1.0.7 · 2026-12-20
- [comando] Un comando largo (ffmpeg, descargas) ya no la deja muda: en pantalla se ve el tiempo y su última línea cada 2 s, y si pasa de 12 s lo dice una vez (ajustable en Ajustes).
- [comando] «Para» detiene de verdad el comando y todo lo que lanzó.
- [comando] Un comando ya no ocupa teclado y ratón: mientras corre puedes pedirle otras cosas.
- [oído] «¿Quién eres?», «preséntate», «¿qué sabes hacer?» ya no se toman como «¿qué estás haciendo?»: se presenta. Una pregunta de estado dudosa la decide el modelo.
- [memoria] Inicio fresco (memory.fresco()): aparta todos los recuerdos y el historial anterior sin borrarlos; restaurar_fresco() los devuelve.
- [identidad] Al presentarse dice que es de BizzGrowth y no nombra a nadie: los nombres de quién la creó ya no están en sus instrucciones; solo los consulta (aura_diagnostico origen) si se lo preguntan.
- [mejoras] Nunca empieza ni propone una mejora de su código mientras le hablas o grabas: espera 15 min sin hablarle (ajustable en Ajustes).
- [mejoras] Sabe qué mejoras o encargos tiene en marcha o acaban de terminar, así que no niega una que está haciendo.

## 1.0.6 · 2026-12-20
- [voz] Usa 4 modelos de voz de Google con la misma voz (Zephyr): cada uno tiene 100 frases al día, así que llega a 400 antes de quedarse sin voz.
- [voz] Si se acaba el cupo de la voz, vuelve a probar cada 10 minutos (ajustable en Ajustes → Voz): al activar la facturación recupera la voz sola, sin esperar a medianoche.
- [oído] «¿Por qué no puedes hablar otra vez?» ya no se toma como «repite lo último»: lo contesta.
- [dibujo] Señalar un icono de la barra por una de sus palabras («icono de Brave» → Brave Web Browser) lo encierra en un círculo. Señalar un icono de la barra con una frase larga («Brave en la barra de tareas») marca el icono; antes marcaba la ventana entera y parecía una línea alrededor de la pantalla.

## 1.0.5 · 2026-12-20
- [voz] Puede usar una clave propia para la voz (GEMINI_TTS_API_KEY en .env), con su propio cupo, separado del oído.
- [navegador] Pantalla completa de un vídeo como lo harías tú: trae la ventana al frente, lo intenta por la página y, si el navegador exige un gesto real, pulsa de verdad la tecla del reproductor (f) y comprueba que quedó a pantalla completa; nunca dice que lo hizo sin verlo. Extensión 1.2.3.
- [navegador] «Vamos a ver…» trae el navegador al frente en vez de dejarlo de fondo.

## 1.0.4 · 2026-12-20
- [voz] Habla siempre en el idioma en que le hablaste (se lo dice a la voz); antes, con la voz de respaldo, a veces salía en inglés o mezclado.
- [mejoras] Si una mejora falla, dice por qué en palabras claras; y «¿por qué falló?» lo mira de verdad en vez de contestar de memoria.
- [navegador] Ya no se corta a mitad de una tarea por leer la página tras cada clic (el freno de bucles cuenta solo lecturas sin acciones en medio).
- [navegador] En una página de reproductor (Netflix) espera hasta 5 s a que aparezca el vídeo antes de decir que no hay.
- [navegador] Si vas a ver algo («vamos a ver la serie»), trae la ventana al frente.
- [navegador] «Pausa todo lo que suena» pausa cada pestaña que suena (por la extensión), no solo una.
- [navegador] Se recarga sola cuando hay una versión nueva de la extensión, y puede recargarla si se lo pides.
- [oído] «Eso es lo que te digo que pauses» ya no la pausa a ella si no está haciendo nada.
- [interfaz] El panel muestra la conversación: Tú, Aura y lo Omitido (con el motivo), cada uno con su color.
- [interfaz] Los pasos salen en español con ñ («Mirando pestañas», «Cerrando la pestaña»).

## 1.0.3 · 2026-12-20
- [navegador] Abrir o buscar ya no reemplaza una pestaña que muestra otra cosa (p. ej. el vídeo que estás viendo): usa una nueva. Necesita la extensión 1.2.1.
- [navegador] Al cerrar la pestaña activa, sabe qué pestaña puso el navegador al frente y que no es la que le pediste.
- [oído] Si la nube cambia una palabra que dijiste por un nombre de su lista (Dani → Dayanne), se queda con lo que oyó el PC.

## 1.0.2 · 2026-12-20
- [navegador] La lista de pestañas empieza por cuántas y cuáles están sonando (antes, con más de 50 pestañas, podía no ver alguna que sonaba).

## 1.0.1 · 2026-12-20
- [oído] Sesión: si le hablaste hace menos de 2 minutos (ajustable en Ajustes), lo que dices sin «Aura» ya no se descarta a ciegas; el modelo decide si era para ella.
- [versión] Sabe su versión en marcha y la del código (novedades).

## 1.0.0 · 2026-12-20
- [voz] Si alguien habla mientras ella habla, baja la voz y sigue; solo se calla si lo dicho era para ella.
- [voz] Habla siempre en femenino.
- [oído] Todo lo que llega al micrófono son personas: ya no descarta lo que dices porque suene música o un vídeo.
- [oído] Si la llamas «Aura» y la transcripción de la nube se come el nombre, la del PC lo reconoce igual.
- [oído] En plena conversación, el filtro rápido ya no puede descartarte solo: decide el modelo viendo lo último que ella dijo.
- [memoria] Recuerda los últimos 20 minutos de conversación aunque se reinicie o se caiga; sabe si un reinicio cortó una petición.
- [memoria] Puede actualizar recuerdos (memoria actualizar), además de buscar, guardar y olvidar.
- [identidad] Sabe quién la creó desde ~/.config/aura/perfil.json; no supone quién le habla. Sabe dónde está su propio proyecto por dónde está instalada.
- [navegador] Extensión propia (Brave, Chrome, Firefox y demás): lee páginas, pulsa, escribe, cambia pestañas sin teclado ni ratón y sin traer la ventana al frente.
- [navegador] Abrir reutiliza la pestaña del mismo sitio; espera a que la página cargue antes de seguir.
- [navegador] Si un clic no abre una fila (Drive, Gmail, tablas), reintenta con doble clic y luego Enter; dice si la página cambió.
- [navegador] Con un diálogo abierto, lee primero sus botones y no pulsa lo que queda detrás.
- [navegador] Controla el vídeo/audio de la página (estado real, play/pausa sin alternar, adelantar, volumen, pantalla completa).
- [navegador] Lista imágenes y lo que la página carga por la red, y descarga cualquiera (también archivos y carpetas de Drive).
- [descargas] Herramienta medios: baja vídeo o audio (mp3) de YouTube y ~1800 webs en cualquier calidad, y álbumes de imágenes; a ~/Descargas, avisa al terminar.
- [escritorio] Sabe en qué escritorio virtual estás, qué hay en cada uno, y cambia de escritorio o mueve ventanas entre ellos.
- [permisos] Solo pide permiso según el modo (manual, normal, auto); en auto solo pagar, contraseñas y borrar para siempre. La ventana de aprobación tiene el estilo de Aura.
- [interfaz] El panel ya no puede quedar invisible mientras escribes en él.
- [estabilidad] Arreglada la causa probable de las caídas de golpe (accesibilidad usada desde dos hilos).
- [micrófono] Ajustes del micrófono con controles reales: supresor (intensidad), mantener la voz, volumen, eco, mejora de voz, escucharte en tiempo real.
