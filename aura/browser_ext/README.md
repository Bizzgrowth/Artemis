# Puente de navegador de Artemis (extensión + mensajería nativa)

Artemis controla tu navegador real (con tus sesiones) sin depurador, sin barra de aviso y sin tocar `navigator.webdriver`.
Sirve para cualquier navegador: **Brave, Chrome, Chromium, Edge, Vivaldi, Opera** (misma extensión MV3) y **Firefox,
LibreWolf** (variante generada del mismo código). Puede haber varios conectados a la vez: `navegador` usa el que
tienes delante, o el que pidas (`navegador=firefox`, o `tab=firefox:12`); `pestanas` los lista todos etiquetados.

Versión 1.5.1: une las dos líneas que salieron de la 1.2.10, la de Windows (1.3.0–1.3.2: `en=`, avisos de la página,
`subir`, `rellenar`, lectura con títulos y tablas, tiendas e idiomas) y la de Linux (1.2.11–1.5.0: cada acción devuelve
la página, `n` por texto, `pasos`, marcos y componentes web, clic real, pestañas en segundo plano, descargas).

Una sola fuente (`manifest.json`, `background.js`, `content.js`, `popup.*`, `icons/`, `_locales/` con nombre y
descripción en español e inglés: «Artemis navegador · BizzGrowth») y un generador:

    python3 aura/browser_build.py        # escribe browser_ext/dist/chromium/, dist/firefox/ y dist/aura-bridge-firefox.zip
    python3 aura/browser_build.py --icons   # regenera los iconos desde aura/icons/aura.svg
    python3 aura/browser_build.py --tiendas # zips para Chrome Web Store, Edge Add-ons y AMO en <repo>/dist/extension/

Publicar en las tiendas (fichas, permisos, privacidad, imágenes, clic a clic): `docs/tiendas/README.md`. Los zips de
Chrome y Edge van sin `"key"` (las tiendas dan su propio ID: ponlo en `STORE_IDS` de `browser_install.py`; el de la
Chrome Web Store también vale en `browser_ext/ids.json`, `chrome_web_store`). Fichas y privacidad de la línea Linux:
`browser_ext/tienda/`.

## Pasos de una sola vez

1. Registrar el host nativo en todos los navegadores instalados (idempotente, solo escribe un JSON pequeño por navegador):
   `python3 aura/browser_install.py` (`--list` para ver qué haría).
2. Generar las versiones: `python3 aura/browser_build.py`.
3. **Brave / Chrome / Chromium / Edge / Vivaldi / Opera**: abre `brave://extensions` (o `chrome://extensions`, `edge://extensions`...),
   activa **Modo de desarrollador**, **Cargar descomprimida** y elige `aura/browser_ext/dist/chromium/`
   (la carpeta `aura/browser_ext/` también vale). El ID es fijo: `maachmcdaljkbapfgccpjbdafeohcfao`.
   Si ya la tenías cargada, pulsa **Recargar** en su tarjeta; si pide aceptar permisos nuevos (descargas, red), acéptalos.
   *Chrome 137+ ya no acepta `--load-extension` por línea de comandos; desde la página de extensiones sigue funcionando.*
4. **Firefox / LibreWolf**: ver abajo (Firefox de serie no conserva extensiones sin firmar).
5. Artemis detecta la conexión sola (unos segundos). El icono de la barra se pone azul con «Conectada a Artemis» y gris con
   «Artemis no está abierta»; pulsarlo abre un panel de solo lectura (navegador, hora del último comando).

Si mueves o renombras la carpeta de Artemis, vuelve a ejecutar `browser_install.py` (el manifiesto guarda la ruta de
`browser_host.py`). Para quitarlo: `python3 aura/browser_install.py --remove` y elimina la extensión.

## Firefox: permanencia de la extensión

Firefox «Release» solo conserva para siempre los complementos **firmados por Mozilla**. Uno sin firmar se carga como
*temporal*: funciona hasta que cierras Firefox y hay que volver a cargarlo. Opciones reales:

1. **Firma «unlisted» en AMO (recomendada, gratis, autodistribución).** Hay que hacerla tú con tu cuenta de Mozilla
   (Artemis no crea cuentas ni firma nada):
   1. Entra en <https://addons.mozilla.org/developers/> con tu cuenta de Firefox (o crea una).
   2. **Submit a New Add-on** → elige **On your own** (distribución propia, «unlisted»; no se publica en la tienda).
   3. Sube `aura/browser_ext/dist/aura-bridge-firefox.zip` (lo genera `browser_build.py`). El ID es
      `aura-bridge@bizzgrowth`; la validación automática suele tardar unos minutos.
   4. Descarga el `.xpi` firmado y ábrelo en Firefox (arrástralo a la ventana o `about:addons` → engranaje →
      *Instalar desde archivo*). Queda instalado de forma permanente y Firefox lo actualiza solo si publicas otra
      versión con el `version` más alto del `manifest.json`.
   Alternativa por línea de comandos: `npx web-ext sign --channel=unlisted --api-key=... --api-secret=...` (claves de
   <https://addons.mozilla.org/developers/addon/api/key/>).
2. **Firefox Developer Edition, Nightly o ESR sin marca** (o LibreWolf si su política lo permite): en `about:config`
   pon `xpinstall.signatures.required` = `false` y carga el complemento sin firmar (`about:debugging` → *Este Firefox* →
   *Cargar complemento temporal*, o instálalo desde el `.zip`/`.xpi`); en estas versiones sí es permanente. En Firefox
   Release y en el ESR oficial esa preferencia se ignora.
3. **Temporal** (solo para probar): `about:debugging#/runtime/this-firefox` → *Cargar complemento temporal* →
   `aura/browser_ext/dist/firefox/manifest.json`. Se pierde al reiniciar.

En Firefox MV3 los permisos de sitio pueden pedirse al instalar: acepta «Acceder a tus datos de todos los sitios web»,
o `navegador` no podrá leer páginas. El host nativo de Firefox va en `~/.mozilla/native-messaging-hosts/` (LibreWolf:
`~/.librewolf/native-messaging-hosts/`); `browser_install.py` lo escribe.

## Qué hace (y límites)

- Pestañas de todos los navegadores, leer (diálogo primero, fondo inerte, compacto: títulos `#`, tablas por filas,
  campos con su etiqueta; shadow DOM y marcos de la misma web), pulsar/escribir con eventos reales (hover/foco antes del
  clic, tecla a tecla), `imagenes`, `descargar` (a la carpeta de descargas del navegador), `red` (tráfico multimedia/json
  visto, solo lectura). `abrir` reutiliza una pestaña del mismo host (mail.google.com no es «la de Google» de una
  búsqueda) solo si no muestra otra cosa; si una dirección lleva a otra (gmail.com → mail.google.com) lo aprende, y si
  lleva a una página ya abierta va a esa pestaña en vez de duplicarla.
- Controles repetidos en cada fila de una tabla o lista (casillas, «Ver», «Más acciones») llevan el texto de su fila en
  el nombre (`checkbox "Seleccionar fila · Proyecto C"`) y salen todos; una fila larga (un correo) conserva su final,
  donde suele estar la hora. `en=` con el nombre copiado de leer elige esa fila; el texto de la fila solo no elige sus
  botones.
- Un clic cuyo efecto llega tarde (un botón que primero pregunta a su servidor) se vigila hasta 1,4 s más antes de decir
  «sin cambios». Un código de un solo uso escrito en una de sus casillas de un carácter se reparte, una por casilla,
  desde la primera («N de M llenas»).
- Por número (de leer, estable mientras la página siga; un número de otra página se rechaza y la respuesta trae la
  página como está ahora) o por `en=` (texto visible o etiqueta, lo busca la página entera: si coincide con varios,
  devuelve los candidatos con su fila). `n` también acepta el texto visible del elemento (`find`: uno solo, o los
  candidatos con su número; la opción de una lista cerrada se elige en ella). Un número sigue a la cosa que nombraba
  (`esp`: si la página se redibuja o recicla filas, la busca por su nombre y nunca cae en otra). `leer en=` busca en toda la página y espera
  hasta 8 s a que aparezca. `rellenar campos={etiqueta: valor}` (texto, desplegable, casillas, grupos de opciones,
  fechas, listas de sugerencias) con `enter=si` envía el formulario solo si es válido. `subir archivo=` lo pone en el
  campo de archivo o lo suelta en la zona de arrastrar (la extensión recibe los bytes en trozos de 700 KB).
- `alert`/`confirm`/`prompt` y `window.open` de la página se atienden solo durante 6 s tras una acción de Artemis (en el
  mundo de la página, `scripting` MAIN): aviso aceptado y contado, pregunta respondida con `dialogo=` (si no, Cancelar),
  emergente abierta como pestaña. Fuera de ese momento la página se comporta como siempre.
- Contraseñas, códigos, tarjetas y botones que envían un login o un pago: nunca por `en=` ni `rellenar`; solo por su
  número, cuando Artemis ya conoce esos hechos del DOM (así el permiso de sus modos se pide siempre). Leer nunca devuelve
  el valor de un campo de contraseña, código o tarjeta, aunque sea de texto normal: sale `=(oculto)`, después de sus
  hechos (`[pw] =(oculto)`).
- Bóveda (`boveda.py`): `fill_probe {tab?}` inyecta una función del paquete (`vaultPage`, `scripting` en todos los
  marcos: el formulario de pago suele estar en un iframe de otra empresa) y devuelve
  `{tab, host, secure, frames: [{id, host, secure, kinds}]}`, solo los tipos de campo (usuario, clave, numero,
  vencimiento, mes, anio, cvv, titular), nunca valores. `fill {tab, top, frames: [{id, host, values}]}` escribe en cada
  marco si la pestaña sigue en `top` («cambió de sitio» si no) y el marco en su host con https o local («la página
  cambió»); responde `{done, bad}` con tipos, jamás valores. Ignora campos ocultos, fuera de la página o transparentes
  (trampas), elige mes/año en sus desplegables, escribe «MM/AA» en una sola casilla y borra lo que quedó a medias.
- Cada acción devuelve cómo quedó la página (`view`: solo lo nuevo o cambiado, o la página entera si es otra o se
  abrió/cerró un diálogo; `vista=no` la omite) y espera a que la página termine, también si dice «Cargando…».
  `pasos` encadena varias acciones en una llamada. `esperar texto=` hasta que aparezca en pantalla (`seen`).
  `atras`/`adelante`/`recargar` (`hist`), ventana nueva (`ventana=nueva`), pestañas cerradas (`closed`, `reopen`) y
  ventanas normales y privadas (`wins`, `inc` en cada respuesta: de una privada Artemis no guarda nada).
- Botones iguales en cada tarjeta («Añadir al carrito» bajo cada producto) llevan el texto de su tarjeta; las listas
  muestran sus opciones al leer (`{Elige|Colombia|México}`); una casilla dice al pulsarla si quedó `(marcado)`; un cuadro
  de escribir dice de qué panel es (`en «Marta»`) y nunca se queda fuera del límite de la lectura; `agregar=si` escribe
  al final sin borrar (y un texto largo que ya había nunca se reemplaza).
- Componentes web (shadow DOM abierto y cerrado), cosas que solo tienen el puntero de mano, y marcos: los de la misma web
  se leen dentro de la página; los grandes de otra web (o los de un formulario o diálogo) se leen aparte, con números
  1000+, 2000+…
- Clic real (Linux, `xdotool`): con el navegador delante, Artemis lleva el puntero al elemento (`aim`), la página confirma
  con un evento de verdad que está encima (`under`) y solo entonces hace clic; `landed` cuenta lo que pasó.
  `modo=derecho|encima`: clic derecho, solo pasar el puntero.
- Una pestaña en segundo plano va igual de rápido (sus relojes los cuenta la extensión) y su sonido se controla en todos
  sus marcos sin activarla (`media` desde el fondo; `armar` + una tecla real para la pantalla completa). Descargas con la
  sesión del navegador, también de galerías donde «foto.jpg» lleva a una ficha (`otra`), y su estado (`dlstate`).
- Si el proceso de la extensión muere (Brave, descargando), la primera página abierta la despierta al momento (`hilo`).
- `front` → `{focused, n}`: si alguna ventana que la extensión ve tiene el foco (una ventana privada es invisible para
  ella: si ninguna lo tiene, la de delante puede ser privada).
- Fuera del clic real los eventos son sintéticos (`isTrusted=false`): algunas webs muy estrictas pueden ignorarlos; los
  menús que solo se abren con `:hover` de CSS no se pueden activar sin ratón real.
- Las páginas internas (`brave://`, `about:`, tiendas de extensiones) no se pueden leer ni controlar.
- Los marcos pequeños de otro sitio (anuncios) no se leen; en los de pago solo escribe la bóveda (`fill`). En un Chrome
  administrado por una empresa la política puede prohibir extensiones sin publicar («Loading of unpacked extensions is
  disabled by the administrator»).

Pruebas: `aura/tests/test_browser_bridge.py` (Linux, Xvfb: Brave, Chrome, Firefox) y `aura/tests/test_navegador_windows.py`
(Windows: un Edge propio con perfil temporal y sin cabeza; la extensión de prueba llega al host por un relé WebSocket
local, `browser_build.build(relay=...)`, porque en Windows el navegador solo encuentra el host por el registro real).
- Sockets: `$XDG_RUNTIME_DIR/aura-browser-<navegador>-<pid>.sock` (modo 600), uno por navegador.
  La clave privada de la extensión Chromium está en `~/.local/share/aura/browser_ext_key.pem` (fuera del repo).
