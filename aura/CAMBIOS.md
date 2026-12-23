# Cambios de Artemis

Lo que cambió en Artemis (hasta la 1.11 se llamó Aura), lo más reciente arriba. Ella lo lee con su herramienta `novedades` para saber qué
puede hacer ahora y, si algo de esto falla, pedir la mejora (`mejora iniciar`). Quien cambie el código
(Claude Code, los agentes de mejora) añade aquí una línea por cambio visible: `- [área] qué cambió (cómo se usa)`.
Cada tanda nueva abre un encabezado `## X.Y.Z · AAAA-MM-DD` (sube Z por arreglos, Y por funciones nuevas).

## 2.4.0 · 2026-12-23
- [otras IAs] «Escríbele a Claude que haga X» va en un solo paso a la terminal que ya tienes abierta, dicho con mis palabras y para quien lo lee. Si fuera a copiar tu frase tal cual, me paro y la redacto; lo que me dictas exacto sí va igual.
- [permisos] Un mensaje para otra IA ya no cuenta como un comando de consola: antes pedía entre 2 y 4 permisos, ahora uno en manual y ninguno en normal ni auto. Mirar una terminal no pide nada. «!orden» y lo que lleve algo peligroso siguen preguntando.
- [otras IAs] Un mensaje ya entregado no se repite mientras la otra IA piensa.

## 2.3.1 · 2026-12-23
- [idioma] Contesto en el idioma en que me hablan aunque la frase lleve el nombre de un programa: «draw a circle in Blender» me sonaba a inglés solo a medias y contestaba en español.

## 2.3.0 · 2026-12-23
- [apps] Una guía puede preguntarle al propio programa qué cambió desde que se escribió («al dia: orden» en su segunda línea): así sigo a un programa que crece cada día sin que nadie reescriba la guía.
- [navegador] En una página con línea de comandos espero su respuesta aunque esté ocupada (hasta 6 s) y, si no llega, no repito la orden: antes podía hacerla dos veces (extensión 1.5.2).

## 2.2.3 · 2026-12-23
- [ventanas] Cuando me reinicio sola ya no abro mi menú encima de lo que estés haciendo.
- [navegador] Si me pides algo en una página que se está abriendo, espero a que me pueda contestar en vez de fallar (extensión 1.5.1).

## 2.2.2 · 2026-12-23
- [cerebro] Sé siempre qué versión soy y, si no se me oye, por qué (sin saldo, voz apagada), sin tener que mirarlo.

## 2.2.1 · 2026-12-23
- [voz] «Leer las respuestas en voz alta» en Ajustes ya me calla de verdad, también a media frase; antes no hacía nada.

## 2.2.0 · 2026-12-23
- [nombre] Me llamo Artemis. Me reconozco por cómo suena («arte mis», «Artemiss»), en cualquier idioma, y ya no confundo mi nombre con «ahora» o «Laura». Si dices «Aura» también contesto.
- [oído] Ves tus palabras mientras hablas y el texto está listo casi al callarte, también en frases largas. Usa el reconocimiento de Google Chrome, gratis; se apaga en Ajustes («Escribir en vivo lo que digo»).
- [oído] Sin ese dictado, una frase larga ya no se transcribe entera en cada pausa: sale antes y sin perder trozos.
- [oído] «Claude» ya no se me convierte en «Cloud», ni un «hola, sí» en el nombre de alguien.
- [conversación] Si preguntas algo mientras te contesto, no corto la respuesta anterior: oyes las dos. Y contesto a lo que me comentas sin decir mi nombre justo después de hablar.
- [ventanas] «Vamos a la terminal», «llévame al navegador» o «no lo estoy viendo» te la ponen delante, también si pides algo más en la misma frase.
- [gmail] Mando a la papelera todos los correos de una búsqueda de una vez (hasta 5000) y puedo recuperarlos.
- [voz] Si estoy callada sé decirte por qué: lectura apagada, altavoz silenciado o sin saldo.
- [navegador] Escribo las frases de una vez, como un teclado de móvil: en una línea de comandos web ya no se me parte la orden en cada espacio.
- [navegador] Veo lo que la página me contesta (errores, avisos, la respuesta de una consola) sin tener que volver a leerla entera.
- [navegador] Puedo escribir en una página el contenido de un archivo, entero o línea a línea con Enter (`navegador escribir`, `archivo=`). Claves y secretos, nunca.
- [guías] Aprendo a usar una app concreta con una guía: un texto en `~/.local/share/aura/guias/` cuya primera línea dice `cuando: Nombre de la app`. La leo solo cuando trabajo en esa app.
- [mejoras] Al juntar dos mejoras, la segunda comprobación ya no puede dar por bueno el código anterior.
- [privacidad] El menú dice la verdad de tu voz: a Google con el dictado en vivo, a Gemini, o solo en este ordenador.
- [mejoras] Si comentas algo de mis automejoras («me parece increíble verlas») ya no lo tomo por un pedido ni gasto una mejora en ello; solo si me lo pides («automejórate», «haz una automejora de…»), y una sola vez.
- [conversación] Si me comentas algo sin pedirme nada, te contesto en vez de quedarme callada, también si no dices mi nombre y sigues la charla. En una llamada sigo en silencio.
- [conversación] Con varias peticiones abiertas a la vez ya no se pierden ni se mezclan los bloques: cada respuesta queda entera en la suya (también la que no llego a decir en voz alta), lo que cancelas en cola se recuerda, y tras reiniciarme no entran en la charla las mejoras ni lo que no era para mí.
- [sonido] «Pausa el vídeo de YouTube» mientras ves otro vídeo pausa el de YouTube y no el que tienes delante.
- [sonido] Puedes decir qué es en vez de su título: «silencia la reunión», «calla la llamada», «pausa la música» (si suenan varias, todas), en cualquier idioma.

## 2.1.0 · 2026-12-22
- [mensajes] En WhatsApp y otros chats veo de quién es el chat abierto antes de escribir, y cada mensaje sale una sola vez aunque la página vaya lenta. «Envía 10 mensajes» tarda la mitad.
- [navegador] Distingo los botones iguales de cada tarjeta: «añade al carrito los dos más baratos», «borra este proyecto y no el otro».
- [navegador] Veo las opciones de las listas y elijo por su nombre («Colombia»); al marcar una casilla sé al momento si quedó marcada.
- [navegador] Trabajar en una pestaña que no estás viendo es diez veces más rápido (de 4 s a 0,4 s por acción), y pausar su sonido también va al momento.
- [sonido] Con el equipo muy cargado leo el sonido otra vez; si aun así no puedo, te lo digo, en vez de «No suena nada».
- [navegador] Si la página dice «Cargando…» espero a que llegue el contenido, en vez de leerla a medias.
- [cerebro] Mirar dos veces lo mismo ya no corta la tarea: sigo con lo que ya leí.
- [sonido] Varias excepciones de una vez: «calla todo menos Spotify y la reunión», «todas las pestañas menos YouTube».
- [sonido] «Calla todo menos Spotify» deja sonando Spotify; antes podía callarlo también. Entiendo «este vídeo», «todas las pestañas» y «todo menos X» en cualquier idioma.
- [sonido] Pausar, silenciar o cambiar el volumen tarda la mitad: actúo a la primera, sin mirar antes qué suena.
- [sonido] «Pausa» mientras miras otra app pausa la pestaña que tienes a la vista en el navegador, no todo lo que suena.
- [descargas] En Wikimedia y galerías parecidas, donde el enlace «foto.jpg» lleva a una ficha, guardo la foto y no me rindo (extensión 1.4.1).
- [navegador] Si Brave tumba mi extensión (le pasa a veces descargando), vuelvo en medio segundo y termino lo que hacía; antes me quedaba hasta 30 s sin navegador.
- [descargas] Cada foto sale una sola vez en la lista y conserva su nombre.
- [descargas] «Baja las tres primeras» funciona sin listar antes: las cuento de mayor a menor.
- [sonido] Nada más pausar un vídeo ya digo que está en pausa; y pedirlo dos veces seguidas no silencia la pestaña.
- [cerebro] Si me pides código o una orden («print(x=1)»), ya no se borra de mi respuesta; solo callo las llamadas a mis propias herramientas.
- [mejoras] Empiezo al momento: ya sé de antemano quién puede hacerla (antes tardaba hasta 18 s en contestarte).
- [mejoras] La lista dice también cuáles son anteriores a las ramas, y en mi código puedo buscar varias palabras a la vez («a|b»).
- [sonido] «¿Qué está sonando?»: te digo todo, apps y pestañas, cuáles están silenciadas o en pausa, si es una ventana privada y en cuál estás tú (`media` estado).
- [sonido] Pauso, silencio o cambio el volumen de una sola pestaña o app sin moverte de donde estás; también «las otras» o «todo menos Spotify». Si algo sigue sonando, te lo digo.
- [descargas] Guardo la imagen o el vídeo de la página, varias a la vez o todas, en su tamaño mayor, y compruebo que el archivo sea lo que dice. Lo protegido (DRM) no se puede y te lo digo. Trae la extensión 1.4.0.
- [descargas] Las galerías bajan 50 imágenes como mucho salvo que pidas otra cantidad; si el sitio frena, te entrego lo que llegó y te digo que faltó algo.
- [oído] A distancia con Chrome Remote Desktop: mientras estés conectado oyes allí lo que suena aquí (mi voz, los vídeos), y si abres su micrófono te escucho por él sin que cambies nada; el de casa sigue atento cuando el otro calla. Se apaga en Ajustes → Micrófono. Si su micrófono no sale en esa web, `python3 aura/remoto.py micro` lo prepara.
- [mejoras] Me mejoro con Claude; si no puede, con ChatGPT (Codex) si está instalado y con tu sesión; los demás solo por si acaso, y te digo cuál y por qué. Si me pides uno concreto, ese.
- [mejoras] Lo que pides después («pídele también…», «que siga», «ahora lo otro») sigue en la misma sesión, con su contexto, aunque ya hubiera terminado. Un tema distinto va en otra, a la vez.
- [mejoras] Cada mejora vive en su copia y su rama: se pone al día con mi código de ahora, se prueba otra vez y solo entonces se une. `mejora` accion=lista dice de cada una su rama y si ya está unida.
- [mejoras] Un pedido con tres partes o más se reparte entre subagentes, y cuento cómo va cada parte.
- [mejoras] Si un trabajo falla digo la causa, y reintento cuando es pasajera (sin internet, servicio saturado, membresía que se renueva pronto).
- [terminal] Abro Claude, Grok u otra IA en una terminal y compruebo que empezó: ya no me quedo en «¿confías en esta carpeta?». Le puedo seguir hablando sin tocar tu teclado, y leo también las que abriste tú.
- [oído] Órdenes cortas justo después de hablar conmigo («ciérralo», «súbele», «close it», «fecha»…): ya no las ignoro por no decir mi nombre, y ahora en más idiomas que el español.
- [oído] Nada más arrancar ya conozco los nombres de tus programas y ventanas (antes tardaba 90 s, y en ese rato los oía mal).
- [oído] Si me preguntas por qué te ignoré, `aura_diagnostico` que=oido dice lo último que oí y la razón de cada una.
- [memoria] Si te ignoré, ya no digo que no: ese registro enseña también lo que oí y dejé pasar, con su razón.
- [memoria] «¿Qué fue lo último que te pedí?» lo contesto de una mirada: `aura_diagnostico` que=registro da una línea por encargo (qué pediste, qué hice y cómo salió), y desde=fecha u hora empieza ahí.
- [control] «Para» o una corrección dichas justo cuando empiezo a pensar hacen efecto al momento (antes podían esperar a que llegara la respuesta).
- [cerebro] Si me repites una pregunta, entiendo que lo que dije no te sirvió: vuelvo a comprobarlo en vez de repetir la misma respuesta.
- [idiomas] Contesto en el idioma en que me hablas aunque la conversación venga en otro.
- [ajustes] El ajuste de la tecla Escape ya sale en tu idioma.
- [estabilidad] Dos lecturas de disco que podían parar el puntero 0,7-0,8 s ya no las hace la interfaz. Queda anotado cuánto duró cada congelón y si se paró todo el programa.
- [control] Escape dos veces seguidas me para del todo, estés en la ventana que estés (tres veces en una terminal). Se apaga en Ajustes → «Pararla con la tecla Escape».
- [control] Si estás moviendo el ratón o escribiendo, espero a que hagas una pausa antes de usar el puntero o el teclado (4 s como mucho).
- [oído] Ocupo unos 330 MB menos y mi oído ya no se va al disco cuando el equipo se llena: la primera frase tras un rato ya no llega tarde.
- [oído] Detecto si el sonido corre sin prioridad, que hace perder trozos de tu voz con el equipo cargado (`aura_diagnostico` que=oido); `install.sh --sistema` lo arregla.
- [programas] Con el equipo cargado ya no leo un diálogo a medias (veía «No» sin el «Sí»), ni los atajos de un menú me tapan sus últimas opciones. Al marcar una casilla digo cómo quedó.
- [estabilidad] Mi interfaz tampoco se va al disco. Cada congelón queda anotado con su causa: procesador, cola o disco.
- [navegador] Si estás escribiendo en otra ventana, abrir una página ya no te quita el teclado: la dejo detrás y te lo digo. Si no estás escribiendo, la traigo delante, también en Firefox (extensión 1.3.1).
- [estabilidad] El puntero ya no se para un momento al empezar cada tarea.
- [estabilidad] Arreglados los cierres de golpe: un hilo mío liberaba objetos de las ventanas fuera de su sitio. El puntero ya no se congela al mostrar órdenes en marcha, y la interfaz no espera al clasificador ni a la base de datos.
- [oído] Te oigo desde el arranque: lo que digas mientras cargo se guarda y lo atiendo. Si me reinicio en mitad de una conversación, sigo en ella sin que repitas mi nombre.
- [oído] Una frase que mi modelo local no entiende ya no se tira en silencio: la rescato con la nube. Y si Gemini no tiene saldo te lo digo, en vez de parecer sorda.
- [idiomas] Oído, voz, avisos e instrucciones siguen los idiomas que elijas en Ajustes («Idiomas que hablas»); sin elegir, el del sistema.
- [navegador] Cada acción me devuelve cómo quedó la página, puedo pulsar por el nombre visible, encadenar varios pasos en una llamada, ir atrás y adelante, y manejar marcos y componentes web (extensión 1.3.0).
- [escritorio] Clic derecho en carpetas y listas: leo las opciones del menú en algo más de un segundo (antes fallaba tras 17-19) y las uso, por ejemplo «Extraer aquí».
- [escritorio] Visual Studio Code y similares: escribo en el editor y en la paleta de comandos, y compruebo que entró.
- [escritorio] Leo el texto de programas que no publican botones unas cuatro veces más rápido en una pantalla llena, y solo releo las líneas que cambian.
- [teclado] Si otro programa se queda con el teclado y nadie puede escribir, lo detecto, digo cuál es y lo suelto («mira qué pasa con el teclado»). No toco pantallas de bloqueo ni máquinas virtuales.
- [órdenes] Las órdenes largas pasan solas a segundo plano y te aviso al terminar o fallar. Si algo pide sudo, uso la contraseña que me des solo para esa orden; no la guardo.
- [automejora] Sin límite de una: las mejoras hacen cola y trabajan en una copia de mi código. Si a una IA se le acaban los turnos o el cupo, sigue ella misma o la siguiente. Me preguntan sus dudas, les contesto, y puedes mandarles aclaraciones.
- [privacidad] Las contraseñas que digas en voz alta y lo que hagamos en ventanas privadas no quedan en mi base de datos.
- [escritorio] Con el PC cargado espero a que el programa termine antes de decir que no pasó nada, y si se pierde una letra al rellenar una clave la repito más despacio.
- [aspecto] El menú enseña primero la conversación y lo que hago; los controles de sonido se pliegan en «Ajustar el micrófono».
- [instalación] `aura/install.sh` nuevo: dice qué falta, instala todo y verifica los modelos. README en español e inglés y guía de uso en `docs/USO.md`.
- [conversación] «No digas nada», «quédate callada mientras comparto pantalla»: me quedo callada de verdad, solo con texto en pantalla, hasta que me vuelvas a llamar por mi nombre. Antes decía «me callo» y seguía hablando.
- [conversación] En una llamada, mi nombre en mitad de una frase («luego, lo de la Aura») es que hablas de mí, no que me llamas: no actúo si no va conmigo.
- [conversación] Sé cuándo estás en una llamada: otra app (Meet en el navegador, Zoom, Discord…) tiene abierto el micrófono. Entonces lo que dices sin decir «Aura» suele ser para la otra persona: no lo tomo como orden, un «Ahora, …» ya no cuenta como mi nombre, y nunca escribo ni hablo por ti en la llamada sin que me lo pidas.
- [conversación] «Para» o «cancela» me detienen mientras todavía hablas: no espero a que termines la frase ni a la transcripción final. Solo cuando estoy trabajando o hablando y te estoy escuchando, y solo si estoy segura de que es una orden de parar.
- [conversación] Si me cuestionas lo que estoy haciendo sin darme una orden nueva («¿por qué te metes en otro chat?»), primero me detengo y después te contesto qué pasó; ya no sigo arreglándolo a mi manera.
- [navegador] Cuando el navegador está delante, pulso con el ratón de verdad: llevo el puntero al elemento, compruebo que está encima del correcto y solo entonces hago clic; luego el puntero vuelve donde estaba. Si el navegador está detrás o el puntero no cae encima, pulso como antes, sin quitarte la ventana (extensión 1.2.13).
- [navegador] En páginas largas (un chat con muchos mensajes) la caja de escribir siempre aparece al leer la página: ya no pulso mensajes ni otros chats buscándola (extensión 1.2.12).
- [oído] Si la transcripción de la nube se come tu frase (devuelve «Aura» o un nombre para una frase larga que mi modelo local oyó entera), uso la del modelo local: ya no te contesto «¿Sí?» a una orden completa.
- [navegador] Si me equivoco de número al escribir (un mensaje o un botón en vez de la caja de texto), escribo en el campo que hay dentro o alrededor, o te digo claramente qué señalé; ya no fallo con «Illegal invocation» (extensión 1.2.11).
- [conversación] «¿Cómo estás?» o «estás lenta» sin nada en marcha ya no me hace contestar «no estoy haciendo nada»: te respondo a lo que dijiste.
- [oído] Si mi modelo local no saca palabras de lo que dijiste, espero a la transcripción de la nube hasta 8 s en lugar de 1,8 s: con el equipo cargado tus frases ya no se pierden.

## 2.0.0 · 2026-12-21
- [aura] Aura v2: soy solo Aura, en mi propio repositorio (Aura-v2). Salió el motor antiguo que ya no usaba; soy más ligera y hago lo mismo.
- [instalación] Me instalo desde cero con un solo comando (aura/install.sh): entorno, modelos, filtros del micrófono y puente del navegador. Dice qué falta si falta algo.
- [documentación] Guía completa en docs/: instalar, qué pedirme, ajustes, navegador, conectores, bóveda, privacidad y problemas.
- [conversación] «¿Cómo estás?» o «estás lenta» sin nada en marcha ya no me hace contestar «no estoy haciendo nada»: te respondo a lo que dijiste.
- [oído] Si mi modelo local no saca palabras de lo que dijiste, espero a la transcripción de la nube hasta 8 s en lugar de 1,8 s: con el equipo cargado tus frases ya no se pierden.
- [dibujo] Mis dibujos en pantalla tienen código nuevo y propio; se ven igual. Varios pasos sin número en una sola orden ya se numeran 1, 2, 3, y un paso pegado al borde izquierdo ya no tapa su número con la etiqueta.
- [ajustes] «Esc dos veces» ya no aparece: no hacía nada. Para detenerme: «Aura, para» o el botón de mi menú. El menú dice con exactitud qué sale de este equipo.

## 1.5.2 · 2026-12-21
- [ventanas] Si al cerrar algo pregunta («¿cerrar todas las pestañas?», «¿abandonar el sitio?», «¿guardar los cambios?»), leo la pregunta y la contesto; con algo sin guardar en una app, te pregunto. Ya no fuerzo el cierre del navegador.
- [navegador] Qué páginas legales ver lo decides tú, también las de adultos: las abro y las manejo sin opinar.

## 1.5.1 · 2026-12-21
- [correo] Antes de escribir a una dirección nueva miro si suena igual que una a la que ya escribiste («martarrei» → «martarey»): no la mando a un desconocido, uso la tuya y te lo digo.
- [correo] Enviado no es recibido: digo que salió; si llegó a la otra bandeja no puedo verlo.
- [vídeo] «Ponlo en pantalla grande» agranda el vídeo, no solo la ventana, también en páginas que no hacen caso a la tecla F. Compruebo que quedó antes de decirlo.
- [oído] Si mis dos transcriptores oyeron distinto un nombre, un correo o un deletreo, leo las dos versiones.
- [conversación] Los segundos extra sin decir «Aura» (Ajustes, 30 s) funcionan de verdad: antes se apagaban a los 2 s. También vale cambiar de tema si está claro que me hablas a mí.
- [conversación] Si no entiendo algo a mitad de una conversación, lo miro con lo que veníamos hablando en vez de contestar «¿A qué te refieres?».

## 1.5.0 · 2026-12-21
- [navegador] Distingo qué navegadores hay abiertos y cerrados, sus ventanas normales y privadas (incógnito) y sus pestañas, y digo en cuál actúo.
- [navegador] Pestaña nueva, ventana nueva e incógnito son cosas distintas: «abre una pestaña nueva aquí», «otra ventana», «una de incógnito», «ábrelo en Firefox».
- [navegador] Leo, escribo y pulso también en ventanas privadas y en navegadores sin mi extensión. De lo privado no guardo ni página ni texto.
- [navegador] «Ve a la de YouTube» y «cierra esta pestaña» funcionan a la primera, sin pedir el número de la pestaña.
- [reabrir] «Vuelve a abrir lo que cerraste»: recupero la última pestaña, ventana, app o documento, lo cerrara yo o tú, o lo que nombres. Sigue ahí aunque me reinicie; lo privado lo olvido a los 15 minutos.

## 1.4.1 · 2026-12-21
- [mejoras] Cuento bien tus correcciones: solo las que dicen que algo está mal, una vez cada una y desde que corre mi código actual. Ni el paso siguiente («dale en vamos»), ni «no, ya está bien», ni lo que ya se arregló en otra versión gastan una mejora.

## 1.4.0 · 2026-12-21
- [manos] pulsar y clic dicen qué cambió (un diálogo, un menú, una casilla) o que no cambió nada; tras dos veces sin efecto no lo repiten y proponen otra vía.
- [manos] Los diálogos y menús abiertos van primero; cuento las listas y llego a las filas que no se ven (filtro).
- [manos] pulsar con como=doble|derecho|encima|arrastrar|marcar|desmarcar y a=opción de un desplegable, valor o % de un deslizador, o destino al arrastrar.
- [conectores] Miro en cada turno qué cuentas están enlazadas: ya no repito que puedo leer tu Gmail porque lo dije antes.
- [apps] Abro AppImage y apps lentas, y digo la verdad si su ventana no aparece o si ya estaba en la bandeja.

## 1.3.0 · 2026-12-21
- [pantalla] Cuando no tengo voz, mis respuestas pasan de derecha a izquierda bajo la onda, en vez del cuadro junto al puntero. Tu tiempo para contestar sin decir «Aura» cuenta desde que aparece la última palabra. En Ajustes → «Texto que pasa»: cuándo (sin voz, siempre, nunca), velocidad y tamaño.

## 1.2.1 · 2026-12-21
- [conectores] Ya no digo que puedo leer tu Gmail si la cuenta aún no está conectada: lo aclaro y te ofrezco conectarla.

## 1.2.0 · 2026-12-21
- [conversación] Si me corriges, suelto el plan al momento y cambio de vía; no repito lo que corregiste.
- [conversación] Paro por falta de avance, no porque la tarea sea larga, y digo qué falló de verdad. Si dices que algo está mal, lo miro antes de contestar.
- [escucha] Hasta 30 s después de hablar entiendo sin «Aura» si sigues con lo mismo; la charla y la tele no cuentan (Ajustes: «entender si sigues hablando con ella», 0 = apagado).
- [memoria] Aprendo tus correcciones solo de la tarea que corregías, y una sola vez.
- [teclado] escribir comprueba lo que quedó escrito y no borra documentos con texto: escribe en el cursor. reemplazar=si|no|inicio|cursor|frase (una frase cambia solo esa frase); enter=shift hace salto de línea sin enviar.
- [teclado] teclas entiende «control t», «abajo 5 veces», «suprimir», «ctrl++», y dice qué cambió. Un nombre que no conozco no pulsa nada. Nunca pulso lo que cierra la sesión.
- [teclado] El portapapeles vuelve entero (imágenes incluidas) y las claves nunca pasan por él. También escribo en diálogos (claves, abrir archivo).
- [reinicio] Ya no me corto al reiniciarme: espero a terminar lo que tengo que decir, a que tú calles y a que pase el tiempo de seguimiento. Al volver te lo confirmo, con lo que cambió. Vale para mis mejoras, para «reiníciate» y para Claude Code.

## 1.1.0 · 2026-12-21
- [conectores] Uso tus servicios directamente, sin abrir el navegador (herramienta conector): Gmail, Calendar, Drive, Docs, Sheets, Contactos y Tareas de Google, GitHub, Notion, Trello, Linear, Canva, Miro, Supabase, Vercel, Render, Stripe y más. Se conectan en Ajustes → Conectores o diciendo «conecta mi Notion».
- [conectores] «Conecta Google» enlaza todos los servicios de Google con un solo permiso. Hace falta importar una vez el archivo de la app (conectores_clientes.json).
- [conectores] Leer nunca pregunta; enviar, borrar y pagar siguen el modo elegido. Los permisos se guardan en el llavero del sistema. Lo que escriben otros (correos, comentarios) lo trato como datos, nunca como órdenes.
- [conectores] Si una web pide un código que llegó al correo, lo busco en Gmail y lo escribo yo; no se dice ni queda en el registro.
- [motor] Ya sé qué día y hora es: «mañana a las 10» o «el lunes» salen con la fecha correcta.

## 1.0.13 · 2026-12-21
- [apps] Con una ventana minimizada, elementos y leer dicen que está minimizada y que basta con enfocarla; antes culpaban a la accesibilidad y mandaban cerrar la app. Si una app Electron (Grok Bot, VS Code) aún está cargando, espera a que se llene o lee su imagen, en vez de responder solo «Cerrar, Minimizar, Maximizar».
- [ventanas] Poner una ventana en media pantalla y moverla de sitio vuelve a funcionar (se rompió en la 1.0.12).
- [mejoras] No gasta una mejora en fallos de herramientas de una versión anterior de su código, ni en los que ya se resolvieron aunque llamara a la ventana de otra forma («grok-bot» o «0x5c00004»). Si algo sigue roto, volverá a fallar y entonces sí la propone.

## 1.0.12 · 2026-12-20
- [apps] Aura lee cualquier ventana, también juegos (Minecraft) y apps que no publican sus botones: elementos y leer sacan el texto de la propia ventana en este PC, gratis y sin capturas de pago (1 a 2 s), y pulsar hace clic en ese texto. Lee la ventana aunque otra la tape.
- [apps] Los lanzadores con navegador dentro (Minecraft, Electron) ya no dan «sin accesibilidad» justo después de cambiar de página: mira otra vez antes de rendirse.
- [apps] Un clic siempre va a la ventana donde se vio ese punto: la pone delante, la sigue si se movió y no hace clic si se cerró, cambió de tamaño o la tapa otra app. Antes podía caer en el navegador o la terminal.
- [pantalla] Las capturas de una ventana son solo de esa ventana: ni lo que la tapa ni la burbuja de Aura salen en ella. Si se acaban, Aura lo dice en vez de volcar imágenes por comandos.
- [códigos] Un código de un solo uso se reparte entre sus casillas, una cifra en cada una y desde la primera, en webs y en apps.
- [contraseñas] Una contraseña que dictes no se repite al pedir permiso ni al confirmar, y se borra del registro (lo anterior y lo posterior).
- [bóveda] Funciona también en ventanas de incógnito y en apps de escritorio. Si pides una cuenta en un sitio que no está en su ficha, pregunta siempre diciendo la dirección real.
- [navegador] Abre ventanas de incógnito (abrir con privada=si) y sabe cuándo la de delante es privada: ya no lee la ventana normal creyendo que es esa.
- [navegador] Extensión 1.2.7: ve los cambios que la página hace tarde («Página 3» decía «sin cambios»), los correos de una lista muestran su hora, y abrir Gmail ya no lleva a otra pestaña de Google.
- [conversación] Si Aura te pregunta algo, espera tu respuesta 15 s sin decir su nombre (Ajustes); si está sin voz, suma el tiempo de leerla.
- [conversación] Si la llamas por su nombre siempre atiende: antes una frase mal oída («Aura, ahora un momento mi Minecraft») se descartaba en silencio.
- [conversación] «Baja un poco más» se entiende por lo que estaban haciendo, no como volumen. «Olvídalo, revisa otra vez» corrige la tarea en marcha en vez de ponerla en cola.
- [interfaz] El puntero ya no se congela al guardar ajustes ni al leer el registro: el disco se toca fuera de su hilo.
- [pantalla] Más capturas para ver la pantalla: 20 por tarea (antes 5) y 200 por día (antes 40). Se cambian en Ajustes («Capturas de pantalla por tarea» y «por día»), al momento y sin reiniciar; 0 = sin límite. Cada captura es de pago.

## 1.0.11 · 2026-12-20
- [bóveda] Nueva bóveda para tus cuentas y tarjetas (Ajustes → Bóveda, o «Aura, abre la bóveda»). Se guardan cifradas en el llavero del sistema. Aura las escribe en la página sin ver los valores: ni el modelo, ni los registros, ni la voz los reciben.
- [bóveda] Una cuenta solo se escribe en sus propios sitios y con https; en modo normal y automático no pregunta, salvo que marques «Preguntarme siempre». Una tarjeta pide permiso siempre, en todos los modos, diciendo en qué sitio.
- [bóveda] Tras escribir una tarjeta no se hacen capturas de pantalla durante 15 minutos, y lo escrito sale tapado en todo lo que Aura lee.
- [navegador] Extensión 1.2.6: rellena también formularios de pago metidos en un marco de otra empresa, y nunca devuelve lo que hay en un campo de contraseña, código o tarjeta.
- [comandos] Los comandos con sudo ya funcionan: la contraseña la pide la ventana del sistema y va directo a sudo; Aura nunca la ve ni la guarda.
- [comandos] Un comando nunca se queda esperando un teclado que nadie usa (paginador, «[S/n]», git pidiendo contraseña) y nunca ve las claves de Aura (antes `env` las habría mandado al modelo).
- [archivos] Búsqueda nueva al instante: Aura tiene su propio índice de tu carpeta personal (se rehace solo cada 30 min, en segundo plano y a baja prioridad). Encuentra por palabras en cualquier orden y sin tildes («musica» → Música, «legacy v2» → la carpeta del proyecto), pone primero lo que se llama así y lo reciente, y busca texto dentro de los archivos. Antes recorría todo el disco con find (más de 1 min, cortado a 8 s).
- [interfaz] Vigilante del hilo de la interfaz: si el puntero o el panel se congelan más de 0,6 s, queda registrado qué lo bloqueó (evento gtk_bloqueado).
- [interfaz] El parecido de nombres («guasap» → WhatsApp) ya no congela la interfaz: 5 veces más rápido y fuera de su hilo (antes 0,7 s de puntero quieto en cada frase larga).
- [apps] Al mirar una ventana con captura, Aura la pone delante primero: antes leía lo que estuviera encima (tu terminal) creyendo que era la app.
- [apps] Usa las apps por su interfaz: ya no intenta desarmar el paquete de una app ni le pide por chat lo que le pediste hacer a ella.
- [permisos] Al pedir permiso para borrar dice QUÉ borra («Borrar para siempre «/tmp/gb»: ¿lo hago?»), nunca la orden de terminal en voz alta.
- [apps] Aura detecta de verdad cuándo una app Electron (Grok Bot, VS Code…) está abierta sin accesibilidad, aunque su línea de comandos venga en una sola cadena o con el interruptor después de «--». Entonces la reabre con accesibilidad en vez de copiar a ciegas con Ctrl+A/Ctrl+C o adivinar coordenadas.
- [apps] Las apps Electron cuyo lanzador lleva «--» (Grok Bot) se abren con la accesibilidad de verdad activada: Aura ve sus botones en vez de solo capturas.
- [conversación] Si repites, aclaras o preguntas por lo que está haciendo mientras lo hace, corrige esa tarea en vez de ponerla en cola («después de esto lo hago»).
- [conversación] La conversación se encadena: cada respuesta a algo que dijiste dentro de los segundos sin «Aura» vuelve a abrirlos. Antes solo aguantaba un paso y la siguiente frase se perdía.
- [conversación] Aura ve lo que dijiste en los últimos 2 minutos sin llamarla: si le dices «te lo dije sin decir Aura, léelo», lo encuentra.
- [micrófono] Puerta de ruido más alta por defecto (−24 dB): con −32 dB pasaban voces de la tele y de la casa (picos 4 veces más bajos que tu voz) y Aura les respondía.
- [oído] Ninguna frase se pierde sin dejar rastro: los tramos donde el transcriptor local no sacó palabras se guardan, salen en el registro como «Omitido · sonido sin palabras» y se confirman con la nube.
- [oído] Los 5 s para seguir hablando sin «Aura» cuentan desde que EMPIEZAS a hablar: una frase larga que acaba después ya no se pierde.
- [voz] Si Google devuelve un error en una frase (el 400 de «intentó generar texto»), se reintenta y, si sigue, pasa al siguiente modelo de voz en vez de quedarse muda.
- [oído] Sin conversación abierta, las frases cortas (hasta 4 palabras, ajustable) también se confirman con el transcriptor de la nube: el local oía «Hola, Aura» como «Hola, o» y te ignoraba.
- [puntero] El anillo y el destello ahora son verdes.
- [puntero] Destello cuando oye su nombre. Anillo alrededor del puntero mientras puedes seguir pidiéndole cosas sin decir «Aura»: lleno y latiendo mientras trabaja, habla o espera tu respuesta; se vacía en los segundos que quedan tras su voz. Sin anillo, solo despierta con su nombre.
- [micrófono] Supresor nuevo (DeepFilterNet, mejor que RNNoise) más una puerta de ruido: lo que llega más bajo que el umbral (la tele, gente lejos) se corta. Todo se ajusta en vivo en Ajustes y en el menú del micrófono: intensidad, umbral, cuánto baja lo demás, apertura, mantener y cierre.
- [voz] Cuando solo quedan las voces lentas (las que mandan el audio de golpe), la primera frase se pide sola y al instante y el resto se descarga mientras suena: empieza a hablar segundos antes.
- [voz] Una respuesta que aún se está generando ya no se pierde porque digas algo más mientras tanto; solo se corta lo que ya está sonando.
- [oído] Si solo dices «Aura» (u «Oye Aura»), contesta «¿Sí?» al momento y te escucha; antes ese «Aura» suelto se descartaba como invento del transcriptor.
- [oído] «Eh, oye, Aura, ¿conoces…?» y preguntas así cuentan como dirigidas a ella.
- [oído] Ya no convierte «Aura» en «Laura» al cruzar las dos transcripciones (te ignoraba aunque la llamaras).
- [oído] Una orden que empieza con algo que suena a «Aura» («Auda, vamos a Netflix», «Ahora vamos a Netflix») cuenta como llamada; «ahora vamos a comer» no.

## 1.0.10 · 2026-12-20
- [oído] Solo despierta con su nombre: sin «Aura» solo escucha mientras trabaja o en los segundos de seguimiento tras responder (ya no 2 minutos ni 40 s fijos). Interruptor en Ajustes.
- [oído] Si la llamas por su nombre mientras habla, se calla y te escucha (antes solo bajaba la voz).
- [router] Una queja o corrección sobre lo que hizo ya no se ignora como «no era para mí», y si insistes en lo que falta lo termina en vez de preguntar otra vez.
- [tareas] En una tarea que actúa encadena hasta 30 pasos (ajustable en Ajustes) en vez de parar a los 10 y decir «falta…».
- [tareas] Volver a leer la página después de pulsar algo ya no corta la tarea como si se repitiera.
- [navegador] Extensión 1.2.5: las casillas y botones repetidos en cada fila de una tabla llevan el texto de su fila, así elige la fila correcta y las ve todas.

## 1.0.9 · 2026-12-20
- [escritorio] Leer Visual Studio Code y cualquier app Electron ya no sale vacía: al abrirla se activa el texto de la ventana, y si ya estaba abierta leer devuelve el archivo o el proyecto que muestra.
- [mejoras] Si le preguntas si se automejora sola, contesta con lo que está pasando de verdad: si hay una mejora en marcha dice que sí, y no puede decir que no se modifica. Tampoco empieza ni anuncia una mientras le hablas.

## 1.0.8 · 2026-12-20
- [navegador] Extensión 1.2.4 lista para Chrome Web Store: nombre «Aura navegador · BizzGrowth», descripción con tildes, paquete sin «key» (dist/aura-navegador-chrome-web-store.zip) y ficha, privacidad e imágenes en browser_ext/tienda/.
- [navegador] El conector acepta también el ID de la tienda (browser_ext/ids.json); si no hay navegador conectado, te indica la página de la tienda para instalarla.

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
- [oído] Si la nube cambia una palabra que dijiste por un nombre de su lista (Dani → Danna), se queda con lo que oyó el PC.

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
