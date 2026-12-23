# Pestaña «Prácticas de privacidad» del panel (texto para copiar)

## Propósito único
Permitir que Artemis, la asistente de voz de escritorio de BizzGrowth instalada en el PC del usuario, maneje el navegador cuando el usuario se lo pide: ver y cambiar pestañas, abrir páginas, controlar el vídeo o el audio, leer la página y descargar archivos.

## Justificación de cada permiso
- **tabs:** listar las pestañas abiertas (título, dirección y si suena) para que Artemis sepa cuál pide el usuario, y activarlas, abrirlas o cerrarlas.
- **scripting:** inyectar el script de la extensión en una pestaña que ya estaba abierta antes de instalarla, para poder leerla o controlar su reproductor.
- **nativeMessaging:** es el único canal con la app Artemis del PC del usuario. No hay ningún otro servidor.
- **alarms:** mantener viva la conexión con Artemis (reconectar cada 30 s si Artemis se reinició).
- **downloads:** descargar al disco el archivo o la imagen que el usuario pide, y avisar a Artemis de cuándo termina y con qué nombre.
- **webRequest:** ver qué peticiones de red ha hecho la pestaña (solo direcciones y tipos) cuando el usuario pide encontrar el vídeo o el archivo de la página para descargarlo. No bloquea ni modifica peticiones.
- **search:** buscar con el buscador predeterminado del usuario cuando le pide a Artemis «busca…».
- **Acceso a todos los sitios (host_permissions y content script en <all_urls>):** el usuario puede pedir a Artemis que lea, pause un vídeo o descargue algo en cualquier web; no se puede saber de antemano en cuáles.

## Código remoto
No. Todo el código va dentro del paquete; no se carga ni ejecuta código remoto.

## Uso de datos (casillas)
Recopila: ninguno de la lista. La extensión no envía datos fuera del PC del usuario: lo que lee de las pestañas va solo a la app Artemis local por mensajería nativa.
Certificar las tres casillas:
- No vendo ni transfiero datos de usuarios a terceros fuera de los casos de uso aprobados.
- No uso ni transfiero datos de usuarios para fines no relacionados con el propósito único.
- No uso ni transfiero datos de usuarios para determinar la solvencia crediticia ni para préstamos.

## URL de la política de privacidad
(la dirección pública donde se publique `PRIVACIDAD.md`)
