# Algoritmo EPC

Un solo algoritmo para fútbol, tenis, NFL, NBA y MLB. Compara casas con The Odds API, mezcla el precio justo con un modelo propio, publica picks en papel, los liquida y ajusta sus pesos con cada resultado.

**Meta de yield: 10%. Es una meta, no una garantía.** Diseño y reglas: [docs/diseno](docs/diseno/2026-12-23-algoritmo-epc.md).

## Puesta en marcha
1. *Settings → Secrets and variables → Actions → New repository secret*: nombre `ODDS_API_KEY`, valor tu clave.
2. *Settings → Pages*: rama `main`, carpeta `/docs`. El tablero queda en `https://gerardoguirado0.github.io/spt/`.
3. *Actions → Algoritmo EPC → Run workflow* para la primera corrida. Después corre solo cada hora.

## Uso local
```
python -m epc              # corrida completa (usa ODDS_API_KEY)
python -m epc --sin-odds   # sin gastar créditos
python -m epc.prueba nfl   # prueba histórica: nfl, nba, mlb, atp, wta
python -m pytest tests
```
Solo necesita Python 3.12 (y pytest para las pruebas).

## Ajustes
Todo está en `config.json`: EV mínimo, topes, casas, ligas y hora. Con un plan de pago no hay que tocar código: el presupuesto se reparte solo y alcanza para más ligas y props.

`docs/picks.csv` se puede importar en la página El Pick Club (Ajustes y datos → Importar respaldo).

## Picks de análisis
`data/analisis.json` es una lista `[{"id": "<id de data/tablero.json>", "argumento": ["…", "…"], "stake": 0.5}]`. Se aceptan con EV de -3% a +3%, momio de -200 o mejor y al menos 2 argumentos.

+18. Información y entretenimiento, sin garantía de ganancia. Juega con responsabilidad.
