# Publicar «Aura navegador» en las tiendas

Chrome Web Store, Microsoft Edge Add-ons y Firefox Add-ons (AMO). Aquí está todo lo que piden los formularios, listo
para copiar y pegar. Solo falta crear las cuentas, subir el zip y pulsar los botones. Políticas comprobadas en la
documentación oficial el 20/12/2026; los enlaces están al final.

## 0. Antes de nada

| | |
|---|---|
| Versión | `1.3.2`, sacada de `aura/browser_ext/manifest.json` |
| Generar los zips | `python3 aura/browser_build.py --tiendas` (en Windows: `.venv\Scripts\python.exe aura\browser_build.py --tiendas`) |
| Chrome | `dist/extension/aura-navegador-chrome-1.3.2.zip` |
| Edge | `dist/extension/aura-navegador-edge-1.3.2.zip` |
| Firefox | `dist/extension/aura-navegador-firefox-1.3.2.zip` (`npx web-ext lint`: 0 errores y 0 avisos) |
| Imágenes | `docs/tiendas/imagenes/`; se rehacen con `python3 docs/tiendas/hacer_imagenes.py` |
| Web | https://bizzgrowth.github.io/Aura/ |
| Política de privacidad | https://bizzgrowth.github.io/Aura/privacidad.html |
| Soporte | https://github.com/Bizzgrowth/Aura/issues |

Diferencias entre los zips y la extensión sin empaquetar (`aura/browser_ext/`):
- **Chrome y Edge**: no llevan `"key"`. Las tiendas la rechazan y asignan su propio ID; el ID de desarrollo
  `maachmcdaljkbapfgccpjbdafeohcfao` sigue valiendo para la versión sin empaquetar.
- **Firefox**: lleva `background.scripts` en vez de `service_worker` y el id `aura-bridge@bizzgrowth`.
  `strict_min_version` es 142 (desde 140 Firefox entiende la declaración de datos; en Android, desde 142).
  Declara `data_collection_permissions: required = [websiteContent, browsingActivity]` (ver §3).

**Antes de enviar a revisión, comprueba estas cuatro cosas** (si no, el revisor la verá en gris o la rechazará):
1. La web y la política de privacidad están publicadas y abren.
2. La política tiene la sección de la extensión. Hoy no la tiene: texto propuesto en §3.4.
3. **El ID de la tienda está dado de alta en Aura.** Una extensión instalada desde Chrome Web Store o Edge tiene otro ID,
   y el host nativo solo acepta los IDs de `allowed_origins`. Después de subir el borrador y antes de enviarlo a
   revisión, copia el ID (ver cada tienda) en `STORE_IDS` de `aura/browser_install.py`:
   `STORE_IDS: tuple[str, ...] = ("<id de chrome>", "<id de edge>")`. Después publica esa versión de Aura y vuelve a
   ejecutar `browser_install.py` (`install.ps1` lo hace solo). En Firefox el id es siempre el mismo y no hace falta.
4. El revisor puede instalar la app Aura siguiendo las instrucciones de §2.5.

## 1. Textos de la ficha

### Nombre
- es: **Aura navegador**
- en: **Aura browser bridge**

Salen de `_locales/*/messages.json`; la extensión está en español y en inglés.

### Descripción corta
Es la del manifiesto (132 caracteres como mucho).
- es: Conecta tu navegador con Aura, la asistente de voz de escritorio, para que lea y use tus pestañas. Requiere la app Aura.
- en: Connects your browser to Aura, the desktop voice assistant, so it can read and use your tabs. Requires the Aura desktop app.

### Resumen para AMO (250 caracteres como mucho)
- es: Deja que Aura, la asistente de voz de escritorio de BizzGrowth, lea y use tus pestañas: leer la página, pulsar, rellenar formularios, subir y descargar archivos. Solo habla con la app Aura de tu equipo. Requiere la app Aura.
- en: Lets Aura, BizzGrowth's desktop voice assistant, read and use your tabs: read the page, click, fill in forms, upload and download files. It only talks to the Aura app on your computer. Requires the Aura desktop app.

### Descripción larga (es)
```
Aura navegador conecta tu navegador con Aura, la asistente de voz de escritorio de BizzGrowth para Windows y Linux.
Con la extensión, cuando se lo pides en voz alta, Aura usa tu navegador de siempre, con tus sesiones abiertas:

• Lista tus pestañas, cambia de una a otra, abre y cierra páginas.
• Lee la página que tienes delante de forma compacta: títulos, tablas, enlaces y campos con su etiqueta.
• Pulsa botones, escribe y rellena formularios, y comprueba que el envío salió bien.
• Sube un archivo a un formulario y descarga archivos a tu carpeta de descargas.
• Busca en la web con tu buscador predeterminado.

Tú tienes el control: enviar, pagar o iniciar sesión pasa por los modos de aprobación de Aura. Las contraseñas nunca
se leen, y contraseñas y tarjetas solo se escriben con tu permiso.

Privacidad
La extensión solo se comunica con la app Aura instalada en tu equipo, por la mensajería nativa del navegador. No envía
nada a servidores de BizzGrowth, no tiene anuncios ni analíticas, no carga código remoto y no usa el depurador del
navegador. Lo que Aura lee de una página lo usa solo para cumplir lo que le pides; para entender tu pedido, la app Aura
envía el contexto necesario al proveedor de IA que tú configuras (por ejemplo DeepSeek o Google Gemini).
Política de privacidad: https://bizzgrowth.github.io/Aura/privacidad.html

Requisitos
Necesitas la app de escritorio Aura (https://bizzgrowth.github.io/Aura/). Sin ella la extensión no hace nada: su
icono queda en gris con «Aura no está abierta». Aura habla español.
```

### Long description (en)
```
Aura browser bridge connects your browser to Aura, BizzGrowth's desktop voice assistant for Windows and Linux. When
you ask out loud, Aura uses your everyday browser, with the sites you are already signed in to:

• Lists your tabs, switches between them, opens and closes pages.
• Reads the page in front of you in a compact form: headings, tables, links and form fields with their labels.
• Clicks buttons, types, fills in forms and checks that the submission went through.
• Uploads a file to a form and downloads files to your downloads folder.
• Searches the web with your default search engine.

You stay in control: sending, paying or signing in goes through Aura's approval modes. Passwords are never read, and
passwords and cards are only typed with your permission.

Privacy
The extension only talks to the Aura app installed on your computer, through the browser's native messaging. It sends
nothing to BizzGrowth servers, has no ads or analytics, loads no remote code and does not use the browser debugger.
What Aura reads from a page is used only to do what you asked; to understand your request, the Aura app sends the
context it needs to the AI provider you configure (for example DeepSeek or Google Gemini).
Privacy policy: https://bizzgrowth.github.io/Aura/privacidad.html

Requirements
You need the Aura desktop app (https://bizzgrowth.github.io/Aura/). Without it the extension does nothing: its icon
stays grey with «Aura no está abierta» ("Aura is not open"). Aura currently speaks Spanish.
```
Las dos tienen más de 250 caracteres, el mínimo de Edge. Edge pide indicar claramente en la descripción que hace falta
otra app (política 1.2.3). Chrome lo exige por su política de «Minimum functionality».

### Categoría
| Tienda | Categoría |
|---|---|
| Chrome Web Store | **Tools** (alternativa: Accessibility) |
| Edge Add-ons | **Productivity** (no pude comprobar la lista exacta en la documentación: elige la más cercana si no aparece) |
| AMO (hasta 2) | **Tabs** y **Other** |

### Términos de búsqueda (Edge: 7 como mucho, 30 caracteres cada uno)
`asistente de voz`, `voice assistant`, `control por voz`, `voice control`, `automatizar navegador`, `rellenar formularios`, `Aura`

## 2. Revisión: propósito único y permisos

En Chrome están en la pestaña **Privacy** y en Edge en **Privacy**. En AMO se pegan en **Notes for Reviewers**. Van en
inglés, que es lo que leen los revisores.

### 2.1 Propósito único (single purpose)
```
Let the Aura desktop voice assistant read and operate the user's browser tabs when the user asks it to (by voice),
through native messaging to the Aura app installed on the same computer.
```

### 2.2 Permiso por permiso
| Permiso | Justificación (pegar tal cual) |
|---|---|
| `tabs` | Lists the user's open tabs (title and URL) so Aura can answer which tabs are open and switch to, open, reload or close the tab the user names. |
| `scripting` | Injects the extension's own bundled content script into tabs that were already open when the extension was installed or updated. Only for 6 seconds after an action the user asked for, a bundled function (no remote code) wraps the page's alert/confirm/prompt/window.open, so a dialog that action triggers is answered as the user said and a blocked pop-up opens as a tab. When the user asks Aura to sign in or pay with an account or card saved in Aura's own vault, a bundled function runs in every frame of that tab (payment forms usually sit in an iframe of the payment provider): first it reports only which kinds of fields exist (user, password, card number, expiry, CVV, name), never their values; then, after the user's approval in Aura, it types the values into those fields, only if the tab and the frame are still on the same site over HTTPS. The values are never read back, stored or sent anywhere else. |
| `nativeMessaging` | The only channel between the extension and the Aura desktop app on the same computer (native host com.aura.browser): commands come from the app and results go back to it. Nothing is sent anywhere else. |
| `alarms` | A 30-second alarm reconnects to the Aura app when it starts after the browser (the background service worker cannot keep a timer alive). |
| `downloads` | Downloads a file the user asks for (image, PDF, document) into the browser's default downloads folder, using the user's own session, and confirms when it finished so Aura can report it. |
| `webRequest` | Read-only: notes the URL, type and size of completed responses in the user's tabs, so that when the user asks to save a video, PDF or document the page loaded, Aura can find its address. It never blocks, redirects or changes a request. |
| `search` | Runs a web search the user asks for with the browser's default search engine. |
| Host permission `<all_urls>` y content script en `<all_urls>` | The user can ask Aura about any site they visit, so the content script must be able to read and act on whichever page is in front of them (read text, tables and form fields, click, type, fill in forms). Page data only goes to the Aura app on the same computer. |

### 2.3 Código remoto
**No, I am not using remote code.** Todo el JavaScript va en el paquete: no hay `eval`, `new Function`, scripts
externos ni WebAssembly. La función que se ejecuta en el mundo MAIN de la página (`hookPage`) y la que la bóveda
ejecuta en los marcos de la página (`vaultPage`, mundo aislado) también van en el paquete.

### 2.4 Lo que el revisor verá
Avisos de revisión a fondo por `<all_urls>`, `webRequest` y `scripting`: es normal y alarga la revisión (Chrome: de
unos días a unas semanas; Edge: hasta 7 días laborables).

### 2.5 Instrucciones para el revisor (Chrome «Test instructions», Edge «Notes for certification», AMO «Notes for Reviewers»)
```
This extension is the browser side of Aura, a Spanish-speaking desktop voice assistant (Windows/Linux) by BizzGrowth.
It does nothing on its own: it connects through native messaging (host "com.aura.browser") to the Aura desktop app.

To test:
1. Install Aura on Windows: https://github.com/Bizzgrowth/Aura (README: run aura\install.ps1). The installer
   registers the native messaging host for Chrome, Edge and Firefox (HKCU only, no admin rights).
2. Install this extension and start Aura. The toolbar icon turns blue and its popup says "Conectada a Aura"
   ("connected to Aura"); while Aura is closed it is grey ("Aura no está abierta").
3. Ask Aura (voice, or type in its panel): "¿qué pestañas tengo abiertas?" (which tabs are open), "lee esta página"
   (read this page), "rellena el formulario con mi nombre" (fill in the form). It uses this extension for each.
No account or payment is needed to test the browser actions. Aura needs an AI provider key of the user's own
(DeepSeek or Gemini) to understand requests.
Source code: https://github.com/Bizzgrowth/Aura (folder aura/browser_ext; not minified, no build step except
aura/browser_build.py, which only copies files and writes the manifest per browser).
```

## 3. Privacidad

### 3.1 Chrome Web Store (pestaña Privacy → Data usage)
Marca lo que la extensión maneja y pasa a la app Aura. Para Chrome, enviar datos a un programa nativo también cuenta
como usar datos del usuario, aunque no salgan del equipo:
- [x] **Website content**: texto, tablas, enlaces y campos de la página que el usuario pide leer o rellenar.
- [x] **Web history**: título y URL de las pestañas abiertas.
- [x] **User activity**: «network monitoring». Lista de solo lectura de las respuestas multimedia y documentos que
  cargó la pestaña (`webRequest`).
- [x] **Authentication information** y [x] **Financial and payment information**: desde la versión 1.3.2, cuando el
  usuario pide entrar o pagar con una cuenta o tarjeta de la bóveda de Aura, la extensión recibe esos valores de la app
  y los escribe en el formulario de la página (también en el iframe del proveedor de pago). No los lee de las páginas
  (leer devuelve `=(oculto)` en contraseñas, códigos y tarjetas), no los guarda ni los envía a ningún otro sitio.
- [ ] Todo lo demás (Personally identifiable information, Health, Personal communications, Location). No se recoge
  como dato propio: si aparece, es solo como parte del contenido de una página que el usuario pidió leer.
- **No** marques «I do not collect any user data», la casilla nueva de diciembre de 2026: sería falso.
- Certificaciones: marca las tres (no vender ni transferir datos fuera de los usos permitidos, no usarlos para nada
  ajeno al propósito único, no usarlos para crédito o préstamos).
- Privacy policy URL: `https://bizzgrowth.github.io/Aura/privacidad.html`. Desde el 16/12/2026 Chrome la exige en
  todo envío nuevo y en cada actualización.

### 3.2 Edge Add-ons (pestaña Privacy)
Las mismas respuestas que en Chrome: propósito único, justificación de cada permiso, «no remote code», los mismos datos y
la misma URL de privacidad. Edge exige la URL porque la extensión maneja datos personales.

### 3.3 Firefox (AMO)
- El manifiesto declara `data_collection_permissions.required = ["websiteContent", "browsingActivity"]`. La política
  de AMO cuenta como transmisión todo lo que sale del complemento, también lo que va a una app nativa: «If the add-on
  uses native messaging, the Add-on Policies ... apply to any data sent to the native application as well». Por eso
  declarar `"none"` sería falso. Firefox lo muestra al instalar y no hace falta preguntar nada más.
- La bóveda (1.3.2) no añade categorías: las cuentas y tarjetas van de la app a la extensión y de ahí al formulario
  que el usuario pidió rellenar, como un gestor de contraseñas; la extensión no las transmite a la app ni a terceros.
  Si el revisor de AMO lo ve de otra forma, añade `authenticationInfo` y `financialAndPaymentInfo` a `required` en
  `browser_build.py` (y en `aura/tests/test_extension_tiendas.py`).
- En «Describe Add-on», marca **This add-on has a Privacy Policy** y pega el texto de §3.4 (AMO quiere el texto, no
  solo el enlace).
- La pregunta «requires payment, non-free services or software, or additional hardware»: márcala solo si la app Aura
  es de pago. Que haga falta la app ya se dice en la descripción.

### 3.4 Texto de privacidad de la extensión
Pégalo en AMO y añádelo como sección «Extensión del navegador» en `docs/privacidad.html`.
```
Extensión del navegador «Aura navegador»
La extensión solo se comunica con la app Aura instalada en tu equipo, por la mensajería nativa del navegador. Cuando
le pides algo a Aura sobre una página, la extensión le pasa a la app lo necesario: el título y la dirección de tus
pestañas, el texto, las tablas, los enlaces y los campos de la página (nunca el valor de una contraseña, un código o
una tarjeta) y la lista de archivos multimedia o documentos que cargó la pestaña. Si le pides entrar o pagar con una
cuenta o tarjeta guardada en la bóveda de Aura, la extensión la escribe en el formulario de esa página, también dentro
del marco del proveedor de pago, solo si la pestaña sigue en ese sitio; no la guarda ni la devuelve. La app lo usa solo para cumplir tu pedido y, para entenderlo,
envía el contexto necesario al proveedor de IA que tú eliges, igual que con el resto de la pantalla (ver arriba). La
extensión no envía nada a BizzGrowth ni a terceros por su cuenta, no tiene anuncios ni analíticas, no guarda historial
y no carga código remoto. Al desinstalarla no queda nada suyo en el navegador.

Browser extension "Aura browser bridge"
The extension only talks to the Aura app installed on your computer, through the browser's native messaging. When you
ask Aura about a page, the extension hands the app what it needs: your tabs' titles and addresses, the page's text,
tables, links and form fields (never the value of a password, a one-time code or a card) and the list of media and
document files the tab loaded. If you ask Aura to sign in or pay with an account or card saved in Aura's vault, the
extension types it into that page's form, also inside the payment provider's frame, only while the tab is still on
that site; it does not keep it or send it back.
The app uses it only to do what you asked and, to understand your request, sends the context it needs to the AI
provider you choose, as with the rest of the screen (see above). The extension sends nothing to BizzGrowth or to third
parties on its own, has no ads or analytics, keeps no history and loads no remote code. Uninstalling it leaves nothing
of it in the browser.
```

## 4. Imágenes (`docs/tiendas/imagenes/`)

| Archivo | Chrome | Edge | AMO |
|---|---|---|---|
| `captura-1-es.png` / `captura-1-en.png` (1280×800) | captura 1 (hace falta al menos 1, hasta 5) | captura 1 (hasta 6) | captura 1 |
| `captura-2.png` (1280×800, rellenar un formulario) | captura 2 | captura 2 | captura 2 |
| `captura-3.png` (1280×800, aprobar antes de enviar) | captura 3 | captura 3 | captura 3 |
| `mosaico-440x280-es.png` / `-en` | Small promo tile (opcional) | Small promotional tile (opcional) | no |
| `marquesina-1400x560-es.png` / `-en` | Marquee promo tile (opcional) | Large promotional tile (opcional) | no |
| `logo-300.png` (300×300, fondo transparente) | no (el icono de 128 sale del paquete) | **Extension logo (obligatorio)** | no |

Las capturas 2 y 3 vienen de `docs/aura/` y tienen el texto en español; valen para los dos idiomas. La 1 tiene versión
en cada idioma, pero el panel de la extensión sale en español en las dos porque la interfaz real solo está en español.
Las fuentes HTML están en `fuentes/`.

## 5. Chrome Web Store

**Cuenta (una vez):** https://chrome.google.com/webstore/devconsole con la cuenta de Google de BizzGrowth
1. Acepta el acuerdo de desarrollador y paga la **cuota única de registro (5 USD)**. La cuenta no se puede cambiar
   después: usa la de la empresa.
2. **Account**: nombre del publicador «BizzGrowth», correo de contacto y verifícalo (es obligatorio).
3. Declara si eres **Trader** (empresa: BizzGrowth vende o comercia; sus datos se muestran en la ficha, y las personas
   físicas necesitan un teléfono con SMS) o **Non-trader**.
4. La cuenta de Google necesita **verificación en dos pasos** activada antes de publicar.

**Subir (clic a clic):**
1. **Add new item** → **Choose file** → `dist/extension/aura-navegador-chrome-1.3.2.zip` → **Upload**.
2. Copia el **ID** del elemento (32 letras: está en la URL del panel y en la pestaña Package) a `STORE_IDS` (§0.3).
3. **Store listing**: descripción (§1), categoría Tools, idioma Español. Para la ficha en inglés, cambia el idioma
   arriba (sale porque el paquete trae `_locales/en`) y pega el texto en inglés. Capturas, mosaico y marquesina de §4;
   Homepage URL y Support URL de §0.
4. **Privacy**: propósito único (§2.1), cada permiso (§2.2), remote code «No» (§2.3), Data usage y certificaciones (§3.1),
   Privacy policy URL.
5. **Distribution**: Public; regiones: All regions.
6. **Test instructions**: el texto de §2.5.
7. **Submit for review** → confirmar (deja marcada la publicación automática al aprobarse, o desmárcala y publica a mano
   en los 30 días siguientes).

## 6. Microsoft Edge Add-ons

**Cuenta (una vez, gratis):** https://partner.microsoft.com/dashboard/microsoftedge/public/login?ref=dd
1. Entra con una cuenta **personal** de Microsoft (MSA) o de GitHub; las cuentas de trabajo o escuela no valen.
2. Tipo de cuenta **Company** (BizzGrowth): pide un aprobador de la empresa y documentos, y tarda de días a semanas.
   **Individual** se aprueba al momento. El tipo no se puede cambiar después. Nombre del publicador: 50 caracteres como
   mucho.

**Subir (clic a clic):**
1. **Overview** → **Create new extension** → sube `dist/extension/aura-navegador-edge-1.3.2.zip` → **Continue**.
2. Copia el **Extension ID** (Overview de la extensión) a `STORE_IDS` (§0.3). Si aún no aparece, aparece al publicarse:
   entonces publica antes una versión de Aura con ese ID.
3. **Availability**: Public; Markets: todos.
4. **Properties**: categoría (§1), Privacy policy URL, Website URL, Support contact (§0), Mature content: No.
5. **Privacy**: las mismas respuestas que en Chrome (§2.1–2.3, §3.2).
6. **Store listings** → Español y English: descripción (§1), logo `logo-300.png`, mosaicos, capturas y términos de
   búsqueda. La descripción corta sale del manifiesto.
7. **Publish** → **Notes for certification**: el texto de §2.5 → **Publish**.

## 7. Firefox Add-ons (AMO)

**Cuenta (una vez, gratis):** https://addons.mozilla.org/developers/ → inicia sesión o crea una cuenta de Mozilla y
activa la verificación en dos pasos (obligatoria para enviar desde la web). Acepta el Distribution Agreement nuevo
(1/12/2026).

**Subir (clic a clic):**
1. **Submit a New Add-on** → **On this site** (ficha pública; «On your own» solo firma y no publica) → **Continue**.
2. Sube `dist/extension/aura-navegador-firefox-1.3.2.zip`. El validador debe dar 0 errores, igual que aquí.
3. Plataformas: **Firefox** (desmarca Android: no tiene mensajería nativa).
4. «Do you use any of the following: code generators, minifiers, ...?» → **No** (no hace falta enviar el código fuente).
5. **Describe Add-on**: nombre, resumen y descripción (§1), categorías Tabs y Other, Support email o website (§0),
   licencia **All Rights Reserved**, **This add-on has a Privacy Policy** con el texto de §3.4, Notes for Reviewers
   (§2.2 + §2.5) → **Submit Version**.
6. Cuando esté aprobada: **Edit Product Page** → capturas (§4) e icono (sale del paquete).

Tras la aprobación, Firefox la instala de forma permanente desde la tienda, y el host nativo ya la acepta (id fijo
`aura-bridge@bizzgrowth`). El README de `aura/browser_ext/` explica la vía «On your own» (firmar sin publicar).

## 8. Versiones siguientes

1. Sube la versión en `aura/browser_ext/manifest.json` (`1.3.x` para arreglos). Aura recarga sola la copia sin empaquetar
   si es más vieja que la del disco. A una copia de una tienda se lo pide una sola vez por navegador y versión, porque
   vuelve con la misma versión: las tiendas la actualizan solas cuando aprueban la nueva.
2. `python3 aura/browser_build.py --tiendas`, `npx web-ext lint --source-dir dist/extension/firefox` y
   `python3 aura/tests/test_extension_tiendas.py` (comprueba los zips sin abrir ningún navegador).
3. Chrome: el elemento → **Package** → **Upload new package** → **Submit for review**. Edge: la extensión → **Update**
   → Packages → **Publish**. AMO: **Upload New Version**.
4. Si añades un permiso, añade su justificación en §2.2 y en cada tienda. Los usuarios tendrán que aceptarlo.

## Fuentes (consultadas el 20/12/2026)
- Chrome: [publicar](https://developer.chrome.com/docs/webstore/publish) ·
  [ficha](https://developer.chrome.com/docs/webstore/cws-dashboard-listing) ·
  [privacidad](https://developer.chrome.com/docs/webstore/cws-dashboard-privacy) ·
  [datos de usuario (FAQ)](https://developer.chrome.com/docs/webstore/program-policies/user-data-faq) ·
  [funcionalidad mínima](https://developer.chrome.com/docs/webstore/program-policies/minimum-functionality) ·
  [cuenta](https://developer.chrome.com/docs/webstore/set-up-account) ·
  [trader](https://developer.chrome.com/docs/webstore/program-policies/trader-verification-faq) ·
  [novedades dic. 2026](https://developer.chrome.com/blog/cws-updates-dec-2026) ·
  [`key`](https://developer.chrome.com/docs/extensions/reference/manifest/key)
- Edge: [cuenta](https://learn.microsoft.com/microsoft-edge/extensions/publish/create-dev-account) ·
  [publicar](https://learn.microsoft.com/microsoft-edge/extensions/publish/publish-extension) ·
  [políticas](https://learn.microsoft.com/legal/microsoft-edge/extensions/developer-policies)
- Firefox: [enviar](https://extensionworkshop.com/documentation/publish/submitting-an-add-on/) ·
  [consentimiento de datos](https://extensionworkshop.com/documentation/develop/firefox-builtin-data-consent/) ·
  [políticas](https://extensionworkshop.com/documentation/publish/add-on-policies/) ·
  [código fuente](https://extensionworkshop.com/documentation/publish/source-code-submission/) ·
  [categorías](https://mozilla.github.io/addons-server/topics/api/categories.html)
