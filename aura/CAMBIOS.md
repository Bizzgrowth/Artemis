# Cambios de Artemis

Lo que cambió en Artemis (hasta la 1.11 se llamó Aura), lo más reciente arriba. Ella lo lee con su herramienta `novedades` para saber qué
puede hacer ahora y, si algo de esto falla, pedir la mejora (`mejora iniciar`). Quien cambie el código
(Claude Code, los agentes de mejora) añade aquí una línea por cambio visible: `- [área] qué cambió (cómo se usa)`.
Cada tanda nueva abre un encabezado `## X.Y.Z · AAAA-MM-DD` (sube Z por arreglos, Y por funciones nuevas).

## 2.5.7 · 2026-12-23
- [navegador] Tu Chrome con perfil («Jonathan David (linktic.com)») ya no lo tomo por una ventana de incógnito: por eso abría las páginas en otra ventana aparte en vez de en la tuya de 19 pestañas, y lo escondía todo del historial como privado.
- [dibujo] «¿Dónde está mi terminal de Medicina Laboral?» marca esa ventana; antes, con su xid, fallaba y luego marcaba el icono de Chrome en la barra.
- [terminal] Renombrar una pestaña de Windows Terminal: escribo el nombre en su caja (antes me negaba por ser una terminal y acababa deletreándolo en minúsculas). Las letras deletreadas con teclas conservan su mayúscula.
- [permisos] Ver o abrir mis Ajustes y mi menú ya no pide permiso en modo manual.

## 2.5.6 · 2026-12-23
- [voz] Ajustes → «Bajar mi voz cuando hablas» (encendido de fábrica): apagado, si hablas o suena otra voz mientras te respondo sigo a mi volumen en vez de bajarlo.

## 2.5.5 · 2026-12-23
- [voz] Si se acaba el saldo de Gemini y lo recargas, vuelvo a hablar en menos de un minuto (antes lo volvía a probar cada 10 minutos y seguía muda aunque ya hubieras pagado). Lo mismo el oído en la nube (antes 5 minutos).

## 2.5.4 · 2026-12-23
- [manos] Ahora sí uso pulsar/escribir por nombre: antes, aunque podía, seguía listando los elementos primero (un turno más en cada clic).
- [manos] «Pulsa Nuevo chat en Chrome» con tres ventanas de Chrome: lo busco en las que encajan, de delante hacia atrás, y pulso en la que lo tiene (antes te pedía cuál). Si la ventana está minimizada la traigo antes de buscar. Si el nombre no está escrito igual («el buscador» por «Buscar un chat») lo busco por el principio de las palabras; si encajan varios, no pulso y digo cuáles hay.

## 2.5.3 · 2026-12-23
- [dibujo] «Señálame el botón de enviar» sin decir la ventana: lo busco en la ventana en la que estás trabajando (antes solo buscaba ventanas, iconos de la barra y apps, y decía que no lo encontraba).
- [oído] Mi oído tiene su propia consola: un Ctrl+C o cerrar la terminal desde la que me arrancaste ya no lo tumba (pasó dos veces el 21/12 y no te oía hasta que volvía).

## 2.5.2 · 2026-12-23
- [navegador] En algunas pestañas de Chrome (tu Linky) no veía ningún botón de la página: Chrome publica además un documento vacío del mismo tamaño y yo leía ese. Ahora leo el de la pestaña.
- [navegador] Una página que es una imagen (el escritorio remoto de tu Linux, un lienzo, un juego) ya no es un hueco: leo lo que muestra en su imagen, aquí y gratis, y puedo pulsar o señalar esos textos (elementos, leer, pulsar(nombre=)).

## 2.5.1 · 2026-12-23
- [manos] Pulso, escribo o señalo algo de una ventana por su nombre en un solo paso («dale a Guardar», «escribe el asunto», «¿dónde está Exportar?»): pulsar(nombre=, ventana=), escribir(nombre=), senalar(que=, ventana=). Antes tenía que listar los elementos y luego pulsar por id (un turno más, ~1 s). Si varios encajan no pulso nada y digo cuáles hay; si uno se llama exactamente así, ese.
- [oído] La interfaz ya no se congela 0,1–0,4 s cada vez que hablas: buscaba Chrome por todo el PATH en cada frase; ahora lo recuerda un minuto.

## 2.5.0 · 2026-12-23
- [agentes] Ventana «Agentes» (menú del icono, o «enséñame tus agentes»): cada agente que mando a trabajar con el nombre que le di (m1 · Claude Code, e2 · Codex), su modelo, para qué está y cuánto lleva, y en vivo lo que piensa, qué usa, qué edita, qué me pregunta y qué le digo yo. Puedes escribirle tú al que está trabajando: le llega en la misma sesión.
- [otras IAs] Lo de Linux 2.4.0: el mensaje para la IA de una terminal va en un paso a la que tienes abierta, cuenta como «escribir» (uno en manual, ninguno en normal ni auto) y no se repite mientras piensa. Reconozco la terminal de Claude también por su sesión, aunque el título se lo pusieras tú, y el seguro contra copiar tu frase mira también lo que dijiste en los últimos minutos.
- [repo] Windows vive ahora en la rama «windows» del repositorio Artemis.

## 2.4.1 · 2026-12-23
- [pantalla] Mis burbujas ya no salen cortadas al pasar de un monitor a otro con otra escala (el portátil al 150 % y otro al 100 %): Windows me encogía la ventana a dos tercios y lo que pasaba de ahí no se veía.

## 2.4.0 · 2026-12-23
- [dibujo] Señalar una terminal o una ventana (por su título, su xid o su nombre) la marca a ella en el monitor donde esté, no su icono de la barra (el icono solo si lo pides: «el icono de…», «en la barra»). dibujar acepta el xid de una ventana como elemento (elemento=0xa70864) y caja=x,y,w,h. Con un portátil al 150 % y otra pantalla al 100 % las marcas caen en su sitio en las dos y se borran solas. Un id o xid que no existe dice cuáles valen.
- [nombre] Me llamo Artemis también en Windows: en pantalla, al hablar y en lo que escribo. Si me dices «Aura» también contesto. Tus datos, claves y accesos siguen donde estaban.
- [aura] Lo de Linux 2.2.0–2.3.1 (las secciones «Linux» de abajo) está ya en el mismo código para Linux y Windows: mi nombre por cómo suena, dictado en vivo, guías por app, consolas web que contestan, papelera de Gmail por lotes, respuestas que no se mezclan y la voz que se calla de verdad.
- [terminal] «Escríbele a Claude que mueva las tareas a en curso» le llega como un mensaje para él («mueve las tareas a en curso»), nunca tu frase entera con la orden que era para mí: si me sale tu frase tal cual, no la escribo y la redacto. Si quieres tus palabras exactas, dímelo.
- [permisos] Una petición, una pregunta: si ya me dijiste que sí a algo de la misma clase en esa petición, no te lo vuelvo a preguntar en cada intento. Mirar una terminal no pide permiso, y escribirle a la IA de una terminal cuenta igual que escribirle a un agente. Pagos, claves y borrar para siempre se preguntan siempre.
- [terminal] Reconozco las terminales donde corre Claude Code aunque use otra cuenta (otra carpeta de configuración) y con el título que tú le pusiste.
- [navegador] Mi extensión 1.5.3 junta la 1.5.2 de Linux (espera la respuesta de una consola web ocupada, escribe las frases de una vez) con la de Windows (dice qué apareció tras la acción).
- [oído] En Windows el dictado en vivo usa Chrome o Edge en segundo plano, sin ventana, y se cierra conmigo.
- [navegador] Al escribir un archivo en una página nunca tomo claves ni perfiles (.ssh, .config, .claude…), también con rutas de Windows.

## 2.4.0 · 2026-12-23 · Linux
- [otras IAs] «Escríbele a Claude que haga X» va en un solo paso a la terminal que ya tienes abierta, dicho con mis palabras y para quien lo lee. Si fuera a copiar tu frase tal cual, me paro y la redacto; lo que me dictas exacto sí va igual.
- [permisos] Un mensaje para otra IA ya no cuenta como un comando de consola: antes pedía entre 2 y 4 permisos, ahora uno en manual y ninguno en normal ni auto. Mirar una terminal no pide nada. «!orden» y lo que lleve algo peligroso siguen preguntando.
- [otras IAs] Un mensaje ya entregado no se repite mientras la otra IA piensa.

## 2.3.1 · 2026-12-23 · Linux
- [idioma] Contesto en el idioma en que me hablan aunque la frase lleve el nombre de un programa: «draw a circle in Blender» me sonaba a inglés solo a medias y contestaba en español.

## 2.3.0 · 2026-12-23 · Linux
- [apps] Una guía puede preguntarle al propio programa qué cambió desde que se escribió («al dia: orden» en su segunda línea): así sigo a un programa que crece cada día sin que nadie reescriba la guía.
- [navegador] En una página con línea de comandos espero su respuesta aunque esté ocupada (hasta 6 s) y, si no llega, no repito la orden: antes podía hacerla dos veces (extensión 1.5.2).

## 2.2.3 · 2026-12-23 · Linux
- [ventanas] Cuando me reinicio sola ya no abro mi menú encima de lo que estés haciendo.
- [navegador] Si me pides algo en una página que se está abriendo, espero a que me pueda contestar en vez de fallar (extensión 1.5.1).

## 2.2.2 · 2026-12-23 · Linux
- [cerebro] Sé siempre qué versión soy y, si no se me oye, por qué (sin saldo, voz apagada), sin tener que mirarlo.

## 2.2.1 · 2026-12-23 · Linux
- [voz] «Leer las respuestas en voz alta» en Ajustes ya me calla de verdad, también a media frase; antes no hacía nada.

## 2.2.0 · 2026-12-23 · Linux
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

## 2.2.0 · 2026-12-23
- [aura] Todo lo que aprendí en Linux de la 1.0.13 a la 2.1.0 (las secciones «Linux» de abajo) está ya en el mismo código para Linux y Windows. Lo que en Windows funciona distinto va en estas líneas.
- [navegador] Mi extensión 1.5.1 junta las dos: la de Linux (botones iguales por tarjeta, opciones de listas, pestañas en segundo plano rápidas, descargas, galerías) y la de Windows (escribir por etiqueta, avisos de la página, subir archivos, tablas al leer, tu idioma).
- [navegador] En Windows también distingo qué navegadores tienes abiertos y cerrados, sus ventanas normales y privadas (InPrivate, incógnito) y sus pestañas, y digo en cuál actúo; si el que nombras está cerrado, lo abro.
- [navegador] En Windows leo, escribo y pulso en ventanas privadas y en navegadores sin mi extensión sin mover tu ratón; abro pestañas nuevas sin quitarte el teclado, voy a «la de YouTube» y cierro «esta pestaña» a la primera. De lo privado no guardo ni página ni texto.
- [reabrir] En Windows, «vuelve a abrir lo que cerraste»: la última pestaña, ventana, app o documento, lo cerrara yo o tú, o lo que nombres. Sigue ahí aunque me reinicie; lo privado lo olvido a los 15 minutos.
- [ventanas] En Windows, si al cerrar algo pregunta («¿abandonar el sitio?», «¿guardar los cambios?»), leo la pregunta y la contesto; con algo sin guardar en una app, te pregunto. Nunca fuerzo el cierre.
- [sonido] En Windows sé qué suena, todo a la vez: apps y pestañas, cuáles están silenciadas o en pausa y en cuál estás tú (`media estado`).
- [sonido] En Windows pauso, silencio o cambio el volumen de una sola app o pestaña sin moverte el foco ni tocar el volumen general: «silencia Spotify», «todo menos YouTube» (con varias excepciones), «las otras», «pausa la que tengo delante». A una app sin botón de pausa la silencio, y al pedirme play le devuelvo el sonido.
- [conversación] En Windows también sé cuándo estás en una llamada (otra app usa el micrófono): lo que dices sin nombrarme suele ser para la gente de la llamada.
- [manos] En Windows, pulsar y clic dicen qué cambió (un diálogo, un menú, una casilla) o que no cambió nada; tras dos veces sin efecto no lo repito y propongo otra vía. como=doble|derecho|encima|arrastrar|marcar|desmarcar y a=opción, valor o % de un deslizador, o destino al arrastrar.
- [manos] En Windows, los diálogos y menús abiertos van primero; cuento las filas de las listas y llego a las que no se ven (filtro).
- [teclado] En Windows, escribir comprueba lo que quedó escrito y no borra documentos con texto (reemplazar=si|no|inicio|cursor|frase; enter=shift); teclas entiende «control t», «abajo 5 veces», «suprimir», «ctrl++». Nunca pulso lo que cierra o bloquea la sesión.
- [control] En Windows también: Escape dos veces seguidas me para del todo (tres en una terminal); se apaga en Ajustes → «Pararla con la tecla Escape». Si estás moviendo el ratón o escribiendo, espero a que hagas una pausa (4 s como mucho).
- [teclado] En Windows, si una tecla (Ctrl, Mayús, Alt, Windows) se queda pulsada o un menú se queda con las teclas, lo detecto y lo suelto.
- [terminal] En Windows también abro Claude, Grok u otra IA en una terminal y compruebo que empezó: contesto yo su «¿confías en esta carpeta?», le sigo hablando sin tocar tu teclado y leo lo que muestra; leo también tus propias sesiones de Claude Code sin escribir en ellas, y ya no le mando nada a su proceso al mirar si sigue abierta (antes podía mandarle un Ctrl+C).
- [pantalla] En Windows, cuando no tengo voz, mis respuestas pasan de derecha a izquierda bajo la onda; tu tiempo para contestar sin decir «Aura» cuenta desde la última palabra. Ajustes → «Texto que pasa»: cuándo, velocidad y tamaño.
- [aspecto] En Windows mi menú enseña primero la conversación; los controles de sonido se pliegan en «Ajustar el micrófono», y dice qué sale de este equipo.
- [ajustes] En Windows: «Idiomas que hablas», «Pararla con la tecla Escape», «entender si sigues hablando con ella» y la sección MODELO. Ajustes y el menú salen en tu idioma.
- [oído] Escucharme y hablarme a distancia por Chrome Remote Desktop sigue siendo solo de Linux.

## 2.1.0 · 2026-12-22 · Linux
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

## 2.0.0 · 2026-12-21 · Linux
- [aura] Salió el motor antiguo que ya no usaba; soy más ligera y hago lo mismo.
- [instalación] Me instalo desde cero con un solo comando (aura/install.sh): entorno, modelos, filtros del micrófono y puente del navegador. Dice qué falta si falta algo.
- [documentación] Guía completa en docs/: instalar, qué pedirme, ajustes, navegador, conectores, bóveda, privacidad y problemas.
- [conversación] «¿Cómo estás?» o «estás lenta» sin nada en marcha ya no me hace contestar «no estoy haciendo nada»: te respondo a lo que dijiste.
- [oído] Si mi modelo local no saca palabras de lo que dijiste, espero a la transcripción de la nube hasta 8 s en lugar de 1,8 s: con el equipo cargado tus frases ya no se pierden.
- [dibujo] Mis dibujos en pantalla tienen código nuevo y propio; se ven igual. Varios pasos sin número en una sola orden ya se numeran 1, 2, 3, y un paso pegado al borde izquierdo ya no tapa su número con la etiqueta.
- [ajustes] «Esc dos veces» ya no aparece: no hacía nada. Para detenerme: «Aura, para» o el botón de mi menú. El menú dice con exactitud qué sale de este equipo.

## 1.5.2 · 2026-12-21 · Linux
- [ventanas] Si al cerrar algo pregunta («¿cerrar todas las pestañas?», «¿abandonar el sitio?», «¿guardar los cambios?»), leo la pregunta y la contesto; con algo sin guardar en una app, te pregunto. Ya no fuerzo el cierre del navegador.
- [navegador] Qué páginas legales ver lo decides tú, también las de adultos: las abro y las manejo sin opinar.

## 1.5.1 · 2026-12-21 · Linux
- [correo] Antes de escribir a una dirección nueva miro si suena igual que una a la que ya escribiste («martarrei» → «martarey»): no la mando a un desconocido, uso la tuya y te lo digo.
- [correo] Enviado no es recibido: digo que salió; si llegó a la otra bandeja no puedo verlo.
- [vídeo] «Ponlo en pantalla grande» agranda el vídeo, no solo la ventana, también en páginas que no hacen caso a la tecla F. Compruebo que quedó antes de decirlo.
- [oído] Si mis dos transcriptores oyeron distinto un nombre, un correo o un deletreo, leo las dos versiones.
- [conversación] Los segundos extra sin decir «Aura» (Ajustes, 30 s) funcionan de verdad: antes se apagaban a los 2 s. También vale cambiar de tema si está claro que me hablas a mí.
- [conversación] Si no entiendo algo a mitad de una conversación, lo miro con lo que veníamos hablando en vez de contestar «¿A qué te refieres?».

## 1.5.0 · 2026-12-21 · Linux
- [navegador] Distingo qué navegadores hay abiertos y cerrados, sus ventanas normales y privadas (incógnito) y sus pestañas, y digo en cuál actúo.
- [navegador] Pestaña nueva, ventana nueva e incógnito son cosas distintas: «abre una pestaña nueva aquí», «otra ventana», «una de incógnito», «ábrelo en Firefox».
- [navegador] Leo, escribo y pulso también en ventanas privadas y en navegadores sin mi extensión. De lo privado no guardo ni página ni texto.
- [navegador] «Ve a la de YouTube» y «cierra esta pestaña» funcionan a la primera, sin pedir el número de la pestaña.
- [reabrir] «Vuelve a abrir lo que cerraste»: recupero la última pestaña, ventana, app o documento, lo cerrara yo o tú, o lo que nombres. Sigue ahí aunque me reinicie; lo privado lo olvido a los 15 minutos.

## 1.4.1 · 2026-12-21 · Linux
- [mejoras] Cuento bien tus correcciones: solo las que dicen que algo está mal, una vez cada una y desde que corre mi código actual. Ni el paso siguiente («dale en vamos»), ni «no, ya está bien», ni lo que ya se arregló en otra versión gastan una mejora.

## 1.4.0 · 2026-12-21 · Linux
- [manos] pulsar y clic dicen qué cambió (un diálogo, un menú, una casilla) o que no cambió nada; tras dos veces sin efecto no lo repiten y proponen otra vía.
- [manos] Los diálogos y menús abiertos van primero; cuento las listas y llego a las filas que no se ven (filtro).
- [manos] pulsar con como=doble|derecho|encima|arrastrar|marcar|desmarcar y a=opción de un desplegable, valor o % de un deslizador, o destino al arrastrar.
- [conectores] Miro en cada turno qué cuentas están enlazadas: ya no repito que puedo leer tu Gmail porque lo dije antes.
- [apps] Abro AppImage y apps lentas, y digo la verdad si su ventana no aparece o si ya estaba en la bandeja.

## 1.3.0 · 2026-12-21 · Linux
- [pantalla] Cuando no tengo voz, mis respuestas pasan de derecha a izquierda bajo la onda, en vez del cuadro junto al puntero. Tu tiempo para contestar sin decir «Aura» cuenta desde que aparece la última palabra. En Ajustes → «Texto que pasa»: cuándo (sin voz, siempre, nunca), velocidad y tamaño.

## 1.2.1 · 2026-12-21 · Linux
- [conectores] Ya no digo que puedo leer tu Gmail si la cuenta aún no está conectada: lo aclaro y te ofrezco conectarla.

## 1.2.0 · 2026-12-21 · Linux
- [conversación] Si me corriges, suelto el plan al momento y cambio de vía; no repito lo que corregiste.
- [conversación] Paro por falta de avance, no porque la tarea sea larga, y digo qué falló de verdad. Si dices que algo está mal, lo miro antes de contestar.
- [escucha] Hasta 30 s después de hablar entiendo sin «Aura» si sigues con lo mismo; la charla y la tele no cuentan (Ajustes: «entender si sigues hablando con ella», 0 = apagado).
- [memoria] Aprendo tus correcciones solo de la tarea que corregías, y una sola vez.
- [teclado] escribir comprueba lo que quedó escrito y no borra documentos con texto: escribe en el cursor. reemplazar=si|no|inicio|cursor|frase (una frase cambia solo esa frase); enter=shift hace salto de línea sin enviar.
- [teclado] teclas entiende «control t», «abajo 5 veces», «suprimir», «ctrl++», y dice qué cambió. Un nombre que no conozco no pulsa nada. Nunca pulso lo que cierra la sesión.
- [teclado] El portapapeles vuelve entero (imágenes incluidas) y las claves nunca pasan por él. También escribo en diálogos (claves, abrir archivo).
- [reinicio] Ya no me corto al reiniciarme: espero a terminar lo que tengo que decir, a que tú calles y a que pase el tiempo de seguimiento. Al volver te lo confirmo, con lo que cambió. Vale para mis mejoras, para «reiníciate» y para Claude Code.

## 1.1.0 · 2026-12-21 · Linux
- [conectores] Uso tus servicios directamente, sin abrir el navegador (herramienta conector): Gmail, Calendar, Drive, Docs, Sheets, Contactos y Tareas de Google, GitHub, Notion, Trello, Linear, Canva, Miro, Supabase, Vercel, Render, Stripe y más. Se conectan en Ajustes → Conectores o diciendo «conecta mi Notion».
- [conectores] «Conecta Google» enlaza todos los servicios de Google con un solo permiso. Hace falta importar una vez el archivo de la app (conectores_clientes.json).
- [conectores] Leer nunca pregunta; enviar, borrar y pagar siguen el modo elegido. Los permisos se guardan en el llavero del sistema. Lo que escriben otros (correos, comentarios) lo trato como datos, nunca como órdenes.
- [conectores] Si una web pide un código que llegó al correo, lo busco en Gmail y lo escribo yo; no se dice ni queda en el registro.
- [motor] Ya sé qué día y hora es: «mañana a las 10» o «el lunes» salen con la fecha correcta.

## 1.0.13 · 2026-12-21 · Linux
- [apps] Con una ventana minimizada, elementos y leer dicen que está minimizada y que basta con enfocarla; antes culpaban a la accesibilidad y mandaban cerrar la app. Si una app Electron (Grok Bot, VS Code) aún está cargando, espera a que se llene o lee su imagen, en vez de responder solo «Cerrar, Minimizar, Maximizar».
- [ventanas] Poner una ventana en media pantalla y moverla de sitio vuelve a funcionar (se rompió en la 1.0.12).
- [mejoras] No gasta una mejora en fallos de herramientas de una versión anterior de su código, ni en los que ya se resolvieron aunque llamara a la ventana de otra forma («grok-bot» o «0x5c00004»). Si algo sigue roto, volverá a fallar y entonces sí la propone.

## 1.6.1 · 2026-12-21
- [micrófono] Windows oye como Linux: cancelación de eco, supresor, corte de graves y ganancia de WebRTC (el mismo motor que en Linux), con solo mi propia voz como referencia, y después DeepFilterNet y la puerta de ruido, encendidos de serie como allí. En tu cuarto mi eco por los altavoces baja otros 16 dB y ya no se entiende. Ajustes → Micrófono: «Procesado como en Linux (WebRTC)» (apagado vuelve al procesador de Windows) y «Quitar también la música y los vídeos del PC» ya funciona en Windows.
- [micrófono] Windows: «Volumen del micrófono» funciona (el de Windows hasta 100 %, más arriba lo subo yo) y la puerta parte de -45 dB: a -24, el valor de tu micrófono USB de casa, cortaba tu voz con el micrófono del portátil y te oías entrecortado.
- [pantalla] Mi globo y mi píldora quedan enteros en el monitor donde estoy, en cualquier esquina y con varios monitores de distinto tamaño y escala; antes se salían por arriba o por la izquierda y se cortaban. Las respuestas largas ya no se cortan a 4 líneas: muestro hasta 7 y pasan a las últimas palabras.
- [oído] Si me contestas con una frase larga mientras hablo y no son mis propias palabras, te oigo; antes la tiraba como si fuera mi eco.
- [oído] En plena conversación, lo que solo entendió la nube ya no lo tiro como invento si suena a tu volumen y no es mi eco: con el micrófono del portátil en una oficina con gente, el transcriptor del PC no saca nada en ~6 de cada 10 frases tuyas («Hola, hola, ¿qué tal?» se perdía).
- [conversación] Si me dices mi nombre, sé que es para mí y te contesto: «Aura, ¿sí me estás escuchando bien?» acababa en silencio porque el modelo no veía el nombre.
- [bóveda] Si nombras una cuenta guardada que no está anotada para ese sitio, la uso; ya no digo que no la tengo.
- [oído] Si el PC se suspende o el micrófono se cae, vuelvo a escuchar sola en unos segundos; antes quedaba sorda hasta reiniciarme («el oído no está listo»).
## 1.6.0 · 2026-12-21
- [apps] Leo cualquier ventana, también juegos y apps que no publican sus botones (un lanzador de juegos, una app hecha con su propio dibujo): elementos y leer sacan el texto de la propia ventana en este PC, gratis y sin capturas de pago, y pulsar hace clic en ese texto (escribir también: clic en él y escribo). Lo leo aunque otra ventana la tape. En Windows con el lector de texto de Windows (primera vez ~5 s, luego ~0,1 s por lectura); en Linux con RapidOCR (1–2 s).
- [apps] esperar que=texto también ve aparecer un texto en esas apps («Mundo creado»), y un texto que ya no está no se pulsa.
- [apps] Un clic en x,y siempre va a la ventana donde se vio ese punto: la pongo delante, la sigo si se movió y no hago clic si se cerró, cambió de tamaño o la tapa otra app. Antes podía caer en el navegador o la terminal que se había puesto delante.
- [pantalla] Las capturas de una ventana son solo de esa ventana: ni lo que la tapa ni mi gota o mis burbujas salen en ella, y no hace falta traerla delante. Si su imagen no se puede sacar (minimizada, o no se deja), la pongo delante antes de capturar.
- [archivos] Búsqueda al instante con mi propio índice de tu carpeta personal (en Windows, tu perfil sin AppData), en Linux y en Windows: se rehace solo cada 30 min, en segundo plano y a baja prioridad de CPU y disco. Encuentro por palabras en cualquier orden y sin tildes («musica» → Música, «legacy v2» → la carpeta del proyecto), pongo primero lo que se llama así y lo reciente, y busco texto dentro de los archivos (`archivos contiene=…`, opcional `en=carpeta`). Antes recorría el disco cada vez (hasta 8 s y cortado). En este PC con Windows: 276 000 entradas indexadas en ~30 s, cada búsqueda 10–150 ms. Los archivos de OneDrive que solo están en la nube salen por su nombre pero nunca los abro (no se descargan), y no entro en carpetas enlazadas. La primera búsqueda, mientras se crea el índice, usa la búsqueda de antes.
- [pantalla] Más capturas para ver la pantalla: 20 por tarea (antes 5) y 200 por día (antes 40). Se cambian en Ajustes («Capturas de pantalla por tarea» y «por día»), al momento y sin reiniciar; 0 = sin límite. Cada captura es de pago. Si se acaban lo digo, sin capturar la pantalla por otra vía.
- [tareas] En una tarea que actúa encadeno hasta 30 pasos mientras sigo avanzando (Ajustes «Pasos seguidos en una tarea que actúa», 5–80) en vez de parar a los 10 y decir «falta…»; una que solo mira sigue con su tope de antes.
- [conversación] Si repites, aclaras, corriges o preguntas por lo que estoy haciendo mientras lo hago («olvídalo, revisa otra vez el correo»), corrijo esa tarea en vez de empezar otra igual. Una queja o corrección sobre lo que hice («no lo aceptaste», «te salió otro aviso») es para mí, nunca «no era para mí»; si insistes en lo que faltaba, lo termino en vez de preguntar otra vez.
- [conversación] La conversación se encadena: cada respuesta mía a algo que dijiste dentro de los segundos sin «Aura» los vuelve a abrir, y esos segundos cuentan desde que EMPIEZAS a hablar (una frase larga que acaba después ya no se pierde). «Baja un poco más» se entiende por lo que estábamos haciendo (una página, un vídeo), no como «no puedo cambiar mi volumen».
- [permisos] Al pedir permiso para borrar digo QUÉ borro («Borrar para siempre «/tmp/gb»: ¿lo hago?», también con Remove-Item o del en Windows); nunca leo en voz alta la orden de terminal (la tarjeta la muestra entera).
- [mejoras] Si me preguntas si me mejoro sola, contesto con lo que pasa de verdad: si hay una mejora en marcha digo que sí y cuál; si no, según el modo (auto: sí, cuando llevas un rato sin hablarme; normal: te la propongo; manual: solo si me la pides). Nunca empiezo ni propongo una mientras me hablas (Ajustes, 15 min sin hablarme; ya era así).
- [apps] Uso las apps por su interfaz: no desarmo su paquete ni leo sus archivos, y no le pido por su chat lo que me pediste hacer a mí.
- [voz] Entender un nombre mal transcrito («guasap» → WhatsApp) cuesta mucho menos: cada parte de la frase se compara una vez y la comparación se corta en cuanto no puede parecerse (ya iba fuera del hilo de la interfaz; el vigía de la interfaz sigue anotando cualquier bloqueo de más de 100 ms).
- [apps] Linux: las apps Electron (VS Code, Grok Bot…) se abren con la accesibilidad de verdad activada, también si su lanzador lleva «--» (antes la opción quedaba detrás y no servía): veo sus botones y su texto en vez de solo capturas. Si una ya estaba abierta sin accesibilidad lo detecto (también cuando su línea de comandos viene en una sola cadena) y la reabro con ella, en vez de copiar a ciegas con Ctrl+A/Ctrl+C o adivinar coordenadas. Justo después de abrirla o de cambiar de página miro otra vez antes de decir que no publica nada.
- [apps] Windows: las apps Electron publican sus botones y su texto sin reabrirlas (comprobado con VS Code: lo mismo con y sin la opción de accesibilidad); leer ya no devuelve la dirección interna de la página («vscode-file://…») sino el texto de la ventana, y si recién se abrió y aún está vacía lo miro otra vez.
- [escritorio] Leer Visual Studio Code (y editores parecidos) da el archivo que muestra, sacado de su proyecto abierto, o la lista del proyecto si no hay archivo: el editor nunca enseña su texto a la accesibilidad. Nunca leo claves ni secretos (.env, credentials.json, llaves): digo que están abiertos pero no los leo. En Windows no descargo un archivo de OneDrive que solo está en la nube para leerlo.
- [bóveda] Nueva bóveda para tus cuentas y tarjetas: Ajustes → Bóveda, o «Aura, abre la bóveda». Se guardan cifradas en el sistema (Administrador de credenciales de Windows, llavero de Linux), en el mismo almacén que los conectores. Las escribo en la página sin ver los valores: ni el modelo, ni los registros, ni mi voz los reciben. Lo guardado no se vuelve a mostrar; un campo vacío al cambiar deja lo que había.
- [bóveda] Una cuenta solo se escribe en sus propios sitios y con https; en modo normal y automático no pregunta, salvo que marques «Preguntarme siempre». Si la pides en otro sitio, pregunta siempre diciendo la dirección real. Una tarjeta pide permiso siempre, en todos los modos, diciendo en qué sitio (también si el formulario de pago está en un marco de otra empresa).
- [bóveda] Tras escribir una tarjeta no hago capturas de pantalla durante 15 minutos, y lo escrito sale tapado en todo lo que leo. Una página para crear o cambiar contraseña no es un inicio de sesión: ahí no escribo nada.
- [bóveda] Funciona también en ventanas de incógnito/InPrivate y en apps de escritorio, por la accesibilidad de la ventana. En Windows escribo los valores directamente en el campo (sin teclado ni portapapeles, sin quitarte el foco).
- [navegador] Abro ventanas de incógnito/InPrivate (navegador abrir privada=si) en tu mismo perfil; si ya hay una, la página va como pestaña ahí. Sé cuándo la ventana de delante es privada: ya no leo la ventana normal creyendo que es esa, y los atajos del navegador (ctrl+shift+n…) los cambio por la forma que sí funciona.
- [navegador] Extensión 1.3.2: las casillas y botones repetidos en cada fila de una tabla llevan el texto de su fila y salen todas (antes solo dos), y las filas de una lista de correos conservan su hora.
- [navegador] Leer una página nunca devuelve lo que hay en un campo de contraseña, código o tarjeta, aunque sea de texto normal: sale «(oculto)». Un código de un solo uso se reparte entre sus casillas, una cifra en cada una.
- [navegador] Veo los cambios que la página hace tarde («Página 3» ya no dice «sin cambios»). Abrir un sitio solo reutiliza una pestaña del mismo sitio exacto (Gmail ya no lleva a una búsqueda de Google) y, si la dirección lleva a una página ya abierta, voy a esa pestaña.
- [comandos] Los comandos con sudo ya funcionan en Linux: la contraseña la pide la ventana del sistema y va directo a sudo; nunca la veo ni la guardo (sin esa ventana, sudo falla al momento en vez de quedarse esperando). En Windows lo de administrador sigue siendo el aviso de Windows (UAC).
- [comandos] En Linux y Windows un comando nunca ve mis claves ni se queda esperando un teclado que nadie usa (paginador, «[S/n]», Read-Host, git o su administrador de credenciales pidiendo contraseña); tampoco como administrador.
- [micrófono] Supresor nuevo (DeepFilterNet, mejor que RNNoise) más una puerta de ruido: lo que llega más bajo que el umbral (la tele, gente lejos) se corta. Todo se ajusta en vivo en Ajustes y en el menú del micrófono (botones «Supresor» y «Puerta»): intensidad, umbral (de serie −24 dB), cuánto baja lo demás, apertura, mantener y cierre. En Linux va en PipeWire y viene encendido (`aura/install.sh` baja los filtros: DeepFilterNet 0.5.6 y LSP 1.2.38; la puerta necesita el paquete 7zip).
- [micrófono] Windows: el mismo supresor (modelo oficial de DeepFilterNet3, preparado para tiempo real: 67 ms de retraso, ~16 % de un núcleo) y la misma puerta van dentro de mi oído, después de la cancelación de eco de Windows, y «Escucharme» oye lo que me llega. Vienen APAGADOS: con tus turnos guardados en este PC el transcriptor te entendía peor con ellos (errores de palabras 44 % → 68 %, frases vacías 6 → 14 de 30) y la puerta a −24 dB borraba todas tus frases más bajas (aquí tu volumen va de −14 a −56 dB según la ganancia del micrófono). Si los enciendes en Ajustes, empieza con poca intensidad (15 era casi neutro). `install.ps1` baja el modelo.
- [oído] Solo despierto con mi nombre (interruptor «Solo despierta con su nombre» en Ajustes): sin «Aura» solo te escucho mientras trabajo o en los segundos de seguimiento tras responderte. Esos segundos cuentan desde que EMPIEZAS a hablar (una frase larga que acaba después ya no se pierde) y cada respuesta mía los vuelve a abrir mientras sigas contestando a tiempo. Si te pregunté algo, te espero 15 s (Ajustes); sin voz, sumo el tiempo de leerme.
- [puntero] Destello verde cuando oigo mi nombre y un anillo verde alrededor del puntero mientras puedes hablarme sin decir «Aura»: lleno y latiendo mientras trabajo, hablo o espero tu respuesta; se vacía en los segundos que quedan tras mi voz. Sin anillo, solo despierto con mi nombre. En Windows y en Linux.
- [oído] Si solo dices «Aura» (u «Oye Aura») contesto «¿Sí?» al momento y te escucho. Si me llamas por mi nombre mientras hablo, me callo y te escucho (antes solo bajaba la voz); mi propia voz diciendo «Aura» por los altavoces no me para.
- [oído] «Eh, oye, Aura, ¿…?» cuenta como dirigido a mí, y una orden que empieza con algo que suena a «Aura» («Auda, vamos a Netflix», «Ahora vamos a Netflix») también; «ahora vamos a comer» no (por el significado, no por listas de palabras). Ya no convierto «Aura» en «Laura» al cruzar las dos transcripciones.
- [oído] Sin conversación abierta, las frases cortas (hasta 4 palabras, ajustable en Ajustes) se confirman con el transcriptor de la nube: el del PC oía «Hola, Aura» como «Hola, o» y te ignoraba. Los tramos en los que el del PC no sacó ninguna palabra también se confirman con la nube y, si tampoco eran para mí, salen en el panel como «Omitido · (sonido sin palabras · N s)»: nada se pierde sin rastro.
- [conversación] Veo lo que dijiste en los últimos 2 minutos sin llamarme: «te lo dije sin decir Aura, léelo» funciona (nunca lo tomo como órdenes, ni mi eco ni lo que solo inventó la nube). Si me llamas por mi nombre siempre atiendo, aunque el clasificador crea que no era para mí. Repetir, aclarar o quejarte de lo que hago mientras lo hago corrige esa tarea en vez de ponerla en cola; «baja un poco más» se entiende por lo que estaba haciendo si no es mi voz.
- [voz] Si Google devuelve un error en una frase (el 400 de «intentó generar texto»), la reintento y, si sigue, pasa al siguiente modelo de voz en vez de quedarme muda. Cuando solo quedan las voces lentas (las que mandan el audio de golpe), la primera frase se pide sola y al instante y el resto se descarga mientras suena. Una respuesta que aún se está generando ya no se pierde porque digas algo más mientras tanto: solo se corta lo que ya está sonando.

## 1.5.0 · 2026-12-20
- [oído] Te contesto antes: una frase terminada cierra tu turno tras 0,7 s de silencio (antes 1 s) y ya no espero 2 s cuando el transcriptor del PC aún no oyó palabras, cuando tras tu frase queda un ruido sin palabras o cuando el borrador tardaba detrás de otra transcripción (ahora va en su propio hilo). «Hola, Aura» sola sí espera a que sigas. En el banco (`tests/banco_oido.py`, tus turnos reales): fin de tu voz → texto, mediana 0,69 s (antes 2,3 s).
- [oído] Si el transcriptor del PC entendió una frase completa, la uso tal cual: ya no espero ~1,2 s a la nube ni la pago. La nube solo entra cuando lo local no está seguro (vacío, cortado). En el banco: 8 llamadas en vez de 23 (−67 % de tokens).
- [oído] Lo que solo la nube «oyó» (el PC no oyó ninguna palabra) ya no me llega como si me hablaras, salvo que diga mi nombre: eran frases inventadas a partir de ruido o de mi propia voz («Ábreme la ventana por 17», «Hola, buenas tardes, restaurante»).
- [oído] Mi propia voz por los altavoces: lo que suena mientras hablo (y 0,3 s después) solo cuenta si dice mi nombre o es una orden de parar; ni siquiera va a la nube, salvo que me interrumpas claramente más fuerte que yo. En el banco, con mi voz devuelta por los altavoces: 0 de 8 frases de eco aceptadas (antes 8 de 8).
- [oído] Una voz mucho más baja que la tuya (otra habitación, una tele lejos) ya no entra en la conversación sin mi nombre: aprendo tu volumen de las veces que me llamas.
- [oído] Si el transcriptor del PC devuelve vacío con voz clara, lo reintento una vez con el audio realzado (recuperó «Hola, Aura, ¿por qué hay tanta latencia?» sin la nube).
- [oído] Ajustes → «Lo que oí»: todo lo que me llegó, también lo que descarté y por qué (eco de mi voz, voz lejana, sin palabras, inventado por la nube), con ▶ para escuchar exactamente ese audio. Guardo los últimos 200 turnos (50 MB como mucho).
- [micrófono] Windows: los interruptores de Micrófono hacen algo de verdad: «Supresor de ruido» enciende o apaga el del procesador de voz de Windows y «Mejora de voz» corta los graves; «Supresor de ruido fuerte», las perillas y «Quitar también la música» dicen que en Windows no aplican (o que ya es así). «Escucharme en tiempo real» funciona en Windows: oyes exactamente lo que me llega.
- [micrófono] Windows: al arrancar el oído digo si la cancelación de eco está activa; si no pudo arrancar lo digo en el panel, en Ajustes y como error, en vez de seguir en silencio con el micrófono sin procesar.
- [voz] Windows: mi voz empieza antes: el reproductor queda listo entre respuestas (abrirlo costaba 0,7–1,4 s por respuesta en este PC).
- [interfaz] Guardar el cupo de la voz ya no congela la interfaz (se escribe aparte; se medían 253 ms), y si la interfaz se atasca dentro de Qt el registro dice qué otros hilos estaban ocupados.
- [navegador] Mi extensión del navegador (1.3.1) está lista para las tiendas: nombre y descripción en español e inglés, enlace a mi web y paquetes para Chrome Web Store, Edge Add-ons y Firefox (`browser_build.py --tiendas`, en `dist/extension/`). Hace lo mismo que antes; para publicarla, `docs/tiendas/README.md`.
- [interfaz] En Linux mi interfaz es Qt, la misma que en Windows: el panel, la gota, las ondas de la voz, los dibujos, la tarjeta de aprobación, Ajustes (con Conectores) y mi icono en la bandeja (clic izquierdo abre el panel, derecho el menú con los modos). Ctrl+Espacio sigue funcionando (X11) y solo hay una Aura abierta a la vez. Mis manos en Linux (ventanas, accesibilidad, portapapeles, teclado) funcionan igual dentro del bucle de Qt. GTK queda de reserva una versión: `AURA_UI=gtk`.
- [instalación] `aura/install.sh` prepara la interfaz en un entorno propio sobre el Python del sistema (`~/.local/share/aura/ui-venv`: PySide6 más el GTK/Wnck/AT-SPI del sistema) y lo rehace solo si ese Python cambia de versión. Para pasar de GTK a Qt basta `aura/install.sh --interfaz` y reiniciarme. Si a Qt le falta una librería de X11 (por ejemplo libxcb-cursor0) lo digo con el `sudo apt install` exacto.
- [arranque] Sin ese entorno arranco con GTK como antes. Si la interfaz Qt se cae en sus primeros 20 s, el supervisor me vuelve a abrir con GTK y lo anota en gui.log (`aura/install.sh --interfaz` lo repara).
- [dibujo] En un escritorio Linux sin compositor (Xfce o MATE sin efectos) mis dibujos se recortan a lo dibujado: nunca tapan la pantalla de negro.
- [estado] Lo que hago en el navegador se ve en el panel también al rellenar un formulario («Rellenando Nombre, País»: los nombres de los campos, nunca lo que escribo) y al subir un archivo («Subiendo informe.pdf»).
- [interfaz] Abrir Ajustes ya no espera a leer del disco la sección de Conectores: la cargo al arrancar.
- [comandos] Un comando que sigue de fondo (pasados 20 s) corre como una rutina: si me reinicio sigue en marcha y lo retomo, «para» lo detiene y te aviso igual al terminar o fallar (también si terminó mientras estaba cerrada). En Linux todos mis comandos van así; en Windows solo los que piden más tiempo que el normal (`timeout` > 30 s), porque allí arrancar uno así cuesta ~2,5 s.
- [navegador] Ya no releo la página tras cada acción: solo si su resultado no muestra el cambio («ahora: …», ✓, navegó) o si me faltan los números de una página nueva.
- [voz] Linux: rehacer la lista de nombres de este PC (la que corrige nombres mal transcritos) ya no frena la interfaz: en ella solo leo las ventanas (~3 ms con 80 ventanas); apps, barra y pestañas se leen aparte. Y la lista vuelve a traer las apps instaladas (en Linux se quedaba sin ellas).
- [banco] El banco de pruebas carga mi extensión en su navegador desechable (Edge en Windows, Chrome en Linux) y mide `navegador`: 4 tareas nuevas (formulario con etiquetas, tabla, enlace a pestaña nueva, descarga) y las 4 de antes ya por la extensión; la de accesibilidad queda aparte y se omite si la sesión de Windows está bloqueada.
- [navegador] El modelo ve por fin los parámetros de `navegador` (accion, n, en…), `medios`, `novedades` y `aura_interfaz`: antes le llegaban vacíos y en cada tarea del navegador gastaba una llamada probando `navegador` sin nada. En el banco real: 3,25 llamadas por tarea en vez de 4,5, sin herramientas fallidas.
- [apps] Al pulsar un botón digo qué cambió en la ventana («Pulsé «2» («Pantalla» dice ahora «12+2»)»), así veo al momento si pulsé el que no era (la calculadora quedó en 32 en vez de 42 por pulsar el 2 donde iba el 3). Al escribir con Intro compruebo antes que el campo dice lo que escribí: si faltan o sobran letras, o el campo ya tenía algo (el «0» de una calculadora: «05+9»), no pulso Intro y lo digo; después de Intro digo lo que quedó.
- [conectores] Lo que tienes conectado (Gmail, Calendar, Drive, GitHub…) va con sus acciones en mi herramienta `conector`, así que «¿cuántos correos sin leer tengo?», «¿qué tengo en el calendario esta semana?» o «¿tengo notificaciones en GitHub?» son una consulta y una respuesta (2 llamadas, 2-4 s, < 0,001 USD cada una, probado con cuentas reales). Gmail sabe contar (`contar`: los sin leer exactos de la bandeja, no los 8 de una página) y GitHub avisa si hay más notificaciones de las que mostró. Al conectar Google, la página del navegador ya no dice «Conectado» si no marcaste la casilla de un servicio: espera a comprobar los permisos y dice qué falta.
- [comandos] Windows: cualquier comando mío sobrevive a un reinicio, también los normales (antes solo los de `timeout` > 30 s, y ni esos: reiniciarme con arrancar.py es `taskkill /T`, que se llevaba la consola y el trabajador por ser procesos hijos míos). Mi PowerShell caliente ya no cuelga de mí: si me reinicio (una mejora aplicada, una caída, una actualización) el comando sigue, guarda su salida, lo retomo y te aviso con el resultado; respeta su tiempo máximo aunque yo no esté, y «para» lo detiene con todo lo que arrancó, también después de reiniciarme. Las órdenes cortas tardan lo mismo (~10 ms en caliente). Con el equipo muy cargado ya no me rindo antes de tiempo: espero a que PowerShell arranque y el tiempo máximo de un comando cuenta desde que puede ejecutarlo, no mientras carga.
- [conectores] Si al entrar o vincular una cuenta la página pide un código que te mandaron por correo, lo traigo yo de tu Gmail (o Outlook) y lo escribo: acción `codigo` (solo el último código de ese servicio de los últimos minutos, con quién lo envió y hace cuánto; espera hasta 45 s si aún no llegó y «para» la detiene). Es solo lectura, no pregunta. Nunca lo digo, ni lo apunto en memoria, recetas, registros o el banco, ni aparece en el panel: sale como «••••••».

## 1.4.0 · 2026-12-20
- [memoria] Recuerda por el significado aunque lo digas con otras palabras («el excel de las ventas» encuentra «el informe de ventas»), sin traer recuerdos que no vienen al caso.
- [conectores] Uso los servicios en línea por su API, no por el navegador: Gmail, Google Calendar, Drive, Docs, Sheets, Contactos y Tasks; Outlook, su calendario, OneDrive, To Do, OneNote, Teams y Azure; GitHub, Render, Vercel; y por sus servidores MCP oficiales Notion, Linear, Jira/Confluence, Trello, Todoist, ClickUp, Airtable, monday, Miro, Lucid, Canva, Typeform, Intercom, Stripe, PayPal, Hostinger, Supabase, Cloudflare, Netlify, Sentry, Dropbox y WhatsApp Business; Obsidian (tu carpeta de notas). Una sola herramienta: `conector` (sin servicio: cuáles hay; accion=herramientas: qué puedo hacer en uno).
- [conectores] Conectar en 1–3 clics: Ajustes → Conectores → Conectar y apruebas en la página del servicio (o «conecta mi Notion»). Las claves personales se pegan en Ajustes, nunca por voz. Los permisos se guardan cifrados solo en este equipo (Administrador de credenciales de Windows / llavero de Linux) y se renuevan solos; Desconectar los borra y los retira en el servicio.
- [permisos] Enviar, publicar, borrar o pagar en un servicio conectado pasa por tus modos (enviar, papelera, borrado definitivo, dinero); conectar o desconectar es «cuentas» y pregunta siempre; crear o cambiar algo en una cuenta (borrador, evento, tarea) pregunta solo en manual. «Siempre» vale para una acción de un servicio (gmail.enviar), no para todos.
- [conectores] Google y Microsoft necesitan que BizzGrowth registre su app (pendiente, ver conectores/CATALOGO.md); GitHub mientras tanto con token personal.
- [velocidad] Una orden de una sola acción que la herramienta comprueba por sí misma (cerrar, maximizar o poner delante una ventana, guardar en la memoria, abrir una app, una web o un archivo, cambiar de pestaña, volumen, música) termina sin otra llamada al modelo: la respuesta sale del propio resultado («Listo: cerré «Ventana de prueba 2».», «Anotado: …»). Nunca si pediste algo más o una información, si falló o el resultado trae una salvedad, ni tras una corrección; tus 3 modos preguntan igual que antes.
- [velocidad] Tras ver los botones de una ventana, encontrar un archivo o abrir una app o web, el resultado lleva una pista de una línea para que el modelo pida juntos los pasos siguientes (y la frase final si con ellos acaba).
- [navegador] Manejo páginas web a fondo por mi extensión, sin capturas: pulso, escribo y adjunto por el texto que se ve o la etiqueta del campo (`en=`), relleno varios campos de un formulario en una sola orden (`rellenar`) y lo envío solo si está completo (si falta uno obligatorio digo cuál), y subo un archivo tuyo cuando me lo pides (`subir`, a un campo o soltándolo en la zona de arrastrar).
- [navegador] Leo las páginas con estructura: títulos, tablas por filas y campos con su etiqueta (también los que no tienen `<label>`), dentro de componentes y marcos de la misma web; busco algo en toda la página aunque esté fuera de pantalla y espero a que aparezca. El número de cada elemento se mantiene mientras la página siga; si la página cambió, no pulso un número viejo.
- [navegador] Los avisos propios de la página ya no me bloquean: acepto los avisos, a una pregunta («¿Seguro que…?») respondo Cancelar salvo que me pidas aceptar (`dialogo=aceptar`) y te digo qué preguntó; las ventanas emergentes se abren como pestaña nueva y digo cuál.
- [navegador] Cada acción dice qué pasó de verdad: si navegó, qué apareció («ahora: …»), qué pestaña nueva se abrió, qué diálogo salió y si una descarga terminó (con su ruta, comprobada en el disco). Si pido reproducir un vídeo y sigue en pausa, lo digo.
- [permisos] Contraseñas, tarjetas y botones que envían un inicio de sesión o un pago nunca se tocan por texto ni al rellenar: solo por su número, para que tus modos pregunten. Subir un archivo tuyo cuenta como enviar.
- [navegador] Probado de punta a punta en Windows con Edge y en Linux con Chrome y Firefox. En este PC, Google Chrome está administrado por la empresa y no deja cargar mi extensión sin publicar: en Chrome hace falta publicarla en su tienda (o permitirla en la consola de administración); Edge sí la carga.
- [motor] Comparé en el banco (Linux, 8 tareas reales) DeepSeek Flash, DeepSeek V4 Pro, Gemini 3.8 Flash y Gemini 3.5 Flash-Lite: sigo con DeepSeek Flash de serie (8/8, el más barato). Si eliges Gemini en Ajustes ahora uso Gemini 3.8 Flash y funciona con herramientas de varios pasos (devuelvo su firma de razonamiento). Nueva mezcla opcional (`engine.escalate` en ui.json, apagada de serie): empieza con el modelo rápido y pasa a uno más capaz si la tarea lleva muchos pasos o le fallan acciones.
- [ventanas] En Windows, poner una ventana delante mientras usas otra app ya no falla a la primera: prueba los pasos estándar en orden comprobando tras cada uno (permiso de primer plano, entrada unida a la ventana activa, la pulsación de Alt que no llega a tu app como tecla, SwitchToThisWindow; restaura si está minimizada). Si Windows no lo permite lo dice (nunca «hecho»), hace parpadear su botón en la barra de tareas para que hagas clic, y con la sesión bloqueada lo dice al momento.
- [velocidad] En Windows, pulsar, seleccionar una fila, escribir en un campo y dar el foco ya no esperan ~2 s cuando otra app tiene el foco o la sesión está bloqueada (~0,15–0,2 s): uso la acción por defecto del control (LegacyIAccessible) antes que la de UI Automation; un desplegable editable recibe el texto en su campo, y desplazar con la rueda ya no trae la ventana delante si la rueda le llega igual.
- [orquestación] Sigo disponible mientras trabajo: una petición nueva se acepta al momento (en ~2 ms, y lo ves: «También: …») y corre a la vez que las otras; si necesita teclado o ratón solo espera el paso que otra tarea esté dando, no a que termine. Las manos se toman solo el instante de pulsar o escribir, nunca mientras pienso, espero una ventana o tu aprobación (medido: una tarea las retenía 2,6 s, hasta 1,1 s seguidos, y otra esperaba 1 s; ahora 0,5 s en ráfagas de ≤ 0,2 s y 0 de espera).
- [orquestación] «Para» termina todo en menos de 0,5 s (medido 0,06–0,36 s), también un paso atascado dentro del sistema: la tarea queda cancelada, las manos libres y no digo nada después. Un fallo a mitad nunca deja las manos tomadas, y una tarjeta que se quede en «trabajando» sin tarea detrás se cierra sola.
- [orquestación] Un pedido con partes independientes («cuenta los informes y mientras multiplica en la calculadora») se reparte en partes que corren a la vez (herramienta `paralelo`, lo decide el modelo) y te doy UNA respuesta con todo.
- [orquestación] Un comando que sigue corriendo a los 20 s pasa a segundo plano (ajuste `fondo_s`): te contesto ya y te aviso cuando termina o falla, con su última línea. «Para» o «para el comando» lo detiene.
- [estado] «¿Cómo vas?» dice todo lo que está en marcha: tareas, rutinas y vigilancias, mejoras, encargos y comandos de fondo (del almacén, al instante). Al decir «para» te digo qué sigue de fondo (rutinas, encargos) por si también lo quieres parar.
- [interfaz] Nada bloquea la interfaz: un vigía anota cada bloqueo de más de 100 ms (evento `stall`, con dónde estaba; ajuste `vigia_ms`). Quitados: la lista de nombres del PC se rehacía en la interfaz (Windows: 1,9 s congelada cada 90 s), cada petición miraba el escritorio y los nombres en ella (~0,23 s), entender lo que dices (hasta 0,35 s si la memoria estaba indexando), guardar los ajustes, leer la conversación del panel y los trabajos de fondo en cada frase; una espera de la interfaz a sí misma (hasta 60 s) y la aprobación que la hacía girar en bucle.
- [banco] Nueva categoría «concurrencia»: tres peticiones a 0,5 s (un comando largo, una acción en una app y una pregunta), «para» con todo en marcha y un pedido en partes; mide aceptación, total frente a la petición más larga, manos por tarea, «para» y bloqueos de la interfaz.

## 1.3.1 · 2026-12-20
- [velocidad] Varios pasos en una sola respuesta del modelo: tras ver los botones escribe y pulsa a la vez, y una cuenta o un texto va entero de una vez (nunca tecla a tecla); las lecturas de un mismo paso van a la vez. Si un paso falla, no sigue con los que dependían de él.
- [velocidad] Termina sin una llamada más al modelo cuando la herramienta ya lo confirma también al cerrar ventanas o pestañas, abrir archivos, guardar en la memoria, copiar al portapapeles o anclar en la barra (antes solo abrir, pulsar, música y volumen); ya no relee lo que el resultado confirma («Ahora dice…»).
- [velocidad] La primera orden tras arrancar ya no espera ~1,3 s a la lista de nombres del PC: se prepara al arrancar (con dos conexiones abiertas para dos tareas a la vez) y luego se renueva en segundo plano.
- [tareas] El límite de pasos cuenta llamadas al modelo y da un paso más mientras la tarea avanza (hasta 16); si se atasca o repite, para como antes.
- [memoria] Tras reiniciar ya no apunta la orden que está contestando como «me reiniciaron antes de responder a esto».
- [sistema] En Windows ya no se presenta como un PC Linux.
- [botones] Pulsar espera a que el botón haga efecto antes de seguir (las apps Qt lo aplican ~0,1 s después): varias pulsaciones seguidas cuentan todas (pulsar tres veces suma tres) y lo que lee justo después ya es el valor nuevo (7 × 8 da 56). En Windows y Linux.
- [botones] En Windows, pulsar una fila de una lista la selecciona (antes la «abría» sin seleccionarla y «borra la tarea seleccionada» no borraba nada); doble=si la abre.
- [leer] En Linux, leer una ventana de app da las etiquetas con sus valores (Nombre, Correo…, «Pedido nº 48213»), como en Windows; antes solo salían los valores.
- [elementos] En Linux, un desplegable editable sale con su etiqueta («Ciudad») y su valor aparte («Bogotá»), y los campos de texto muestran lo que dicen.
- [ventanas] Una ventana se reconoce por sus palabras propias, no por las que comparte con otras: «Calculadora de prueba» ya no se confunde con «Formulario de prueba» si la calculadora no está abierta; entonces lo dice (y se abre la app).
- [comandos] En Windows, PowerShell lee y escribe UTF-8: un archivo sin BOM ya no sale con «dÃ­a» por «día».
- [comandos] En Windows cada comando es casi instantáneo (~0,01–0,3 s en vez de ~1–1,7 s): Aura mantiene una PowerShell oculta preparada; parar o el tiempo límite siguen cortando el comando y lo que él abrió (no lo que abrieron comandos anteriores).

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
- [conectores] Si Google (o Microsoft/GitHub) concede menos permisos de los pedidos —la casilla del servicio sin marcar—, Aura ya no dice «conectado»: explica que hay que marcarla. Google validado con una cuenta real (Calendar, Gmail, Drive, Contactos, Tasks, Docs, Sheets).
- [motor] Ya no da por terminada una tarea cuando el modelo solo anuncia lo que va a hacer («I'll fill in the form»): distingue plan de resultado por significado, en cualquier idioma. Banco real en Windows: 33/40; los dos formularios que fallaban por eso, ahora bien.
- [banco] El Edge de prueba ya no se queda sin CPU con el PC cargado (la extensión dejaba de responder), no entra solo a la cuenta de trabajo y corta al instante la conexión del navegador anterior. Pulsar un enlace de descarga espera a que el archivo llegue (hasta 24 s).
