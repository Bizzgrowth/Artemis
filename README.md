<p align="center">
  <img src="docs/aura/banner.svg" width="100%" alt="Artemis: la asistente de voz que maneja tu computadora por ti">
</p>

<h3 align="center">Le hablas. Ella lo hace.</h3>

<p align="center">
  Artemis vive en tu escritorio y entiende lo que le pides, como a alguien sentado a tu lado:<br>
  abre apps, navega, escribe, lee tu correo, busca archivos y te enseña dónde pulsar.
</p>

<p align="center">
  <img src="docs/aura/promo.webp" width="760" alt="Artemis en acción: le pides «Abre Spotify y pon mi lista de concentración» y responde «Listo»; señala dónde escribir y pulsar, y pregunta «¿Lo hago?» antes de enviar un correo">
</p>

<p align="center">
  <a href="docs/INSTALACION.md"><b>Instalar</b></a> ·
  <a href="docs/USO.md"><b>Qué pedirle</b></a> ·
  <a href="docs/PRIVACIDAD.md"><b>Privacidad</b></a> ·
  <a href="docs/README.md"><b>Documentación</b></a> ·
  <a href="README.en.md"><b>English</b></a>
</p>

<br>

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/aura/habla.png" width="100%" alt="Pides «Abre Spotify y pon mi lista de concentración» y Artemis responde que ya suena">
      <h3>Le hablas y lo hace</h3>
      Di «Artemis» y pídelo. Después puedes seguir la conversación sin repetir su nombre, corregirla o interrumpirla.
    </td>
    <td width="50%" valign="top">
      <img src="docs/aura/senala.png" width="100%" alt="Artemis marca sobre la pantalla dónde escribir y dónde pulsar">
      <h3>Señala y dibuja sobre tu pantalla</h3>
      Círculos, flechas y pasos numerados justo donde hay que mirar.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/aura/permiso.png" width="100%" alt="Artemis pregunta «¿Lo hago?» antes de enviar un correo">
      <h3>Tú decides cuánto pregunta</h3>
      Manual, normal o automático. Pagar y borrar para siempre lo pregunta en los tres.
    </td>
    <td width="50%" valign="top">
      <img src="docs/aura/recuerda.png" width="100%" alt="La conversación con Artemis, con lo que dijiste tú y lo que respondió ella">
      <h3>Recuerda y aprende de sus errores</h3>
      Guarda en tu equipo lo que pasa, encuentra lo de ayer y corrige su propio código cuando algo le falla.
    </td>
  </tr>
</table>

## Todo lo que maneja

| | |
|---|---|
| **Navegadores** | Brave, Chrome, Chromium, Edge, Vivaldi, Opera, Firefox y LibreWolf, con tus sesiones: pestañas, ventanas, incógnito, formularios, vídeos y descargas. |
| **Aplicaciones** | Ventanas, menús, diálogos y campos de cualquier app. Si una no publica sus botones, lee el texto de su ventana en tu propio equipo. |
| **Tus servicios** | Gmail, Calendar, Drive, GitHub, Notion, Trello, Canva, Stripe… por su API, sin abrir el navegador. |
| **Lo que suena** | Sabe qué app o pestaña suena y pausa, silencia o baja solo esa: «calla todo menos Spotify». |
| **Archivos y terminal** | Encuentra cualquier ruta al instante y ejecuta comandos sin quedarse colgada. |
| **Segundo plano** | Descargas, instalaciones y vigilancias que avisan solas cuando terminan o fallan. |
| **Lo que cerraste** | «Vuelve a abrir lo que cerraste»: pestaña, ventana, app o documento, lo cerraras tú o ella. |
| **Otras IA** | Encarga trabajo a Claude Code, Codex o Grok con tu membresía, contesta sus dudas y revisa lo que entregan. Así también se mejora a sí misma. |
| **Tu idioma** | Oye, habla y contesta en los idiomas que elijas en Ajustes. |
| **Cuentas y tarjetas** | Una bóveda cifrada: Artemis las escribe en su sitio sin ver los valores. |

<h3 align="center">Rápida y barata</h3>

<p align="center">
  Usa las funciones del propio sistema en lugar de mirar capturas de pantalla, y no gasta en transcribir lo que no es para ella.<br>
  La memoria, la búsqueda, la lectura de ventanas y la detección de voz corren en tu equipo.
  <a href="docs/PRIVACIDAD.md">Qué sale de él y qué no</a>.
</p>

---

## Cómo empezar

```sh
git clone https://github.com/Bizzgrowth/Artemis.git
cd Artemis-v2
aura/install.sh --comprobar  # qué falta; no cambia nada
aura/install.sh --sistema    # lo instala todo (pide tu contraseña para los paquetes del sistema)
$EDITOR .env                 # tus claves: al menos DEEPSEEK_API_KEY y GEMINI_API_KEY
aura/restart_aura.sh         # o ábrela desde el menú: «Artemis»
```

Funciona en **Linux con escritorio X11** (probada en Linux Mint Cinnamon). La versión de
Windows va en otro repositorio ([cómo llevarle lo nuevo](docs/windows/PARA-EL-CLAUDE-DE-WINDOWS.md)) y en macOS todavía no funciona. Los requisitos y la extensión del navegador están en [Instalación](docs/INSTALACION.md).

---

<p align="center">
  <img src="docs/aura/icono.svg" width="56" alt="Icono de Artemis"><br>
  <sub>© 2026 BizzGrowth · Artemis es un producto de BizzGrowth · Licencia en <a href="LICENSE">LICENSE</a></sub>
</p>
