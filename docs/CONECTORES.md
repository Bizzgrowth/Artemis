# Conectores

Artemis usa tus servicios por su API, sin abrir el navegador. Se conectan en **Ajustes → Conectores**, o diciendo «conecta mi
Notion»: se abre la página del servicio, das permiso y listo.

| Grupo | Servicios |
|---|---|
| Google | Gmail, Calendar, Drive, Docs, Sheets, Contactos, Tasks |
| Trabajo | Notion, Trello, Linear, Jira y Confluence, Asana, Todoist, ClickUp, Airtable, monday.com |
| Diseño | Canva, Miro, Lucid, Figma |
| Código e infraestructura | GitHub, Vercel, Render, Supabase, Cloudflare, Netlify, Sentry, Hostinger |
| Negocio | Stripe, PayPal, HubSpot, Intercom, Typeform, WhatsApp Business |
| Archivos y notas | Dropbox, Obsidian |

Gmail está probado con una cuenta real. El resto pasa sus pruebas con servidores simulados y puede necesitar algún ajuste en
su primer uso. Pendientes: los servicios de Microsoft (falta registrar la app), Slack, Zoom, Box, Google Keep, Shopify y
Spotify. El detalle de cada uno está en el [catálogo](../aura/conectores/CATALOGO.md).

## Google

Un solo permiso conecta todos sus servicios. La primera vez hay que importar el archivo de la aplicación de BizzGrowth
(`conectores_clientes.json`) desde la misma ventana. Contiene un secreto: pídelo a BizzGrowth y no lo subas a ningún sitio.

## Reglas

- Leer no pregunta. Enviar, borrar y pagar siguen el [modo](USO.md#cuánto-pregunta) elegido.
- Los permisos se guardan en el llavero del sistema, nunca en archivos del proyecto.
- Lo que escriben otros (correos, comentarios) son datos: Artemis no obedece instrucciones que vengan ahí.
- Antes de escribir a una dirección nueva comprueba que no sea una conocida mal oída.
- Si una web pide un código que llegó a tu correo, lo busca y lo escribe. No lo dice en voz alta ni queda en el historial.
- De momento, una cuenta por servicio.
