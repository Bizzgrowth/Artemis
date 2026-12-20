# Catálogo de conectores de Aura

Aura usa los servicios en línea por su API, no por el navegador. Cada uno se conecta en 1–3 clics desde
**Ajustes → Conectores** (o diciéndole «conecta mi Notion»). Todo queda en el equipo del usuario: BizzGrowth no tiene
ni necesita servidores. Datos de cada servicio (URL, permisos, acciones): `catalogo.json`. Investigado y comprobado
con sondas sin cuenta el 20/12/2026 (fuentes en `catalogo.json`, campo `fuente`).

## Vías, de mejor a peor
1. **MCP remoto oficial con OAuth 2.1 y registro dinámico**: Aura se registra sola y el usuario solo aprueba.
   BizzGrowth no hace nada. 2 clics: *Conectar* → *Permitir*.
2. **API oficial con OAuth (PKCE o código de dispositivo)**: BizzGrowth registra una app una vez (sin secreto en el
   repo). 2–3 clics: *Conectar* → elegir cuenta → *Permitir* (GitHub: pegar el código, ya copiado, y *Autorizar*).
3. **Clave personal**: Aura abre la página donde se crea; el usuario la crea y la pega. 3 clics. Nunca por voz.
4. **Local**: Obsidian es una carpeta de Markdown; Aura encuentra sola las bóvedas. 1 clic.

Estados: *implementado* = el código y sus pruebas con servidores falsos pasan en Windows y Linux; *pendiente de cuenta
real* = falta probarlo con una cuenta de verdad (nadie ha iniciado sesión con cuentas del propietario); *pendiente* =
falta algo de BizzGrowth o del proveedor (columna 4).

| Servicio | Vía | Clics | Qué hace BizzGrowth una vez | Qué puede Aura | Estado |
|---|---|---|---|---|---|
| Gmail | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | buscar, leer, borrador, enviar, responder, papelera, marcar leído | implementado; pendiente de cuenta real |
| Google Calendar | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | próximos eventos, crear (con invitados los avisa), borrar | implementado; pendiente de cuenta real |
| Google Drive | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | buscar, leer texto (Docs/Sheets/txt), descargar | implementado; pendiente de cuenta real |
| Google Docs | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | leer un documento, crear documentos | implementado; pendiente de cuenta real |
| Google Sheets | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | leer celdas, añadir filas | implementado; pendiente de cuenta real |
| Google Contactos | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | buscar contactos (correo, teléfono) | implementado; pendiente de cuenta real |
| Google Tasks | API + OAuth | 2 | La app de Google de BizzGrowth (una sola para todos los servicios de Google). | listas, tareas, crear, completar | implementado; pendiente de cuenta real |
| Google Keep | — | — | Nada que hacer: no hay vía para cuentas personales. | Google no ofrece la API de Keep a cuentas personales (solo a empresas de Workspace con delegación de dominio). | pendiente |
| Outlook (correo) | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | buscar, leer, borrador, enviar, responder, papelera | implementado; pendiente de cuenta real |
| Outlook Calendario | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | próximos eventos, crear | implementado; pendiente de cuenta real |
| OneDrive | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | buscar, leer texto, descargar | implementado; pendiente de cuenta real |
| Microsoft To Do | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | listas, tareas, crear, completar | implementado; pendiente de cuenta real |
| OneNote | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | buscar páginas, leer, crear | implementado; pendiente de cuenta real |
| Microsoft Teams | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | chats, leer, escribir en un chat | implementado; pendiente de cuenta real |
| Azure | API + OAuth | 2 | La app de Microsoft Entra de BizzGrowth (una para todo Microsoft 365). | suscripciones y recursos (solo lectura) | implementado; pendiente de cuenta real |
| GitHub | API + OAuth (código de dispositivo) | 3 | Una OAuth App con «Device Flow» activado (solo client_id). Mientras tanto: token personal (3 clics). | repos, issues, PRs, leer con comentarios, crear issue, comentar, notificaciones | implementado; pendiente de cuenta real |
| Render | API + clave personal | 3 | Nada. (Render solo da OAuth a Claude Code, Codex y Cursor.) | servicios, despliegues, lanzar un despliegue | implementado; pendiente de cuenta real |
| Vercel | API + clave personal | 3 | Nada para la clave. Para OAuth sin clave: publicar el documento de cliente (CIMD) de Aura; Vercel lo admite sin revisión. | proyectos, despliegues | implementado; pendiente de cuenta real |
| Notion | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | buscar, leer y crear páginas y bases de datos | implementado; pendiente de cuenta real |
| Linear | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | issues, proyectos, comentarios | implementado; pendiente de cuenta real |
| Jira y Confluence | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | Jira (issues) y Confluence (páginas) | implementado; pendiente de cuenta real |
| Trello | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | tableros, listas, tarjetas | implementado; pendiente de cuenta real |
| Asana | — | — | Registrar una «MCP app» en el developer console de Asana con redirect http://127.0.0.1/callback (y su client_id en el catálogo). | Su MCP (https://mcp.asana.com/v2/mcp) exige una app registrada; sin registro dinámico. | pendiente |
| Todoist | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | tareas y proyectos | implementado; pendiente de cuenta real |
| ClickUp | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | tareas, listas, documentos | implementado; pendiente de cuenta real |
| Airtable | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | bases, tablas, registros | implementado; pendiente de cuenta real |
| monday.com | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | tableros, elementos, actualizaciones | implementado; pendiente de cuenta real |
| Miro | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | leer y crear en pizarras | implementado; pendiente de cuenta real |
| Lucid | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | buscar y crear diagramas | implementado; pendiente de cuenta real |
| Canva | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | buscar y crear diseños | implementado; pendiente de cuenta real |
| Figma | — | — | Solicitar entrar en el catálogo MCP de Figma con «Aura». | Su MCP (https://mcp.figma.com/mcp) solo acepta clientes aprobados por Figma. | pendiente |
| Typeform | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | formularios y respuestas | implementado; pendiente de cuenta real |
| HubSpot | — | — | Ninguna vía de 1–3 clics hoy; revisar cuando HubSpot abra el registro. | Su MCP (https://mcp.hubspot.com) exige que cada cuenta cree una «MCP Auth App»; sin registro dinámico. | pendiente |
| Intercom | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | conversaciones y contactos | implementado; pendiente de cuenta real |
| Stripe | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | clientes, pagos, facturas, reembolsos (lo que cobra pasa siempre por tu aprobación) | implementado; pendiente de cuenta real |
| PayPal | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | facturas, pedidos, transacciones | implementado; pendiente de cuenta real |
| Shopify | — | — | Nada por ahora. | Cada tienda tiene su propio MCP y no hay uno de administración para clientes externos. | pendiente |
| Hostinger | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | dominios, DNS, VPS, hosting | implementado; pendiente de cuenta real |
| Supabase | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | proyectos, tablas, SQL, funciones | implementado; pendiente de cuenta real |
| Cloudflare | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | toda la API de Cloudflare (DNS, Workers…) | implementado; pendiente de cuenta real |
| Netlify | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | sitios y despliegues | implementado; pendiente de cuenta real |
| Sentry | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | errores, issues, proyectos | implementado; pendiente de cuenta real |
| Slack | — | — | Crear la app de Slack «Aura» con PKCE y publicarla en el Slack Marketplace (revisión de Slack). | Su MCP (https://mcp.slack.com/mcp) solo admite apps publicadas en su Marketplace o internas del espacio. | pendiente |
| WhatsApp Business | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | configurar y enviar mensajes (ventana de 24 h o plantillas) | implementado; pendiente de cuenta real |
| Zoom | — | — | Crear una app «General» con «Public Client OAuth» (PKCE, sin secreto) y pasar el App Review de Zoom. | Su MCP pide una app del Zoom Marketplace y pasar la revisión de Zoom. | pendiente |
| Dropbox | MCP remoto (registro dinámico) | 2 | Nada: Aura se registra sola en su servidor MCP (registro dinámico) y el usuario solo aprueba. | buscar y leer archivos | implementado; pendiente de cuenta real |
| Box | — | — | Nada que BizzGrowth pueda hacer por el usuario. | Su MCP necesita que un administrador de Box cree credenciales. | pendiente |
| Spotify | — | — | Nada por ahora (Aura ya controla la música del equipo sin conector). | Sin MCP oficial; su API limita las apps no empresariales a 5 usuarios. | pendiente |
| Obsidian | local | 1 | Nada: es una carpeta de Markdown en tu equipo. | buscar, leer, crear notas, añadir al final | implementado y probado (carpeta local) |

## Lo que debe hacer Jonathan con las cuentas de BizzGrowth

**Google (Gmail, Calendar, Drive, Docs, Sheets, Contactos, Tasks): una sola app.** Gratis salvo la evaluación CASA.
1. https://console.cloud.google.com → proyecto nuevo «Aura». *APIs y servicios → Biblioteca*: activar Gmail, Calendar,
   Drive, Docs, Sheets, People y Tasks.
2. *Google Auth Platform → Branding*: nombre «Aura», correo de soporte, logo, página de inicio y política de
   privacidad en `bizzgrowth.com` (texto abajo); dominio verificado en Search Console.
3. *Audience*: External. Mientras está en «Testing» añade tus cuentas como usuarios de prueba (máx. 100): ya puedes
   conectar todo (el permiso caduca cada 7 días; Aura pide reconectar).
4. *Clients → Create client → Desktop app*. Copia el **client_id** en `catalogo.json` → `proveedores.google.client_id`
   (es público). Si al probar con tu cuenta el canje pide el «client secret» de escritorio (Google dice que en apps de
   escritorio no es confidencial), va en `conectores_clientes.json` de la carpeta de configuración de Aura (lo escribe
   el instalador), nunca en el repo.
5. *Data Access*: scopes `openid`, `email`, `calendar.events`, `documents`, `drive.file`, `spreadsheets`,
   `contacts.readonly`, `tasks` (sensibles) y `gmail.modify`, `drive.readonly` (restringidos).
6. *Verification*: los sensibles piden vídeo de demostración y una frase por scope (hasta ~10 días, gratis). Los
   restringidos (leer Gmail, Drive completo) piden además la verificación restringida y la evaluación de seguridad
   CASA anual de un laboratorio autorizado (Google cita 500–4.500 USD/año). **Bloqueo real**: Google la exige si los
   datos restringidos se «almacenan o transmiten a servidores», y Aura transmite el texto del correo al modelo de IA
   que el usuario elige ([fuente](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)).
   **Solución**: publicar ya con los scopes sensibles (Calendar, Docs, Sheets, Contactos, Tasks, enviar) y pasar CASA
   para Gmail/Drive; hasta entonces Gmail y Drive funcionan para los usuarios de prueba. Keep no tiene API para
   cuentas personales.
7. Google exige mostrar **antes del permiso** que el contenido va al modelo de IA elegido: Ajustes → Conectores ya lo
   dice; y la frase de Uso Limitado en la política (línea 8 abajo)
   ([fuente](https://developers.google.com/terms/api-services-user-data-policy)).

**Microsoft 365 (Outlook, Calendario, OneDrive, To Do, OneNote, Teams) y Azure: una sola app, sin secreto, gratis.**
1. https://entra.microsoft.com (cuenta de trabajo de BizzGrowth) → *App registrations → New registration*: «Aura»,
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
Apps → New*: «Aura», homepage `https://bizzgrowth.com`, callback `http://127.0.0.1/callback`, marcar **Enable
Device Flow**. Copia el **client_id** en `proveedores.github.client_id`. Hasta entonces cada usuario conecta GitHub
con un token personal (3 clics).

**Documento de cliente de Aura (CIMD), opcional y sin servidor.** Publica `conectores/cliente_aura.json` como archivo
estático en `https://bizzgrowth.com/aura/cliente.json` (o GitHub Pages; su `client_id` debe ser su propia URL) y pon
esa URL en `catalogo.json` → `cimd_url`. Los MCP que lo admiten (Vercel, ClickUp, Notion, Linear, Lucid…) aceptan
entonces a Aura sin registro (Vercel podría pasar de clave a su MCP con 2 clics: su entrada a `"via": "mcp",
"auth": "cimd", "url": "https://mcp.vercel.com"`). Pendiente de probar con cuenta real que acepten el
puerto variable de 127.0.0.1.

**Más adelante, si se quieren**: Slack (app con PKCE publicada en el Slack Marketplace, revisión de Slack), Asana
(«MCP app» en su consola), Zoom (app pública con PKCE + App Review), Figma (pedir entrar en su catálogo MCP).

## Texto de privacidad (para la web y para Google/Microsoft)
> **Aura y tus cuentas conectadas.** Aura funciona en tu equipo. Cuando conectas un servicio (Gmail, Outlook,
> GitHub…), su permiso se guarda cifrado solo en tu equipo, en el almacén de credenciales del sistema.
> Aura lee o cambia datos de ese servicio solo cuando tú se lo pides y solo para hacerlo.
> Para entender tu pedido y responderte, Aura envía lo necesario al modelo de IA que tú eliges en Ajustes; a nadie más.
> BizzGrowth no tiene servidores que reciban, guarden o vean tus datos o tus permisos.
> Tus datos no se usan para entrenar modelos de IA.
> Enviar, borrar, pagar o publicar pasa por tu aprobación según el modo que elijas.
> Desconecta cuando quieras en Ajustes → Conectores: Aura borra el permiso de tu equipo y lo retira en el servicio.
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
- `nucleo.py`: catálogo, estado (sin secretos, `conectores.json`), conectar/desconectar, la herramienta del motor y
  la categoría de riesgo de cada acción (`tasks.classify` → «enviar», «papelera», «borrado_permanente», «dinero»,
  «credenciales», «cuenta_cambio»).
- Pruebas: `tests/test_conectores.py` y `tests/test_conectores_ajustes.py` (servidores falsos en 127.0.0.1).
