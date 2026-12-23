# Resultados del banco de pruebas

Cada corrida de `aura/banco/correr.py` deja aquí dos archivos (no se suben a git, salvo este README):

- `<fecha>_<modo>_<sistema>.json`: todo, tarea por tarea (cada llamada a herramienta con sus argumentos, tiempo y
  resultado; cada llamada al modelo sumada; la verificación).
- `<fecha>_<modo>_<sistema>.md`: el resumen en tablas, las tareas más lentas y la comparación con otros agentes.

`modo` es `seco` (modelo de mentira con guion: gratis, tokens estimados, sin latencia del modelo; prueba el banco y
mide lo que cuestan las herramientas) o `real` (DeepSeek de verdad: los números que cuentan).

## Métricas (por tarea) y cómo se miden

| métrica | qué es | de dónde sale |
|---|---|---|
| `exito` | se cumplió todo lo que la tarea exige | los verificadores de `tareas.jsonl` (`verificar.py`): estado real de la app de prueba (`estado.json` que ella escribe), archivos de la carpeta temporal, lo que recibió el servidor web local, la pestaña delante del navegador de prueba, los recuerdos de la base de datos, el portapapeles y la respuesta final |
| `tiempo_s` | desde que se entrega la petición al motor hasta la respuesta final | reloj monótono: `Engine.submit()` → `Task.ended` (lo marca el planificador justo después del evento `done`) |
| `primera_accion_s` | hasta que empieza la primera herramienta | la guardia envuelve `desktop.run` y anota el inicio de cada llamada |
| `primer_token_s` | hasta el primer token del modelo (o la primera respuesta solo con herramientas) | `Task.t_first` del motor |
| `llm.llamadas` | llamadas al modelo | eventos `llm_call` del store (una por llamada) |
| `llm.entrada / cache / salida` | tokens de entrada, de ellos servidos de la caché del proveedor, y de salida | los mismos eventos (`in`, `hit`, `out`, del `usage` que devuelve el proveedor); `llm.motor_usage` es la suma que lleva el propio motor, para comprobar. En seco son estimaciones (caracteres/3,5 con la caché de prefijo simulada) |
| `llm.coste_usd` | coste estimado | `engine.cost_of()` con `engine.PRICES` (el precio por millón de tokens del modelo) |
| `llm.ms` | tiempo total esperando al modelo | suma de `ms` de los `llm_call` |
| `herramientas.total / fallidas` | llamadas a herramientas y cuántas devolvieron `ok: false` | la guardia |
| `herramientas.bloqueadas / emuladas` | las que el banco no dejó salir de lo suyo, y las que hizo por su cuenta (abrir un archivo en el visor de prueba, abrir una página en el navegador de prueba, una notificación sin sonido) | la guardia (`guardia.py` explica cada regla) |
| `herramientas.capturas` | llamadas a `ver_pantalla` (capturas de pantalla, de pago) | la guardia; por defecto se bloquean (se cuentan igual): `--permitir-capturas` las deja en ventanas de prueba |
| `herramientas.ms`, `mas_lenta` | tiempo total en herramientas y la más lenta | la guardia |
| `resto_s` | tiempo que no es ni modelo ni herramientas (motor, foto del escritorio, esperas) | `tiempo_s − llm.ms − herramientas.ms` (en tareas con varias peticiones en paralelo puede ser negativo) |
| `una_llamada` | la tarea se cerró en una sola llamada al modelo (acción + respuesta corta juntas) | evento `one_call` del store |
| `aprobaciones` | veces que el motor pidió confirmación (el banco dice que sí; la guardia ya filtró) | callback `confirm` |
| `snapshot_chars` | tamaño del estado del escritorio que va en cada petición | `len(desktop.snapshot())` al empezar (en Windows incluye las ventanas del usuario: varía entre corridas) |
| `historia_msgs` | mensajes de historia antes de la petición (debe ser 0: cada tarea empieza limpia) | `Task.messages` |
| `respuesta` | lo que Artemis diría | `Task.result` |

El resumen da aciertos, mediana de tiempo, media de llamadas y de tokens por tarea, coste total y capturas, por
categoría y en total. Las tareas de preparación (una tarea que otra necesita antes, p. ej. guardar un recuerdo) se
corren pero no cuentan en el resumen.

## Qué no mide (todavía)

- La voz (oído, transcripción, voz de respuesta): el banco entra por texto, como si la transcripción fuese perfecta.
- La latencia real del modelo en modo seco.
- Comparaciones con otros agentes sobre las mismas tareas: `referencias.json` solo guarda cifras publicadas con fuente.
