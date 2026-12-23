# Catálogo de conectores de Artemis

Artemis usa los servicios en línea por su API, no por el navegador. Cada uno se conecta en 1–3 clics desde
**Ajustes → Conectores** (o diciéndole «conecta mi Notion»). Todo queda en el equipo del usuario: BizzGrowth no tiene
ni necesita servidores. Datos de cada servicio (URL, permisos, acciones): `catalogo.json`. Investigado y comprobado
con sondas sin cuenta el 20/12/2026 (fuentes en `catalogo.json`, campo `fuente`).

## Vías, de mejor a peor
1. **MCP remoto oficial con OAuth 2.1 y registro dinámico**: Artemis se registra sola y el usuario solo aprueba.
   BizzGrowth no hace nada. 2 clics: *Conectar* → *Permitir*.
2. **API oficial con OAuth (PKCE o código de dispositivo)**: BizzGrowth registra una app una vez (sin secreto en el
   repo). 2–3 clics: *Conectar* → elegir cuenta → *Permitir* (GitHub: pegar el código, ya copiado, y *Autorizar*).
3. **Clave personal**: Artemis abre la página donde se crea; el usuario la crea y la pega. 3 clics. Nunca por voz.
4. **Local**: Obsidian es una carpeta de Markdown; Artemis encuentra sola las bóvedas. 1 clic.

Estados: *implementado* = el código y sus pruebas con servidores falsos pasan en Windows y Linux; *pendiente de cuenta
real* = falta probarlo con una cuenta de verdad (nadie ha iniciado sesión con cuentas del propietario); *pendiente* =
falta algo de BizzGrowth o del proveedor (columna 4).

| Servicio | Vía | Clics | Qué hace BizzGrowth una vez | Qué puede Artemis | Estado |
|---|---|---|---|---|---|
| Gmail | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | buscar, contar (sin leer exacto), leer, borrador, enviar, responder, papelera, marcar leído | implementado; pendiente de cuenta real |
| Google Calendar | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | próximos eventos, crear (con invitados los avisa), borrar | implementado; pendiente de cuenta real |
| Google Drive | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | buscar, leer texto (Docs/Sheets/txt), descargar | implementado; pendiente de cuenta real |
| Google Docs | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | leer un documento, crear documentos | implementado; pendiente de cuenta real |
| Google Sheets | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | leer celdas, añadir filas | implementado; pendiente de cuenta real |
| Google Contactos | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | buscar contactos (correo, teléfono) | implementado; pendiente de cuenta real |
| Google Tasks | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | listas, tareas, crear, completar | implementado; pendiente de cuenta real |
| Google Keep | — | — | Nada que hacer: no hay vía oficial para cuentas personales. | Su API es solo para administradores de Google Workspace (delegación de dominio) y los MCP oficiales de Workspace no incluyen Keep ([fuente](https://developers.google.com/workspace/keep/api/guides), [MCP de Workspace](https://developers.google.com/workspace/tools-safety)). | pendiente |
| Outlook (correo) | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | buscar, leer, borrador, enviar, responder, papelera | implementado; pendiente de cuenta real |
| Outlook Calendario | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | próximos eventos, crear | implementado; pendiente de cuenta real |
| OneDrive | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | buscar, leer texto, descargar | implementado; pendiente de cuenta real |
| Microsoft To Do | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | listas, tareas, crear, completar | implementado; pendiente de cuenta real |
| OneNote | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | buscar páginas, leer, crear | implementado; pendiente de cuenta real |
| Microsoft Teams | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | chats, leer, escribir en un chat | implementado; pendiente de cuenta real |
| Azure | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | suscripciones y recursos (solo lectura) | implementado; pendiente de cuenta real |
| GitHub | API + OAuth (código de dispositivo) | 3 | Una OAuth App con «Device Flow» activado (solo client_id). Mientras tanto: token personal (3 clics). | repos, issues, PRs, leer con comentarios, crear issue, comentar, notificaciones | implementado; pendiente de cuenta real |
| Render | API + clave personal | 3 | Nada. (Render solo da OAuth a Claude Code, Codex y Cursor.) | servicios, despliegues, lanzar un despliegue | implementado; pendiente de cuenta real |
| Vercel | API + clave personal | 3 | Nada para la clave. Para OAuth sin clave: publicar el documento de cliente (CIMD) de Artemis; Vercel lo admite sin revisión. | proyectos, despliegues | implementado; pendiente de cuenta real |
| Notion | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | buscar, leer y crear páginas y bases de datos | implementado; pendiente de cuenta real |
| Linear | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | issues, proyectos, comentarios | implementado; pendiente de cuenta real |
| Jira y Confluence | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | Jira (issues) y Confluence (páginas) | implementado; pendiente de cuenta real |
| Trello | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | tableros, listas, tarjetas | implementado; pendiente de cuenta real |
| Asana | API + clave personal | 4 | Nada. (Su MCP no tiene registro dinámico y su OAuth solo acepta clientes con secreto: comprobado en sus metadatos.) | tus tareas, buscar, leer con comentarios, proyectos, crear, completar, comentar | implementado; pendiente de cuenta real |
| Todoist | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | tareas y proyectos | implementado; pendiente de cuenta real |
| ClickUp | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | tareas, listas, documentos | implementado; pendiente de cuenta real |
| Airtable | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | bases, tablas, registros | implementado; pendiente de cuenta real |
| monday.com | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | tableros, elementos, actualizaciones | implementado; pendiente de cuenta real |
| Miro | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | leer y crear en pizarras | implementado; pendiente de cuenta real |
| Lucid | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | buscar y crear diagramas | implementado; pendiente de cuenta real |
| Canva | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | buscar y crear diseños | implementado; pendiente de cuenta real |
| Figma | API + clave personal | 6 | Nada para la clave. Para su MCP (2 clics): apuntar a «Artemis» en la [lista de espera](https://form.asana.com/?k=kBG-ejRQTdY8x_H6a4vM3Q&d=10497086658021) de su catálogo MCP. | leer archivos (páginas, marcos), comentarios, comentar, exportar imágenes, proyectos y archivos | implementado; pendiente de cuenta real |
| Typeform | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | formularios y respuestas | implementado; pendiente de cuenta real |
| HubSpot | API + clave de servicio | ~10 | Nada: su MCP pide un «MCP connector» con secreto en cada cuenta y sus apps públicas canjean con secreto. La clave solo la crea un superadministrador o quien tenga herramientas de desarrollo. | buscar contactos, empresas y negocios, leer, crear contactos, notas | implementado; pendiente de cuenta real |
| Intercom | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | conversaciones y contactos | implementado; pendiente de cuenta real |
| Stripe | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | clientes, pagos, facturas, reembolsos (lo que cobra pasa siempre por tu aprobación) | implementado; pendiente de cuenta real |
| PayPal | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | facturas, pedidos, transacciones | implementado; pendiente de cuenta real |
| Shopify | MCP remoto (CIMD, sin registro) | 2 | CIMD de Artemis ya publicado (ver abajo). Su MCP está en acceso anticipado y hoy responde `unauthorized_client` a Artemis: pedir acceso de socio. | datos de tu tienda (pedidos, productos, clientes) por GraphQL de administración, temas | implementado (MCP + CIMD publicado); pendiente del acceso de socio y de cuenta real |
| Hostinger | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | dominios, DNS, VPS, hosting | implementado; pendiente de cuenta real |
| Supabase | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | proyectos, tablas, SQL, funciones | implementado; pendiente de cuenta real |
| Cloudflare | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | toda la API de Cloudflare (DNS, Workers…) | implementado; pendiente de cuenta real |
| Netlify | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | sitios y despliegues | implementado; pendiente de cuenta real |
| Sentry | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | errores, issues, proyectos | implementado; pendiente de cuenta real |
| Slack | — | — | App de Slack «Artemis» con PKCE publicada en el Slack Marketplace (revisión de Slack); además, que nucleo admita un client_id fijo en un MCP. | Su MCP (https://mcp.slack.com/mcp) no tiene registro dinámico y solo admite apps del Marketplace o internas del espacio. | pendiente |
| WhatsApp Business | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | configurar y enviar mensajes (ventana de 24 h o plantillas) | implementado; pendiente de cuenta real |
| Zoom | — | — | App «General» con cliente público (PKCE, sin secreto) y App Review de Zoom; además, que nucleo admita un client_id fijo en un MCP. | Su MCP solo admite clientes registrados a mano (sin registro dinámico ni CIMD). | pendiente |
| Dropbox | MCP remoto (registro dinámico) | 2 | Nada: Artemis se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | buscar y leer archivos | implementado; pendiente de cuenta real |
| Box | — | — | Nada viable sin repartir un secreto. | Su MCP necesita una integración creada por un administrador de Box con secreto, su OAuth solo acepta clientes con secreto y los tokens de desarrollador duran 60 min. | pendiente |
| Spotify | API + OAuth (PKCE) | 2 | La app de Spotify de BizzGrowth (sin secreto) y el nivel Business (empresa registrada + KYB). Hasta entonces: el dueño con Premium y 5 usuarios. | qué suena, buscar, reproducir, pausar, siguiente/anterior, tus listas (controlar necesita Premium) | implementado; pendiente de la app de BizzGrowth y de cuenta real |
| Obsidian | local | 1 | Nada: es una carpeta de Markdown en tu equipo. | buscar, leer, crear notas, añadir al final | implementado y probado (carpeta local) |

## Lo que debe hacer BizzGrowth con sus cuentas

**Google (Gmail, Calendar, Drive, Docs, Sheets, Contactos, Tasks): una sola app.** Gratis salvo la evaluación CASA.
1. https://console.cloud.google.com → proyecto nuevo «Artemis». *APIs y servicios → Biblioteca*: activar Gmail, Calendar,
   Drive, Docs, Sheets, People y Tasks.
2. *Google Auth Platform → Branding*: nombre «Artemis», correo de soporte, logo `docs/aura/icono.png` (256×256),
   página de inicio `https://bizzgrowth.github.io/Aura/`, política de privacidad
   `https://bizzgrowth.github.io/Aura/privacidad.html` (texto abajo, con la frase de Uso Limitado), términos
   `https://bizzgrowth.github.io/Aura/terminos.html`; dominio autorizado `bizzgrowth.github.io`. Las páginas son
   `docs/` de la rama `main` publicada con GitHub Pages (sin Actions propias; `docs/.nojekyll`). Verificar el dominio
   en Search Console: propiedad de prefijo de URL `https://bizzgrowth.github.io/Aura/` con el archivo HTML que da
   Google dentro de `docs/`; si Google pide la raíz `https://bizzgrowth.github.io/`, crear el repo
   `Bizzgrowth/bizzgrowth.github.io` solo con ese archivo (o pasar a `bizzgrowth.co` cuando la web sea prioridad).
3. *Audience*: External. Mientras está en «Testing» añade tus cuentas como usuarios de prueba (máx. 100): ya puedes
   conectar todo (el permiso caduca cada 7 días; Artemis pide reconectar).
4. *Clients → Create client → Desktop app*. Copia el **client_id** en `catalogo.json` → `proveedores.google.client_id`
   (es público). Si al probar con tu cuenta el canje pide el «client secret» de escritorio (Google dice que en apps de
   escritorio no es confidencial), va en `conectores_clientes.json` de la carpeta de configuración de Artemis (lo escribe
   el instalador), nunca en el repo.
5. *Data Access*: scopes `openid`, `email`, `calendar.events`, `documents`, `drive.file`, `spreadsheets`,
   `contacts.readonly`, `tasks` (sensibles) y `gmail.modify`, `drive.readonly` (restringidos).
6. *Verification*: los sensibles piden vídeo de demostración y una frase por scope (hasta ~10 días, gratis). Los
   restringidos (leer Gmail, Drive completo) piden además la verificación restringida y la evaluación de seguridad
   CASA anual de un laboratorio autorizado (Google cita 500–4.500 USD/año). **Bloqueo real**: Google la exige si los
   datos restringidos se «almacenan o transmiten a servidores», y Artemis transmite el texto del correo al modelo de IA
   que el usuario elige ([fuente](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)).
   **Solución**: publicar ya con los scopes sensibles (Calendar, Docs, Sheets, Contactos, Tasks, enviar) y pasar CASA
   para Gmail/Drive; hasta entonces Gmail y Drive funcionan para los usuarios de prueba. Keep no tiene API para
   cuentas personales.
7. Google exige mostrar **antes del permiso** que el contenido va al modelo de IA elegido: Ajustes → Conectores ya lo
   dice; y la frase de Uso Limitado en la política (línea 8 abajo)
   ([fuente](https://developers.google.com/terms/api-services-user-data-policy)).

**Microsoft 365 (Outlook, Calendario, OneDrive, To Do, OneNote, Teams) y Azure: una sola app, sin secreto, gratis.**
1. https://entra.microsoft.com (cuenta de trabajo de BizzGrowth) → *App registrations → New registration*: «Artemis»,
   «Accounts in any organizational directory and personal Microsoft accounts», plataforma *Mobile and desktop
   applications* con redirect `http://localhost`.
2. *Authentication → Allow public client flows*: Sí. No crees secreto.
3. *API permissions* (delegados): `User.Read`, `offline_access`, `Mail.ReadWrite`, `Mail.Send`, `Calendars.ReadWrite`,
   `Files.Read`, `Tasks.ReadWrite`, `Notes.ReadWrite`, `Chat.ReadWrite`; y *Azure Service Management →
   user_impersonation*.
4. Copia el **Application (client) ID** en `catalogo.json` → `proveedores.microsoft.client_id`.
5. *Branding*: política de privacidad. Recomendado: **verificación de editor** (gratis, con el ID del Microsoft AI
   Cloud Partner Program) para que las empresas no bloqueen el consentimiento. En cuentas de trabajo, Teams (y a
   veces el correo) necesita que el administrador apruebe la app; las cuentas personales no
   ([fuente](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/manage-app-consent-policies)).
   Microsoft pide permiso expreso del usuario para que una IA lea el correo: es el «Permitir» del propio
   consentimiento más la frase de Ajustes ([fuente](https://learn.microsoft.com/en-us/legal/microsoft-apis/terms-of-use)).

**GitHub: una OAuth App, gratis, sin secreto.** Organización BizzGrowth → *Settings → Developer settings → OAuth
Apps → New*: «Artemis», homepage `https://bizzgrowth.com`, callback `http://127.0.0.1/callback`, marcar **Enable
Device Flow**. Copia el **client_id** en `proveedores.github.client_id`. Hasta entonces cada usuario conecta GitHub
con un token personal (3 clics).

**Documento de cliente de Artemis (CIMD), publicado (20/12).** `docs/cliente.json` se sirve en
`https://bizzgrowth.github.io/Aura/cliente.json` (GitHub Pages, `application/json`; su `client_id` es su propia URL)
y esa URL está en `catalogo.json` → `cimd_url`. Si cambia de sitio, cambia a la vez su `client_id` y `cimd_url`
(los permisos ya dados quedan atados al viejo). Los MCP que lo admiten (Vercel, Shopify, ClickUp, Notion, Linear, Lucid…) aceptan
entonces a Artemis sin registro (Vercel podría pasar de clave a su MCP con 2 clics: su entrada a `"via": "mcp",
"auth": "cimd", "url": "https://mcp.vercel.com"`). Pendiente de probar con cuenta real que acepten el
puerto variable de 127.0.0.1.

**Spotify: una app, gratis, sin secreto.** https://developer.spotify.com/dashboard → *Create app*: «Artemis», API *Web API*,
redirect `http://127.0.0.1:8000/callback` (Spotify exige un puerto al registrarla; con PKCE acepta cualquier puerto de
127.0.0.1 con la misma ruta, que es lo que usa Artemis). Copia el **client_id** en `proveedores.spotify.client_id`. Nace en
el nivel *Personal* (el dueño, con Premium, y 5 usuarios añadidos en *User Management*); para todos, pide el nivel
*Business*: empresa registrada, verificación KYB y aprobación de la integración (desde el 12/2026 ya no exige 250 000
usuarios) ([fuente](https://developer.spotify.com/personal/documentation/web-api/concepts/access-tiers),
[cambios](https://developer.spotify.com/documentation/web-api/references/changes/december-2026),
[redirect](https://developer.spotify.com/documentation/web-api/concepts/redirect_uri)).

**Shopify: solo el CIMD (ya publicado).** Su MCP de administración `https://setup.shopify.com/mcp` anuncia
`client_id_metadata_document_supported` y clientes públicos (sin registro dinámico): con `cimd_url` publicado, 2 clics.
Está en acceso anticipado ([fuente](https://shopify.dev/docs/api/shopify-mcp)): el 20/12, con el CIMD ya publicado, su
`/oauth/authorize` responde `{"error":"unauthorized_client"}` (400) a Artemis, igual que a un client_id inexistente;
falta pedir acceso de socio en su [formulario](https://docs.google.com/forms/d/e/1FAIpQLSd58sbAYWnZPtTIXY0xwmq13Gy0XVvsog22Yqt38n15YgIdvQ/viewform).
`https://mcp.shopify.com` (sin permiso) solo crea tiendas nuevas.

**Más adelante, si se quieren** (necesitan además que `nucleo` admita un `client_id` fijo en un MCP; hoy solo registro
dinámico o CIMD):
- **Slack**: https://api.slack.com/apps → *Create New App* «Artemis» → *OAuth & Permissions*: activar **PKCE** (cliente
  público, irreversible; refresh tokens de 30 días), redirect `http://127.0.0.1/callback`, solo *user scopes*
  (`search:read.public`, `channels:history`, `channels:read`, `chat:write`, `users:read`…) → *Manage Distribution* →
  distribución pública → enviar al **Slack Marketplace** (revisión, gratis): su MCP solo admite apps del Marketplace o
  internas ([fuente](https://docs.slack.dev/ai/slack-mcp-server/), [PKCE](https://docs.slack.dev/authentication/using-pkce)).
  Sin Marketplace, la API web va con distribución pública pero leer historial queda en 1 petición/min y 15 mensajes
  ([fuente](https://docs.slack.dev/changelog/2025/05/29/rate-limit-changes-for-non-marketplace-apps)).
- **Zoom**: https://marketplace.zoom.us → *Develop → Build App → General App* (user-managed) → activar el **cliente
  público** (client_id sin secreto, PKCE), redirect `http://127.0.0.1/callback`, los scopes del MCP
  (`meeting:read:search`, `meeting:write:meeting`, `cloud_recording:read:list_user_recordings`, `my_notes:read:content`…)
  y publicarla con el **App Review** de Zoom (gratis) para otras cuentas
  ([fuente](https://developers.zoom.us/docs/mcp/servers/connect-to-zoom-mcp-servers/),
  [cliente público](https://developers.zoom.us/blog/public-pkce/)). Comprobar con la app real que su MCP acepta el
  cliente público (sus metadatos aún anuncian solo clientes con secreto).
- **Figma**: apuntar a «Artemis» en la [lista de espera](https://form.asana.com/?k=kBG-ejRQTdY8x_H6a4vM3Q&d=10497086658021)
  de su catálogo MCP: su servidor tiene registro dinámico pero solo para clientes aprobados
  ([fuente](https://developers.figma.com/docs/figma-mcp-server/remote-server-installation)).
- **Asana, HubSpot, Box**: sin vía sin secreto hoy (sus servidores de autorización solo aceptan clientes
  confidenciales); Asana y HubSpot ya van con clave personal.

## Texto de privacidad (para la web y para Google/Microsoft)
> **Artemis y tus cuentas conectadas.** Artemis funciona en tu equipo. Cuando conectas un servicio (Gmail, Outlook,
> GitHub…), su permiso se guarda cifrado solo en tu equipo, en el almacén de credenciales del sistema.
> Artemis lee o cambia datos de ese servicio solo cuando tú se lo pides y solo para hacerlo.
> Para entender tu pedido y responderte, Artemis envía lo necesario al modelo de IA que tú eliges en Ajustes; a nadie más.
> BizzGrowth no tiene servidores que reciban, guarden o vean tus datos o tus permisos.
> Tus datos no se usan para entrenar modelos de IA.
> Enviar, borrar, pagar o publicar pasa por tu aprobación según el modo que elijas.
> Desconecta cuando quieras en Ajustes → Conectores: Artemis borra el permiso de tu equipo y lo retira en el servicio.
> El uso de datos de las API de Google cumple la Política de Datos de Usuario de los Servicios de API de Google,
> incluidos los requisitos de Uso Limitado.

(«No se usan para entrenar» se cumple eligiendo proveedores cuya API no entrena con lo que recibe; Google lo exige
para sus datos: [fuente](https://support.google.com/cloud/answer/13463817).)

## Cómo funciona (para quien programe)
- `oauth.py`: código de autorización + PKCE (S256) con vuelta a `127.0.0.1` (puerto aleatorio, `state`, límite de
  tiempo, página «Conectado, ya puedes cerrar esta pestaña»), código de dispositivo, renovación, revocación (RFC 7009),
  descubrimiento MCP (RFC 9728 + RFC 8414/OpenID, con el respaldo de servidores antiguos sin metadatos) y registro
  dinámico (RFC 7591, cliente público).
- `mcp.py`: cliente MCP por HTTP «streamable» (JSON o SSE, sesión `Mcp-Session-Id`, páginas de `tools/list`).
- `boveda.py`: tokens en el Administrador de credenciales de Windows (por partes si no caben) o el Secret Service de
  Linux; sin llavero, archivo cifrado solo para el usuario (0600) con la clave al lado (lo dice Ajustes).
- `nativos.py`: acciones de Google, Microsoft Graph, Azure, GitHub, Render, Vercel y Obsidian.
- `nativos_extra.py`: Asana, HubSpot y Figma (clave personal; Figma con la cabecera `X-Figma-Token`) y Spotify
  (OAuth); su tabla se une a `nativos.ACCIONES`. Campo `clave_pasos` del catálogo: los pasos que Ajustes muestra al
  pedir la clave.
- `nucleo.py`: catálogo, estado (sin secretos, `conectores.json`), conectar/desconectar, la herramienta del motor y
  la categoría de riesgo de cada acción (`tasks.classify` → «enviar», «papelera», «borrado_permanente», «dinero»,
  «credenciales», «cuenta_cambio»).
- Pruebas: `tests/test_conectores.py`, `tests/test_conectores_ajustes.py` y `tests/test_conectores_vias.py` (MCP con
  CIMD, claves de Asana/HubSpot/Figma, OAuth de Spotify; servidores falsos en 127.0.0.1).
