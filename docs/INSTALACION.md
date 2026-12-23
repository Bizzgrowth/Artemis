# Instalación

## Requisitos

- Linux con escritorio **X11**. Probada en Linux Mint Cinnamon; en Wayland no funciona.
- Sonido con PipeWire (el de las distribuciones actuales).
- Unos 2 GB libres: el entorno, el modelo de transcripción (~580 MB) y el de la memoria (~135 MB).
- Python 3.12 o 3.13, o [uv](https://docs.astral.sh/uv/getting-started/installation/), que lo consigue solo.
- Una clave de **DeepSeek** (el motor que piensa) y una de **Gemini** (oído en la nube y voz).

El instalador dice qué paquetes del sistema faltan y cómo se llaman en Mint, Ubuntu, Debian, Fedora, Arch u openSUSE (probado
solo en Mint). A mano, en Mint, Ubuntu o Debian:

```sh
sudo apt install python3-gi python3-gi-cairo python3-numpy gir1.2-gtk-3.0 gir1.2-wnck-3.0 \
  gir1.2-atspi-2.0 gir1.2-keybinder-3.0 gir1.2-ayatanaappindicator3-0.1 gir1.2-secret-1 \
  pulseaudio-utils xdotool wmctrl curl 7zip
```

## Instalar

```sh
git clone https://github.com/Bizzgrowth/Artemis.git
cd Artemis
aura/install.sh --comprobar   # solo dice qué falta
aura/install.sh --sistema     # lo instala todo, también los paquetes del sistema
```

Sin `--sistema` no pide contraseña ni toca el sistema: todo queda en la carpeta del proyecto y en tu usuario, y si falta algún
paquete te da la orden para instalarlo. Cada modelo se comprueba con su SHA-256 cuando se conoce. Puedes repetirlo cuando quieras; lo que ya está no se vuelve a descargar.

## Claves

El instalador crea `.env` con permisos solo para ti. Rellena al menos:

```
DEEPSEEK_API_KEY=...
GEMINI_API_KEY=...
```

`GEMINI_TTS_API_KEY` es opcional: da a la voz su propio cupo. El motor también puede ser Gemini, OpenAI, Anthropic u
OpenRouter; se elige en Ajustes y usa su clave de este mismo archivo. Tras cambiar `.env`, reinicia Artemis.

## Abrirla

Desde el menú de aplicaciones, «Artemis», o con `aura/restart_aura.sh`. Ese mismo comando la reinicia. Si se cae por un
fallo, vuelve sola en dos segundos.

Para que maneje tus páginas a fondo, instala también la [extensión del navegador](NAVEGADOR.md).

## Actualizar

```sh
git pull
aura/install.sh
aura/restart_aura.sh --cuando-libre "Ya estoy actualizada"
```

`--cuando-libre` espera a que nadie esté hablando antes de reiniciarla.

## Desinstalar

Ciérrala desde su menú («Salir») y quita la extensión del navegador. Después:

```sh
python3 aura/browser_install.py --remove          # el puente con los navegadores
rm ~/.local/share/applications/aura.desktop       # el lanzador del menú
```

Lo que queda es la carpeta del proyecto y tus datos: `~/.config/aura`, `~/.local/share/aura` (memoria e historial incluidos)
y `~/.cache/aura`. Bórralos solo si no quieres conservarlos. Las cuentas y tarjetas están en el llavero del sistema: quítalas
antes desde la bóveda.
