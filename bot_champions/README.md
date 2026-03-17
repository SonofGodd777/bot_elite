# Bot Champions Lab

Bot paralelo y más pequeño para depurar solo `Champions League` sin tocar el flujo del bot normal.

## Objetivo de esta versión

- aislar errores con menos partidos
- trabajar solo prepartido
- reutilizar el motor útil del proyecto principal
- dejar el bot grande en pausa

## Token recomendado

En `.env` agrega un token propio:

```env
TELEGRAM_TOKEN_CHAMPIONS=tu_token_nuevo
```

Si no existe, usará `TELEGRAM_TOKEN` como fallback temporal.

## Ejecutar

Desde la raíz del proyecto:

```powershell
python bot_champions\bot.py
```

## Flujo actual

1. `Champions hoy`
2. `Champions mañana`
3. elegir partido
4. ver análisis
5. opcional: `Ver reporte`

## Qué reutiliza

- `scripts/sportmonks.py`
- `scripts/ai_engine.py`

## Qué NO toca

- el menú del bot normal
- live
- combinadas
- francotirador
