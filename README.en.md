<p align="center"><img src="docs/aura/icono.png" width="112" alt="Artemis"></p>
<h1 align="center">Artemis</h1>
<p align="center"><b>The voice assistant that runs your computer for you.</b><br>
Talk to her as you would to a person; she does it in your programs, your browser and any website.</p>
<p align="center"><a href="README.md">Español</a> · <a href="#install">Install</a> · <a href="aura/CAMBIOS.md">Changes (Spanish)</a></p>
<p align="center"><img src="docs/aura/promo.webp" width="720" alt="Artemis at work"></p>

## What she does

> "Artemis, put Netflix in full screen."
> "Find the email from the bank and tell me how much I owe."
> "Unzip the last thing I downloaded and open it in Visual Studio Code."
> "Open Claude Code in the project and carry on where we left off."

| | |
|---|---|
| **Runs any program** | Buttons, menus, fields, context menus, dialogs. She uses the system's accessibility; when a program publishes nothing (games, OBS), she reads its window on your own machine. |
| **Runs any website** | Chrome, Brave, Edge, Firefox and others, in the tabs and sessions you already have open. She reads, fills in, clicks and chains steps. |
| **Checks what she did** | After each action she looks at what changed. If nothing did, she says so and tries another way. |
| **Holds a conversation** | Interrupt her, correct her ("no, in Brave"), add steps, or ask for something else at the same time. Escape twice stops her. |
| **Works in the background** | Downloads, installs, long commands and watches, with a notice when they end or fail. |
| **Remembers** | Everything stays in a local database she can search by meaning. |
| **Directs other AIs** | She hands work to Claude Code, Codex, Grok and others on your membership, answers their questions and checks what they deliver. That includes improving herself. |
| **Speaks your language** | The interface follows the system; hearing and voice follow the languages you choose in Settings. |

## Install

You need Linux with an **X11** session (tested on Linux Mint, Cinnamon) and Python 3.12 or 3.13, or [`uv`](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/Bizzgrowth/Aura.git && cd Aura
aura/install.sh --comprobar   # what is missing; changes nothing
aura/install.sh --sistema     # installs everything (asks for your password for system packages)
```

It downloads about 720 MB of voice and memory models once, and verifies each one. Then:

1. Put your keys in `.env`: `DEEPSEEK_API_KEY` (the engine) and `GEMINI_API_KEY` (voice and transcription). The engine can also be Gemini, OpenAI, Anthropic or OpenRouter.
2. Open **Artemis** from the applications menu.
3. Install the browser extension: open `chrome://extensions`, turn on developer mode, choose "Load unpacked" and select `aura/browser_ext/dist/chromium`.

| System | Status |
|---|---|
| Linux X11 | Complete; this document describes it. |
| Linux Wayland | No: choose an "Xorg" session when you log in. |
| Windows | In this same repository: `powershell -ExecutionPolicy Bypass -File aura\install.ps1` (in testing). |
| macOS | In development; not yet tested on a real Mac. |

## Cost and privacy

- Voice detection, a first transcriber, memory and screen reading run on your machine, free.
- Your words appear as you speak through Google Chrome's speech recognition: while you talk with her, and for the first 3 seconds of anything else said near the open microphone, that audio goes to Google. It can be turned off in Settings. Without it, the cloud gets the audio of phrases addressed to her, and the text of each task goes to the engine you choose. A screenshot is sent only when a drawing has to be recognised.
- Your screen is never streamed.
- Accounts and cards live in the system keyring; the model never sees them. Passwords you say aloud and what you do in private windows are not stored.
- Each task has a spending cap, and Settings shows what you have spent.

## For developers

[`AGENTS.md`](AGENTS.md) is the map of the code: processes, modules, rules and tests.

---

© 2026 BizzGrowth · Licence in [LICENSE](LICENSE)
