# Desarrollo

Lee antes [AGENTS.md](../AGENTS.md): el mapa del código y sus reglas.

## Pruebas

Se ejecutan **aisladas**: pantalla virtual, bus de sesión, configuración y datos propios, sin claves ni sonido. Nunca sobre tu
escritorio real ni con tus perfiles de navegador.

```sh
aura/tests/aislado.sh 1 /usr/bin/python3 aura/tests/test_correccion.py
```

El número elige la pantalla; usa uno distinto para cada prueba simultánea. `LIMITE=<segundos>` cambia el tiempo máximo.
Necesita `xvfb`, `metacity` y `dbus-run-session`. No lances más de tres pruebas con navegador a la vez: con el equipo cargado
fallan sin motivo.

| Qué | Cómo |
|---|---|
| Navegadores | `aislado.sh 1 env AURA_TEST_ONLY=brave /usr/bin/python3 aura/tests/test_navegadores_mapa.py` (también `chrome`, `firefox`, y los modos `-video`, `-cierre`, `-inco`) |
| Sonido | `aislado.sh 1 env AURA_TEST_ONLY=brave /usr/bin/python3 aura/tests/test_sonido.py`, con su propio servidor de sonido |
| El agente entero | `aura/tests/agente_real.py`: motor, modelo de verdad y navegador en páginas locales. Gasta de tu clave |
| Conectores | `aislado.sh 1 aura/tests/con_llavero.sh /usr/bin/python3 aura/tests/test_conectores.py` (servidores simulados) |
| Con pantalla propia (GTK) | `aislado.sh 1 env _MUDA=1 /usr/bin/python3 aura/tests/test_gtk_threads.py` |
| Siempre | `test_engine_latency.py` (tamaño de las instrucciones) y `test_gtk_threads.py` (hilos) |

Una prueba que abra un navegador debe pasarle su propio `--user-data-dir`. Ninguna debe cerrar procesos por nombre ni enviar
correos de verdad.

## Hacer un cambio

1. Toma el candado: `python3 aura/mejoras.py lock <tu-nombre> 30 "qué vas a hacer"`.
2. Arregla la causa, no el caso. Debe servir para cualquier app, navegador, idioma y persona.
3. Añade o amplía su prueba y ejecuta las que toque.
4. Anótalo en `aura/CAMBIOS.md`. La cabecera `## X.Y.Z · AAAA-MM-DD` es la versión de Artemis: Z para arreglos, Y para funciones.
   Artemis lee ese archivo para saber qué puede hacer.
5. Reinicia sin cortar a nadie: `aura/restart_aura.sh --cuando-libre "lo que dirá al volver"`.
6. Suelta el candado: `python3 aura/mejoras.py unlock <tu-nombre>`.

## Extensión del navegador

El código está una sola vez en `aura/browser_ext/`; `python3 aura/browser_build.py` genera las versiones de Chromium y Firefox en
`dist/`. Sube `version` en `manifest.json` con cada cambio. Los textos para las tiendas están en `aura/browser_ext/tienda/`.

## Qué no va al repositorio

`.env`, `conectores_clientes.json`, bases de datos, registros, audios, y direcciones, nombres o conversaciones reales. En las
pruebas usa datos inventados.
