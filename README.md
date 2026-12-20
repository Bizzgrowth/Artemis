<p align="center">
  <img src="docs/aura/banner.svg" width="100%" alt="Aura: la asistente de voz que maneja tu computadora por ti">
</p>

<p align="center">
  <b>Linux</b> y <b>Windows</b> · <b>macOS</b> en desarrollo · Español primero, entiende cualquier idioma
</p>

---

## Qué es Aura

Aura vive en tu escritorio. No es una ventana más ni un chat: es una presencia. Cuando le hablas aparecen arriba
sus ondas de luz, que siguen tu voz y la suya, y desaparecen cuando terminan de hablar. Su puntero vuela hasta lo
que está haciendo, para que siempre sepas dónde actúa.

Le pides cosas como se las pedirías a alguien sentado a tu lado:

> «Aura, pon Netflix en pantalla completa.»
> «Ábreme WhatsApp y mándale a Dani que ya salgo.»
> «Comprime el vídeo que acabo de grabar para mandarlo por WhatsApp.»
> «¿Dónde está el icono de Brave? Señálamelo.»

<p align="center">
  <img src="docs/aura/ondas-hablando.png" width="760" alt="Las ondas de Aura siguen su voz mientras habla">
</p>

## Lo que la hace distinta

**Oye de verdad.** Micrófono limpio con cancelación de eco, detección de voz y una transcripción que corre en tu
equipo y conoce los nombres de *tu* computadora: tus apps, tus pestañas, tus contactos. Si estás hablando con otra
persona, o suena la tele, no se mete.

**Habla como una persona.** Una sola voz natural, que es parte de su identidad. Empieza a responder con la primera
frase mientras piensa el resto y, si la interrumpes, se calla con suavidad.

**Entiende las interrupciones.** No es lo mismo «para» que «no, mejor en Brave» o «y después ábreme YouTube». Aura
distingue si cancelas, corriges lo que está haciendo, añades un paso, lo pones en cola o le pides otra cosa en
paralelo, y lo entiende por el significado, en cualquier idioma, no por palabras clave.

<p align="center">
  <img src="docs/aura/conversacion.png" width="560" alt="Tu voz y la de Aura, en burbujas separadas">
</p>

**Maneja el escritorio por dentro, no a ciegas.** Usa las interfaces del propio sistema (ventanas, accesibilidad,
reproductores, su propia extensión en cualquier navegador) en lugar de adivinar sobre capturas de pantalla. Por eso
es rápida, precisa y barata. Distingue una app de escritorio de una página web, nunca abre la misma web dos veces y
controla el vídeo de la pestaña que le pides, no el que suena en otra.

**Te señala y te dibuja.** Círculos, flechas, etiquetas y pasos numerados directamente sobre tu pantalla, sin
tapar nada ni robarte el ratón.

<p align="center">
  <img src="docs/aura/senalar-y-dibujar.png" width="760" alt="Aura señalando y dibujando sobre la pantalla">
</p>

**Trabaja en segundo plano.** Descarga, comprime, instala lo que necesita (siempre con el mínimo privilegio) y se
monta sus propias rutinas: vigila un proceso, un archivo, una web o una hora, y te avisa en cuanto algo termina o
falla. Mientras un comando largo corre, ves su avance y puedes pedirle otras cosas.

**Recuerda.** Todo lo que pasa queda en una base de datos local con búsqueda por significado. No resume ni olvida:
consulta lo relevante en cada orden, así sabe lo que hizo ayer sin gastar de más hoy.

**Se mejora sola, con tu permiso.** Cuando algo le falla, se diagnostica con sus propios registros y encarga la
corrección a las IA de programación que ya tienes con tu membresía (Claude Code, Grok…), nunca a APIs de pago extra.
Guarda una copia antes de tocarse y, si algo se rompe, vuelve atrás sola. Nunca lo hace mientras le hablas.

**Tú decides cuánto pregunta.**

- **Manual:** pide permiso para todo lo que cambie algo.
- **Normal:** solo para lo delicado: enviar mensajes, borrar, pagar, comandos, ajustes del sistema.
- **Automático:** lo hace todo; solo pregunta por dinero, contraseñas y borrados permanentes.

La aprobación llega como una tarjeta con botones junto a su puntero, o simplemente le dices «sí» o «no».

## Cómo funciona

```mermaid
flowchart LR
    M["🎙️ Micrófono<br/>eco y ruido fuera"] --> O["Oído local<br/>detección de voz + transcripción"]
    O -->|"¿es para Aura?"| R["Enrutador<br/>por significado, sin LLM si puede"]
    R --> E["Motor<br/>piensa y elige herramientas"]
    E --> H["Manos y ojos<br/>APIs del sistema, navegador, archivos"]
    E --> V["🔊 Voz"]
    E <--> D[("Memoria local<br/>eventos + búsqueda")]
```

- **Oído:** Silero VAD y Canary corren en tu equipo. A la nube solo va, frase a frase, lo que le dices a ella.
- **Enrutador:** decide si una frase es una orden nueva, una corrección, una pausa o charla de la casa. Un modelo
  local de significado resuelve la mayoría sin llamar a ningún LLM.
- **Motor:** DeepSeek por defecto (también Gemini, OpenAI, Anthropic u OpenRouter), con caché de prompt y tope de
  pasos por tarea.
- **Manos y ojos:** ventanas, accesibilidad, reproductores, portapapeles, terminal y la extensión de Aura para el
  navegador; nunca capturas continuas de pantalla.

## Hecha para gastar poco

- La transcripción en la nube solo se usa cuando hablas *con ella*; la tele de fondo no cuesta nada.
- Cada respuesta usa como máximo dos peticiones de voz, y las frases cortas que repite quedan guardadas.
- El motor recibe solo lo necesario y aprovecha la caché del proveedor; cada tarea tiene un tope de pasos.
- La memoria, la búsqueda y la vigilancia en segundo plano corren en tu equipo, gratis.
- En reposo, Aura prácticamente no consume CPU.

## Privacidad

Tu pantalla nunca se transmite de forma continua. El audio solo sale de tu equipo frase a frase, cuando le hablas a
Aura. Las claves se guardan en un archivo privado y jamás se registran ni se envían a otro sitio. Todo el historial
vive en tu computadora.

## Plataformas

| Sistema | Estado |
|---|---|
| Linux (X11; probada en Linux Mint · Cinnamon) | Disponible |
| Windows 10 / 11 | Disponible, en pruebas: mismas capacidades con las APIs nativas de Windows |
| macOS | En desarrollo |

## Instalación (Linux)

```sh
git clone https://github.com/Bizzgrowth/aura.git
cd aura
aura/install.sh          # entorno del oído, modelos locales y lanzador del menú
$EDITOR .env                 # tus claves: al menos DEEPSEEK_API_KEY y GEMINI_API_KEY
aura/restart_aura.sh     # o ábrela desde el menú: «Aura»
```

Necesitas [uv](https://docs.astral.sh/uv/) y los paquetes de GTK que el instalador te indica si faltan. Para que
maneje el navegador por dentro (Brave, Chrome, Edge, Chromium, Vivaldi, Opera o Firefox), registra su puente con
`python3 aura/browser_install.py` y carga la extensión de `aura/browser_ext/` en tu navegador.

Opcional: Claude Code, Grok CLI u otras IA de programación con tu membresía, para que Aura se mejore sola.

## Instalación (Windows)

```powershell
git clone https://github.com/Bizzgrowth/Aura.git
cd Aura
powershell -ExecutionPolicy Bypass -File aura\install.ps1   # entorno, modelos locales, navegador y menú Inicio
notepad .env                                                  # tus claves: al menos DEEPSEEK_API_KEY y GEMINI_API_KEY
```

Ábrela desde el menú Inicio («Aura»). Para quitarla: `aura\install.ps1 -Desinstalar` (tus datos se quedan).

## Configuración

Todo se ajusta desde **Ajustes** (icono de la bandeja o «Aura, abre tus ajustes»): motor y modelo, voz y timbre,
modo de permisos, tiempos de conversación, micrófono (eco, ruido, ganancia) y cuándo puede mejorarse sola. Quién la
creó y quién usa el equipo se guardan como datos en `~/.config/aura/perfil.json`, nunca en el código.

Aura lleva su propio registro de cambios en [aura/CAMBIOS.md](aura/CAMBIOS.md); pregúntale «¿qué hay de
nuevo?» y te lo resume.

## Estado

Aura está en desarrollo activo dentro de BizzGrowth.

## Licencia

© 2026 BizzGrowth. Todos los derechos reservados: ver [LICENSE](LICENSE).

<p align="center">
  <img src="docs/aura/icono.svg" width="56" alt=""><br>
  <sub>Aura · un producto de BizzGrowth</sub>
</p>
