<p align="center">
  <img src="docs/aura/banner.svg" width="100%" alt="Artemis: la asistente de voz que maneja tu computadora por ti">
</p>

<h3 align="center">Le hablas. Ella lo hace.</h3>

<p align="center">
  Artemis vive en tu escritorio y entiende lo que le pides, como a alguien sentado a tu lado:<br>
  abre apps, busca, escribe, mueve archivos y te enseña dónde pulsar.
</p>

<p align="center">
  <img src="docs/aura/promo.webp" width="760" alt="Artemis en acción: le pides «Abre Spotify y pon mi lista de concentración» y responde «Listo»; señala dónde escribir y pulsar, y pregunta «¿Lo hago?» antes de enviar un correo">
</p>

<br>

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/aura/habla.png" width="100%" alt="Pides «Abre Spotify y pon mi lista de concentración» y Artemis responde que ya suena">
      <h3>Le hablas y lo hace</h3>
      Sin teclear ni abrir ventanas: dilo en voz alta y Artemis se encarga.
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
      <h3>Te pide permiso solo cuando importa</h3>
      Tú eliges cuánto pregunta; enviar, borrar o pagar nunca pasa sin tu visto bueno.
    </td>
    <td width="50%" valign="top">
      <img src="docs/aura/recuerda.png" width="100%" alt="La conversación con Artemis, con lo que dijiste tú y lo que respondió ella">
      <h3>Recuerda y aprende de sus errores</h3>
      Guarda lo que pasa en tu equipo y, con tu permiso, se corrige cuando algo le falla.
    </td>
  </tr>
</table>

<h3 align="center">Rápida y barata</h3>

<p align="center">
  Usa las funciones del propio sistema en lugar de mirar capturas de pantalla, y no gasta en transcribir lo que no es para ella.<br>
  La memoria, la búsqueda, la lectura de ventanas y la detección de voz corren en tu equipo.
  <a href="docs/PRIVACIDAD.md">Qué sale de él y qué no</a>.
</p>

---

## Cómo empezar

**Linux**

```sh
git clone https://github.com/Bizzgrowth/Artemis.git
cd Artemis
aura/install.sh --comprobar  # qué falta; no cambia nada
aura/install.sh --sistema    # lo instala todo (pide tu contraseña para los paquetes del sistema)
$EDITOR .env                 # tus claves: al menos DEEPSEEK_API_KEY y GEMINI_API_KEY
aura/restart_aura.sh         # o ábrela desde el menú: «Artemis»
```

**Windows**

```powershell
git clone -b windows https://github.com/Bizzgrowth/Artemis.git
cd Artemis
powershell -ExecutionPolicy Bypass -File aura\install.ps1   # entorno, modelos locales, navegador y menú Inicio
notepad .env                                                  # tus claves: al menos DEEPSEEK_API_KEY y GEMINI_API_KEY
```

Ábrela desde el menú Inicio («Artemis»).

**Plataformas:** Linux y Windows disponibles (Windows en pruebas) · macOS en camino.

---

<p align="center">
  <img src="docs/aura/icono.svg" width="56" alt="Icono de Artemis"><br>
  <sub>© 2026 BizzGrowth · Artemis es un producto de BizzGrowth · Licencia en <a href="LICENSE">LICENSE</a></sub>
</p>
