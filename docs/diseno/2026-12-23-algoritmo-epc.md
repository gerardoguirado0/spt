# Algoritmo EPC: diseño y plan

**Para qué:** un solo algoritmo para fútbol, tenis, NFL, NBA y MLB que busca precio con valor, liquida sus picks y aprende de ellos.

## Reglas
- Mercados: ML, spread, totales y props. Momio de -200 (1.50) o mejor.
- Pick de valor: EV ajustado de 3% o más (props, 5%). ¼ Kelly, tope 1.5u (props 0.75u), 2u por partido.
- Pick de análisis: EV de -3% a +3%, argumento deportivo escrito, máximo 0.5u y 3 al día. Se mide aparte.
- EV de más de 15%: se descarta; casi siempre es una cuota vieja o mal emparejada.
- Prueba de calibración: con peso 0 al modelo, la probabilidad EPC es exactamente la del mercado.
- Todo corre en papel hasta tener 100 picks de valor con CLV y una media positiva significativa.
- Meta de yield: 10%. Es una meta, no una garantía.

## Enfoques considerados
1. Solo comparar casas: robusto, pero no aprende de deporte.
2. Solo modelo propio: el mercado suele ser mejor; genera valor falso.
3. **Elegido:** mercado sin margen como ancla y modelo propio con un peso que se aprende.

## Aprendizaje
1. *Peso del modelo* por deporte (margen y total): regresión con prior sobre TODOS los partidos vistos, no solo los apostados.
2. *Confianza* por segmento (deporte × mercado): CLV obtenido contra EV prometido; encoge el EV.
3. *Stake*: medio stake con CLV negativo (n≥25); pausa con CLV claramente negativo (n≥50). Un segmento pausado sigue en papel con stake 0 y puede volver.
Nunca se sube stake por racha.

## Piezas
`mat.py` cuotas y distribuciones · `modelos.py` ratings · `fuentes.py` ESPN, MLB, nflverse · `oddsapi.py` cuotas y presupuesto · `mercado.py` precio justo y candidatos · `props.py` · `aprende.py` liquidación y ajuste · `motor.py` corrida · `panel.py` tablero y CSV · `prueba.py` prueba histórica

## Límites conocidos
- Plan gratis: 500 créditos al mes, unos 16 al día. Una consulta por liga al día y props de un partido al día como máximo.
- Props: máximo 4 al día. Se descarta el lado que contradicen las noticias: jugador en el reporte de lesiones, compañero clave recién fuera o cambio fuerte de minutos.
- Yardas por recepción y carrera (NFL): se modela la raíz de las yardas y se cuentan los ceros de quien jugó (snaps de nflverse). Calibración: `python -m epc.prueba_yardas`.
- Ganador, hándicap y total (NBA, NFL): si puede faltar un titular de 32+ minutos o el quarterback, el modelo no opina y solo se comparan casas. Medición: `python -m epc.prueba_bajas`. Fútbol y tenis no tienen reporte de lesiones gratis.
- Compañero en duda (Questionable, Day-To-Day): cuenta igual que una baja en el filtro de props.
- Regresos: si vuelve una figura (NBA 26+ minutos con 3 o más faltas en los últimos 10; NFL receptor o corredor clave que faltó al último), no se juega el "más de" de sus compañeros. El modelo de NBA tampoco opina si puede volver un titular de 32+ minutos tras 5 o más partidos seguidos fuera. Medición: `python -m epc.prueba_regresos`.
- El CLV se mide contra DraftKings (ESPN, gratis). Tenis y props no tienen cierre: ahí se aprende solo del resultado, más lento.
