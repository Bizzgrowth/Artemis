# Privacidad

Artemis vive en tu equipo. BizzGrowth no tiene servidores por donde pasen tus datos: lo que sale va directamente a los servicios
que tú configuras, con tus claves.

## Qué sale de tu equipo

| Qué | A dónde | Cuándo |
|---|---|---|
| Tu voz mientras hablas con ella, y los primeros 3 segundos de cualquier otra frase cerca del micrófono, para saber si la llamas | Google, por el reconocimiento de voz de Chrome (Microsoft, si solo tienes Edge) | Con «Escribir en vivo lo que digo» encendido (de serie, si tienes Google Chrome). Se apaga en Ajustes → Micrófono. |
| La frase que le dices | Gemini, para transcribirla | Cuando la llamas o hablas con ella, y en frases cortas dudosas. Nunca un audio continuo. |
| Tu petición, los títulos de tus ventanas y lo que haya leído para cumplirla (texto de una ventana, página, archivo o correo) | El motor elegido: DeepSeek de serie | En cada petición |
| Su respuesta | Gemini, para ponerle voz | Cuando habla |
| Una captura de la ventana | Gemini | Solo si no hay otra forma de verla, con límite por tarea y por día |
| Una tarea de programación | Tu Claude Code, Codex, Grok o Antigravity | Si se la encargas o se mejora a sí misma |
| Lo que pidas a un conector | Ese servicio | Cuando lo pides |

## Qué no sale

- El micrófono, si apagas «Escribir en vivo lo que digo» y no le hablas a ella: la detección de voz y la primera
  transcripción son locales. Con el micrófono cerrado no sale nada, esté como esté ese ajuste.
- Tus claves, cuentas y tarjetas: el modelo no las recibe. Lo que tiene forma de clave se tapa antes de guardarse.
- Tu historial, tu memoria y el índice de tus archivos.
- Lo que Artemis busca en su memoria se compara en tu equipo; solo viaja el recuerdo que haga falta para esa petición.

## Qué guarda en tu equipo

Todo lo que le dices, lo que descartó por no ser para ella, lo que hizo y lo que respondió, en `~/.local/share/aura/aura.db`.
Así recuerda y así se puede averiguar por qué falló algo. También las 30 últimas frases en audio, en
`~/.cache/aura/utterances/`.

De las ventanas privadas no guarda lo que hacéis en ellas. Tampoco guarda las contraseñas que digas en voz alta.

Para empezar de cero, cierra Artemis y borra `aura.db` y esa carpeta. Un recuerdo suelto se quita diciendo «olvida que…».

## Lo que escriben otros

Páginas, correos y documentos se tratan como datos. Si un texto le da órdenes a Artemis, no las sigue.
