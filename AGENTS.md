# AGENTS.md: map of Artemis for coding agents (Claude Code, Grok CLI, Antigravity, Codex...)

Artemis is a Spanish voice desktop assistant, a BizzGrowth product (CTO Jonathan), for Linux (Mint X11/Cinnamon) and
Windows (macOS later). One codebase: per-system modules sit behind the façades `desktop.py` / `system_tools.py`.
Read this file first, then `aura/REQUISITOS.md` (what the user asked for, the checklist) and only the files your task needs.
The project folder may be moved or renamed: never hardcode absolute paths; derive them from
`Path(__file__)`. `~/.config/aura/location.json` says where Artemis lives now (written by `mejoras.self_locate()`).

## Rules (non-negotiable)
- Cost first, speed second: the user pays API calls. Prefer no-LLM solutions; keep tool specs and prompts short.
- Never read, print, log or commit secrets. Never touch `.env` (DeepSeek / Gemini keys) or `~/.grok/auth.json`,
  `~/.claude/.credentials.json`.
- Keep everything compiling: `/usr/bin/python3 -m py_compile aura/*.py` after every change. A change made by
  an agent through `mejoras` is undone automatically if it does not compile or its tests fail.
- Take the edit lock before editing `aura/` and free it when done (see "Edit lock" below).
- Do not restart or stop the running Artemis, and do not send keys/mouse to the real desktop (`:0`), play audio or
  change windows unless the user asked. Never switch her voice (TTS voice is the user's choice).
- Memory is never summarised or compacted; every event goes to the SQLite store. Do not delete DB rows.
- Small, safe changes that fix the cause. Mark verified requirements in `aura/REQUISITOS.md` ([x] only if
  really verified, [~] done but untested). Finish with 2-3 sentences in Spanish: what changed and how you checked.
- Every user-visible change gets one line in `aura/CAMBIOS.md` under today's date (`- [área] qué cambió`):
  it is Artemis's own change log (tool `novedades`), how she knows what she can do and what to send to be fixed.
  A new batch opens `## X.Y.Z · AAAA-MM-DD` (Z fixes, Y features): her running vs on-disk version comes from it.

## Processes
- The app: `aura/aura_app.py` with the Qt interface on every system. Windows: the project venv (`.venv`). Linux: the
  interface venv `~/.local/share/aura/ui-venv` (system Python + its GTK/Wnck/AT-SPI bindings + PySide6, made by
  `install.sh`); `AURA_UI=gtk` (or no PySide6) falls back to the GTK interface for one release.
- Workers in the project venv (`.venv/bin/python -I <worker>`, Python 3.13, uv-managed; no pip inside):
  `ear_worker.py` (mic: Silero VAD + Canary STT, models in `stt_models.py`) and `embed_worker.py` (local e5
  embeddings, ONNX). The venv comes from `pyproject.toml` (`uv sync`). `rutinas_worker.py` runs downloads/installs as
  jobs (system Python).
- Sub-agents (self-improvement / delegated jobs) run as membership CLIs from `mejoras.py`, `nice -n 10`, own
  process group, paid API keys stripped from their env.

## Modules (aura/)
| file | what it does |
|---|---|
| aura_app.py | the app: windows, tray, mic loop, routing of utterances, modes manual/normal/auto, startup |
| engine.py | the LLM loop (any OpenAI-compatible provider, DeepSeek by default) calling desktop tools |
| router.py | what an utterance means while Artemis is busy or idle (no LLM when possible) |
| tasks.py | several requests at once, one pair of hands (scheduler, HandsLock) |
| desktop.py | façade: `import desktop` gives this system's hands and eyes: `desktop_linux.py` (AT-SPI, Wnck, XTest) or `desktop_windows.py` (UI Automation, user32, Core Audio via ctypes/comtypes) |
| desktop_comun.py | what both share: the tool specs the model sees (`SPECS`), registry (`instalar`), vision call, streamed shell |
| system_tools.py | façade over `system_tools_linux.py` / `system_tools_windows.py`: low-level desktop actions without looking at the screen |
| rutas.py, bucle.py, sistema.py | per-system folders; the interface main loop (GTK or Qt: `bucle.post/after`); small OS helpers |
| audio_win.py, aec_webrtc.py, loopback_win.py, aec_win.py, proc_win.py | Windows: microphone/speaker pipes over winmm; echo cancellation with WebRTC like Linux (livekit APM, reference = Artemis's own process audio by WASAPI process loopback, or the whole speaker) or the system's voice processor (mic.motor "windows"); Job Objects, priority, shared files |
| terminal_ia.py, pty_win.py, sesiones_claude.py | AI agents (Claude Code, Grok, Codex…) in a terminal he sees: the agent runs in a pseudo-terminal (pty on Linux, ConPTY by `pty_win.py` on Windows) that Artemis reads and types into without the keyboard (tool `agente_terminal`); his own Claude Code sessions read from `~/.claude` (transcripts, `sessions/<pid>.json`) |
| arrancar.py, install.ps1 | Windows: start/restart/supervisor; installer (`-Desinstalar` undoes it) |
| ui_qt/ | the Qt interface for every system (Drop, waves, drawings, menu, Ajustes, approval card, tray, hotkey) |
| ui_gtk.py | the GTK-only pieces still used by the Linux GTK interface (until Linux switches to Qt: `AURA_UI=qt`) |
| browser_tabs.py | every tab of every browser, read from the browsers' session files |
| boveda.py | his saved accounts and cards (tool `boveda`): stored by conectores/boveda.py (OS keychain, space «Aura-Boveda:»), typed into pages through the extension (fill_probe/fill) or, in private windows and apps, through formularios.py; values never reach the model, logs or voice |
| formularios.py | façade over `formularios_linux.py` (AT-SPI + keyboard) / `formularios_windows.py` (UI Automation Value pattern): login fields where the extension does not enter |
| self_tools.py | tools for terminal agents and for Artemis herself (diagnose, improve) |
| rutinas.py / rutinas_worker.py | background routines, monitors, downloads, installs with a visible lifecycle |
| store.py | event store: one SQLite DB (WAL + FTS5), every event, never compacted; CLI for queries |
| memory.py | long-term memory: hybrid FTS + local embeddings recall, `context_for()`, tool `memoria` |
| embed_worker.py | multilingual-e5-small int8 ONNX worker (JSON lines over stdin/stdout) |
| mejoras.py | delegation to membership agents: self-improvement (`mejora`), any job (`encargo`), routing, usage |
| ear_worker.py, stt_models.py, voice.py, vocab.py | hearing: VAD, STT, name correction by sound |
| tts.py | speaking (Gemini TTS, cached short lines) |
| hud.py, overlay.py, companion.py, popover.py, theme.py | the GTK visuals (Linux default today): voice strands, drawing overlay, the Drop, command box, theme |
| REQUISITOS.md, CAMBIOS.md | the user's requirements (checklist); her own change log |

## Data and logs
- Event DB: `~/.local/share/aura/aura.db` (override `AURA_DB`). Read it, do not write it:
  `python3 aura/store.py tail [kind] -n 40`, `store.py task <id>`, `store.py search <text>`,
  `store.py sql "SELECT ..."` (read-only), `store.py mejoras` (mejoras + encargos), `store.py stats`.
  Views: `v_events`, `v_tools`, `v_llm`, `v_cost_daily`, `v_tasks`. Tables: events, tasks, memories,
  improvements (mejoras + encargos), file_versions (snapshots for auto-restore).
- Local models: `~/.local/share/aura/models/` (multilingual-e5-small, silero-vad, canary-180m-flash).
- App logs: `~/.config/aura/gui.log` (stderr, crashes; `restart_aura.sh` keeps the previous three as
  `gui.log.1..3`; at startup their crashes/tracebacks become `error` events, where = crash | traceback),
  `tasks.log` (legacy). Settings: `~/.config/aura/ui.json`, `perfil.json`. Quick look: `aura_diagnostico que=resumen`.
- Encargo work folders: `~/.local/share/aura/encargos/<timestamp>/`.

## Tests
Targeted, fast, no real API calls, no desktop access. Run with the system Python unless noted:
- `/usr/bin/python3 -m py_compile aura/*.py` (always).
- `aura/tests/`: one script per area, each runnable alone (`/usr/bin/python3 aura/tests/test_intent.py`),`n  `Path(__file__)`-relative paths. The browser bridge and GTK tests need a display: run them on Xvfb (`:91`), never on`n  the user's `:0`.`n- Every test must set `AURA_DB` to a temp file, never use the real DB or the real CLIs.

## Restart (only when the user asks)
Linux `aura/restart_aura.sh` / Windows `aura/arrancar.py reiniciar`: compiles everything first, refuses on syntax errors,
stops and relaunches the app under its supervisor.
The menu launcher `~/.local/share/applications/aura.desktop` points at it (kept up to date by `self_locate()`).

## Delegation (mejoras.py) in one paragraph
Providers by priority: memberships first (Claude Code, Grok CLI, Antigravity `agy`; Codex/Gemini CLI detected
if installed), local ollama last (not used for code). `plan_delegation(text, kind)` picks provider, model,
effort, turns and read-only/edit mode from a capability table (`catalog()`, refreshed daily from the CLIs) and
the membership headroom (`usage()`): a membership at >= 90 % is avoided while another has margin. Every decision
and every sub-agent step is an event in the store. Artemis's own code is snapshotted before a run and restored if
it does not compile or its tests (`TEST: <cmd>` lines in the brief) fail. A job about Artemis's own code always
takes that path (never an empty work folder). The user's preferred agent (`delegar.preferido` in ui.json /
"prefiero Claude") wins unless it is at its limit; then the next one runs and Artemis says which and why.

## Edit lock (one writer of Artemis's code at a time)
`aura/.aura-edit.lock` (JSON: owner, pid, host, since, expires, what). Artemis's mejoras take it before their
snapshot and hold it while the sub-agent may edit; if someone else holds it the mejora waits ("hay otro trabajando
en mi código") and starts when it is freed. External agents (Claude Code sessions, etc.) must do the same:
```
python3 aura/mejoras.py lock <your-name> [minutes=30] [what]   # exit 0 = yours; 1 = busy (prints the holder)
python3 aura/mejoras.py unlock <your-name>                     # always, when you finish (even on failure)
python3 aura/mejoras.py lock-status
```
Re-run `lock` with the same name to extend it. An expired lock, or one whose pid is dead (set `AURA_LOCK_PID`
to tie it to a process), counts as free. Never delete someone else's lock. A mejora only checks, compiles and
restores the files its own agent edited (edit tools / writing shell commands); edits by others are reported,
never undone, and a file someone changed after the agent is not restored.
