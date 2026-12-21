# Cambios de Aura

Lo que cambió en Aura, lo más reciente arriba. Aura lo lee con su herramienta `novedades` para saber qué
puede hacer ahora y, si algo de esto falla, pedir la mejora (`mejora iniciar`). Quien cambie el código
(Claude Code, los agentes de mejora) añade aquí una línea por cambio visible: `- [área] qué cambió (cómo se usa)`.
Cada tanda nueva abre un encabezado `## X.Y.Z · AAAA-MM-DD` (sube Z por arreglos, Y por funciones nuevas).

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
