# Navegador

Aura maneja tu navegador de siempre, con tus sesiones abiertas. Sirve para Brave, Chrome, Chromium, Edge, Vivaldi, Opera,
Firefox y LibreWolf, varios a la vez.

Sin la extensión también funciona, por accesibilidad y teclado. Con ella es más rápida y precisa, y puede controlar vídeos,
descargar y ver qué pestaña suena.

## Instalar la extensión

El instalador de Aura ya la deja preparada en `aura/browser_ext/dist/`.

**Brave, Chrome, Edge y parecidos**

1. Abre `brave://extensions` (o `chrome://extensions`, `edge://extensions`…).
2. Activa **Modo de desarrollador**.
3. Pulsa **Cargar descomprimida** y elige `aura/browser_ext/dist/chromium/`.

**Firefox y LibreWolf.** Firefox solo conserva extensiones firmadas por Mozilla. Las opciones están en la
[guía del puente](../aura/browser_ext/README.md#firefox-permanencia-de-la-extensión).

El icono se pone azul cuando está conectada. Si mueves la carpeta de Aura, ejecuta `python3 aura/browser_install.py`.

## Lo que distingue

- Qué navegadores hay abiertos, sus ventanas normales y privadas, y las pestañas de cada una.
- «Pestaña nueva», «ventana nueva» e «incógnito» son tres cosas distintas, y dice en cuál actúa.
- Si al cerrar algo el navegador pregunta («¿cerrar todas las pestañas?», «¿abandonar el sitio?»), lee la pregunta y la
  contesta. Nunca cierra el programa a la fuerza.

## Ventanas privadas

Aura las abre y las maneja. De ellas no guarda ni la página ni su texto, y lo que cierres ahí lo olvida a los 15 minutos. Lo
que tú le dices y lo que ella contesta sí queda en su historial, en tu equipo.

## Límites

- Las páginas internas (`brave://`, `about:`) y las tiendas de extensiones no dejan entrar a ninguna extensión; ahí usa el
  teclado y la accesibilidad.
- Algunas páginas ignoran las pulsaciones que no vienen de un ratón real.
- Safari solo existe en macOS, donde Aura todavía no funciona.
