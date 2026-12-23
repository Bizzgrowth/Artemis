# AGENTS.md: map of Artemis for coding agents (Claude Code, Grok CLI, Antigravity, Codex...)

Artemis is a voice desktop assistant for any language, a BizzGrowth product, for Linux with X11 (Mint/Cinnamon). Read this file
first, then `aura/REQUISITOS.md` (what the user asked for, the checklist) and only the files your task needs.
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
- GTK app: `aura/aura_app.py` on the **system** Python (`/usr/bin/python3`, has GTK/X11 bindings).
- Workers in the project venv (`.venv/bin/python -I <worker>`, uv-managed from `pyproject.toml`; no pip inside):
  `ear_worker.py` (mic: Silero VAD + Canary STT, models in `stt_models.py`), `embed_worker.py` (local e5 embeddings,
  ONNX) and `ocr_worker.py`. `rutinas_worker.py` runs downloads/installs as jobs (system Python).
- Sub-agents (self-improvement / delegated jobs) run as membership CLIs from `mejoras.py`, `nice -n 10`, own
  process group, paid API keys stripped from their env.

## Modules (aura/)
| file | what it does |
|---|---|
| aura_app.py | GTK app: windows, tray, mic loop, routing of utterances, modes manual/normal/auto, startup |
| engine.py | the LLM loop (any OpenAI-compatible provider, DeepSeek by default) calling desktop tools |
| router.py | what an utterance means while Artemis is busy or idle (no LLM when possible) |
| tasks.py | several requests at once, one pair of hands (scheduler, HandsLock) |
| desktop.py | hands and eyes: AT-SPI / X11 / OS APIs; `TOOLS` registry (merges self_tools, memory, mejoras) |
| system_tools.py | low-level desktop actions without looking at the screen |
| browser_tabs.py | every tab of every browser, read from the browsers' session files |
| browser_map.py | the one picture of the browsers (windows, private or not, tabs) for the desktop state, and `navegador`'s hands in windows the extension does not reach (AT-SPI + keyboard); aura_browser.py routes. Test: test_navegadores_mapa.py (modes in its header) |
| reabrir.py | what was closed (tab, window, app, document, terminal), by her or by him, and `reabrir` to bring it back; Wnck window-closed + the extension's «closed» list; private ones only in memory, 15 min; test_reabrir.py |
| sonido.py | everything that sounds at once (app streams + the extension's tabs + MPRIS, joined by process) and pausing/muting exactly one of them; used by `media` and `navegador accion=media`; the system calls are together at the top, for a port. Test: test_sonido.py (logic alone, or a real browser with the private sound server of sonido_privado.py) |
| self_tools.py | tools for terminal agents and for Artemis herself (diagnose, improve) |
| rutinas.py / rutinas_worker.py | background routines, monitors, downloads, installs with a visible lifecycle |
| store.py | event store: one SQLite DB (WAL + FTS5), every event, never compacted; CLI for queries |
| conectores/ | online services by API, tool `conector` (from the Windows repo, aura/conectores): nucleo.py (catalogue, connect, tokens, risk, call), oauth.py, mcp.py, nativos*.py (Gmail, Calendar, Drive, GitHub…), boveda.py (their tokens in the keyring; not the vault below), codigos.py, red.py, ajustes_gtk.py (window), catalogo.json (every service; no secrets). Client id/secret of BizzGrowth's apps: `~/.config/aura/conectores_clientes.json` (0600, never in the repo). Tests: `tests/con_llavero.sh` + test_conectores*.py on a private D-Bus, fake servers only |
| boveda.py, boveda_ui.py | vault: accounts and cards in the system keyring (libsecret); tool `boveda` fills them through the extension (`fill_probe`/`fill`), values never reach the model or logs; `previo` runs before the approval. In private windows and desktop apps: formularios.py (AT-SPI + keyboard). Tests: test_boveda.py, test_boveda_navegador.py |
| vista.py, ocr.py, ocr_worker.py | a window's own pixels (even covered) and the text in it, read locally (RapidOCR in .venv, worker closes after 3 min idle): the fallback of `elementos`/`leer`/`esperar`/`pulsar` when an app publishes nothing. Test: test_app_muda.py |
| tests/test_incognito.py | private windows; any test that launches a browser must pass its throwaway --user-data-dir, or it opens in his real one |
| memory.py | long-term memory: hybrid FTS + local embeddings recall, `context_for()`, tool `memoria` |
| embed_worker.py | multilingual-e5-small int8 ONNX worker (JSON lines over stdin/stdout) |
| mejoras.py | delegation to membership agents: self-improvement (`mejora`), any job (`encargo`), routing, usage |
| terminal_ia.py | an agent CLI in a terminal he sees, run inside a pseudo-terminal: what is on its screen (start questions found by shape), typing into it without focus, `decir` to the same session, `ver` = every AI open in a terminal (his too, from sesiones_claude.py). Tool `agente_terminal`. Test: test_terminal_ia.py (VENTANA=1: the real terminal program, private display) |
| agarre.py | who holds the keyboard (X grab, stuck modifiers) and letting it go; `teclado.asegurar` calls it before typing. Test: test_agarre.py |
| manos.py | his keyboard and mouse told apart from hers (XInput2 raw keys): Escape twice stops her, `ceder()` waits for his hand before real input; wrap new xdotool calls in `mias()`. Test: test_manos.py |
| prioridad.py | Artemis out of swap (`quieta`), what she opens for him outside her group (`suelta(pid)` after every new Popen of a user program), PipeWire without realtime. Test: test_prioridad.py |
| remoto.py, nativo/crd_pipewire.c | another computer through Chrome Remote Desktop: PC sound copied into its own PipeWire, its mic to the ear (`Lejos` in ear_worker), bridge library for PipeWire < 1.2. Test: test_remoto.py (.venv) |
| efecto.py | what an action changed (windows, menus, what the app publishes, pixels): the answer of `pulsar`. Tests: test_apps_menu.py, test_apps_reales.py |
| idioma.py, textos.py | the languages he speaks, and every fixed phrase in each of them (no other place) |
| ear_worker.py, stt_models.py, voice.py, vocab.py | hearing: VAD, STT, end of turn, name correction by sound |
| tts.py | speaking (streamed TTS, quota, cache) |
| hud.py, cintillo.py (her written answers passing under the wave), overlay.py, companion.py, popover.py, theme.py | visuals: voice strands, drawing overlay, the Drop, command box, theme |
| REQUISITOS.md, CAMBIOS.md, ../docs/ | what she must do (checklist), her change log, the product's documentation |

## Data and logs
- Event DB: `~/.local/share/aura/aura.db` (override `AURA_DB`). Read it, do not write it:
  `python3 aura/store.py tail [kind] -n 40`, `store.py task <id>`, `store.py search <text>`,
  `store.py sql "SELECT ..."` (read-only), `store.py mejoras` (mejoras + encargos), `store.py stats`.
  Views: `v_events`, `v_tools`, `v_llm`, `v_cost_daily`, `v_tasks`. Tables: events, tasks, memories,
  improvements (mejoras + encargos), file_versions (snapshots for auto-restore).
- Embedding model: `~/.local/share/aura/models/multilingual-e5-small/`.
- App logs: `~/.config/aura/gui.log` (stderr, crashes; `restart_aura.sh` keeps the previous three as
  `gui.log.1..3`; at startup their crashes/tracebacks become `error` events, where = crash | traceback),
  `tasks.log` (only if the store is unavailable). Quick look: `aura_diagnostico que=resumen`.
- Encargo work folders: `~/.local/share/aura/encargos/<timestamp>/`.

## Tests
In `aura/tests/`, always isolated (own Xvfb, D-Bus, config, data; no keys, no sound), never on the real desktop:
`aura/tests/aislado.sh <N> /usr/bin/python3 aura/tests/test_X.py` (a different N for each simultaneous run).
How to run each kind (browsers, connectors, GTK): `docs/DESARROLLO.md`. Always: `/usr/bin/python3 -m py_compile aura/*.py`,
`test_engine_latency.py` (prompt and tool specs within budget), `test_gtk_threads.py`. Tests set `AURA_DB` to a temp file and
use fake CLIs and servers: never the real DB, accounts, browser profiles or running browsers.

## Restart (only when the user asks)
`aura/restart_aura.sh`: compiles everything first, refuses on syntax errors, stops and relaunches the GTK app.
After changing her code use `restart_aura.sh --cuando-libre "what she says when she is back"`: she restarts herself when nobody
is talking (`reinicio.py`, the one path for improvements, «reiníciate» and Claude Code). Exit 3 = still busy, it will happen.
The menu launcher `~/.local/share/applications/aura.desktop` points at it (kept up to date by `self_locate()`).

## Delegation (mejoras.py) in one paragraph
Improvements of her own code (`mejora`): Claude Code, then Codex signed in with ChatGPT; Grok, `agy`… only if neither
can, and she says why (`SETTINGS["mejoras_con"]`, his rule; test_mejoras_orden.py). Other jobs (`encargo`): memberships
by fit and margin (Claude Code, Codex, Grok CLI, Antigravity `agy`), local ollama last (not used for code). `plan_delegation(text, kind)` picks provider, model,
effort, turns and read-only/edit mode from a capability table (`catalog()`, refreshed daily from the CLIs) and
the membership headroom (`usage()`): a membership at >= 90 % is avoided while another has margin. Every decision
and every sub-agent step is an event in the store. Artemis's own code is snapshotted before a run and restored if
it does not compile or its tests (`TEST: <cmd>` lines in the brief) fail. A job about Artemis's own code always
takes that path (never an empty work folder). The user's preferred agent (`delegar.preferido` in ui.json /
"prefiero Claude") wins unless it is at its limit; then the next one runs and Artemis says which and why.

Each improvement edits a private git copy (`~/.cache/aura/mejoras`, `AURA_MEJORAS_DIR`), and only its own changes are
merged into her code at the end, after compiling and testing; a conflict goes back to the agent. The agent talks to her
with `python3 "$AURA_MEJORAS" preguntar "…"` and `respuesta`; she (or he) writes to it with `encargo accion=decir`.
One conversation per matter: `decir` reaches the session that has the context, working or finished (`continuar()`:
`--resume` in the same folder; a new job row with `sigue` and the same `raiz`). A request written as a list has parts,
told one by one (`parte N "…"`); three or more are split into subagents. Before a change is put in place the copy is
brought up to her code of now and tested again there (`_al_dia`, `_entregar`; the agent leaves its tests in
`.git/aura-pruebas`); what never got in is kept as `parches/<m5>.patch`. No internet, a busy service or a membership
that renews soon are waited for (`_pausa`). Test: test_mejoras_sesion.py.
Queue and retries: `max_jobs`, `max_tries`, `lock_wait_min` in `mejoras.SETTINGS`. Test: test_mejoras_ciclo.py.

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
