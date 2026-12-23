# Para quien mantiene la versión de Windows

La versión de Windows partió de la **2.1.0** de este repositorio (`0029cd4`). Aquí está lo que falta y cómo traerlo.

## 1. Unir

En un worktree nuevo y limpio del repositorio de Windows, con una rama nueva:

```
git clone https://github.com/Bizzgrowth/Artemis
python Artemis/docs/windows/unir.py <carpeta del worktree>
```

No sube nada ni cambia de rama. Ensayado el 2026-12-23 contra `9fd54bb`: 100 archivos se unen solos, 13 son nuevos y quedan
21 con choques (57 sitios), casi todos en `aura_app.py`, `engine.py` y `ear_worker.py`. Al resolver, gana lo de Windows
donde es específico de Windows y lo de aquí en lo demás.

**No renombrar:** la carpeta `aura/`, `%APPDATA%\Aura`, `%LOCALAPPDATA%\Aura`, el acceso directo, las claves de la bóveda, el
repositorio de Windows ni las direcciones `…github.io/Aura` (Google y Shopify apuntan ahí). Con otro nombre arrancaría sin
su memoria, sus ajustes ni sus cuentas. El script ya las respeta y avisa si alguna cambió.

## 2. Qué trae

| Versión | Qué cambia |
|---|---|
| 2.2.0 | Se llama **Artemis** («Aura» sigue despertándola). Tus palabras en vivo mientras hablas (`dictado.py`), guías por aplicación (`guias.py`), nombre reconocido por cómo suena (`nombre.py`) |
| 2.2.1–2.2.3 | Apagar la voz la calla de verdad; sabe su versión y por qué no se la oye; reiniciarse no abre su menú |
| 2.3.0 | Guías que le preguntan al programa qué cambió; espera la respuesta de una página con consola (extensión 1.5.2) |
| 2.3.1 | Contesta en el idioma en que le hablan aunque la frase nombre un programa |
| 2.4.0 | Recados a otra IA: ver abajo |

## 3. Escribir de nuevo en los archivos de Windows

La unión no puede tocar lo que solo existe en Windows. De la 2.4.0 falta:

- `desktop_windows.py`: `terminales()` → lista de `(xid, título)` de las ventanas de terminal, como en `desktop.py`. Sin ella, el
  mensaje a la terminal que él abrió falla.
- `desktop_windows.py`, `terminal_escribir`: al acabar bien, si `canal.es_agente(título)` y el texto no empieza por `!` ni `/`,
  devolver `canal.ENTREGADO`. Sin eso puede enviar dos veces lo mismo.
- `desktop_comun.py`, `tool_class`: `agente_terminal` con `modo=decir`, sin `id` y sin terminales propias abiertas es `hands` (teclea).
- `ui_qt/`: el texto en vivo de `dictado.py` y el nombre nuevo en la bandeja, el menú y Ajustes.
- La fila de una pestaña de Windows Terminal: comprobar que su título es el de la sesión (`✳ …`); `es_agente` se fía de él.

## 4. El fallo que hay que cerrar

«Escríbele a Claude, en la terminal, que mueva esas tareas a En curso» se escribió **palabra por palabra**, y antes salieron
varios diálogos de permiso.

- **Permisos: reproducido y arreglado aquí.** El mensaje se juzgaba como un comando de consola y cada intento preguntaba: de 2 a 4
  permisos por mensaje. Ahora, uno en modo manual y ninguno en normal ni auto (`tasks.classify`).
- **Copia literal: no reproducida.** Con el modelo real, ni aquí ni con el código 2.2.0 de Windows. Hay un seguro en
  `engine._one_tool` (`canal.copia_literal`), pero la causa hay que buscarla en ese PC:
  1. ¿Qué versión está **corriendo**? Si se presenta como Aura, compara el proceso con el repositorio: puede ser un código más viejo.
  2. Busca esa frase en su registro (`events` de `aura.db`): qué herramienta escribió el texto y con qué argumentos.
  3. ¿En qué modo está (`modo` en `ui.json`: manual, normal o auto)? De fábrica es manual, que pregunta casi todo.
  4. ¿Eran diálogos de ella, de Claude Code o del Control de cuentas de Windows? Cada uno se arregla en un sitio distinto.

## 5. Comprobar

- `aura/tests/test_recados.py`, sin modelo ni ventanas.
- `aura/tests/agente_recados.py "la orden"` usa el modelo real (céntimos) con un escritorio simulado y enseña qué habría escrito y
  qué permisos habría pedido. Fuera de Linux hay que quitar la comprobación de `XDG_RUNTIME_DIR` y apuntar `AURA_DB` a una base temporal.
- En la terminal de verdad: el mensaje sale una vez, redactado para quien lo lee, con un permiso como mucho.
