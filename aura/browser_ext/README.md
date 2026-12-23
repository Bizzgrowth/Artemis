# Puente de navegador de Artemis (extensión + mensajería nativa)

Artemis controla tu navegador real (con tus sesiones) sin depurador, sin barra de aviso y sin tocar `navigator.webdriver`.
Sirve para cualquier navegador: **Brave, Chrome, Chromium, Edge, Vivaldi, Opera** (misma extensión MV3) y **Firefox,
LibreWolf** (variante generada del mismo código). Puede haber varios conectados a la vez: `navegador` usa el que
tienes delante, o el que pidas (`navegador=firefox`, o `tab=firefox:12`); `pestanas` los lista todos etiquetados.

Una sola fuente (`manifest.json`, `background.js`, `content.js`, `popup.*`, `icons/`) y un generador:

    python3 aura/browser_build.py        # escribe browser_ext/dist/chromium/, dist/firefox/ y dist/aura-bridge-firefox.zip
    python3 aura/browser_build.py --icons   # regenera los iconos desde aura/aura_icon.svg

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

- Pestañas de todos los navegadores, leer (diálogo primero, fondo inerte, compacto), pulsar/escribir con eventos reales
  (hover/foco antes del clic, tecla a tecla), `imagenes`, `descargar` (a la carpeta de descargas del navegador, subcarpeta
  `Artemis/`), `red` (tráfico multimedia/json visto, solo lectura). `abrir` reutiliza la pestaña del mismo sitio.
- Los eventos son sintéticos (`isTrusted=false`): algunas webs muy estrictas pueden ignorarlos; los menús que solo se
  abren con `:hover` de CSS no se pueden activar sin ratón real.
- Las páginas internas (`brave://`, `about:`, tiendas de extensiones) no se pueden leer ni controlar.
- Sockets: `$XDG_RUNTIME_DIR/aura-browser-<navegador>-<pid>.sock` (modo 600), uno por navegador.
  La clave privada de la extensión Chromium está en `~/.local/share/aura/browser_ext_key.pem` (fuera del repo).

- Ventanas privadas: la extensión solo entra si él la permite ahí (página de extensiones, «Permitir en incógnito»); entonces
  se usa (`"incognito": "spanning"`). Si no, Artemis las maneja por accesibilidad (browser_map.py).
