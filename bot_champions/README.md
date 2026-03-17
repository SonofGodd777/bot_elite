# Bot Champions Lab

Laboratorio aislado para reconstruir el bot alrededor de un canon de mercados.

## Objetivo

Primero resolver semantica:

- distinguir `Partido` vs `Local` vs `Visitante` vs `1T/2T`
- dejar de depender del reporte de texto como nucleo
- mostrar raw market + parser canonico antes de meter IA

## Estructura

- `core/`: enums, modelos y config
- `providers/`: acceso a API-Football, FotMob y BetPlay
- `parsers/`: traduccion de JSON crudo a `MarketPick`
- `analysis/`: construccion de contexto estructurado
- `presentation/`: renderer Telegram
- `app/`: orquestacion del flujo

## Uso

```powershell
python bot_champions\bot.py
```

## Nota

La primera version del laboratorio prioriza auditoria y semantica.
No busca vender picks finales hasta que el parser y el contexto esten estables.
