"""¿Qué pasa cuando vuelve una figura? python -m epc.prueba_regresos nba 2025-10-01 2026-04-20

Referencia dic-2026. NBA 2025-26: sus compañeros anotan -1.13 ± 0.17 puntos contra su promedio el día del regreso y
-0.81 ± 0.11 mientras el promedio aún trae juegos sin la figura (sin regreso, +0.25 ± 0.09). Modelo de equipos tras 5 o
más ausencias seguidas: +3.68 ± 2.39 (32 casos: indicio, no prueba). NFL 2024-26, yardas por recepción: -3.38 ± 1.03
contra -1.42 ± 0.43. Regreso del quarterback: +1.06 ± 2.03, sin efecto claro.

Usa la misma función que el algoritmo (props.vuelven)."""
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from . import props
from .fuentes import LIGAS, historia
from .modelos import Equipos


def resumen(l):
    n, m = len(l), sum(l) / len(l)
    return f"n {n}, {m:+.2f} ± {math.sqrt(sum((x - m) ** 2 for x in l) / max(n - 1, 1) / n):.2f}"


def main(liga, desde, hasta, cajas=None):
    dep = LIGAS[liga][0]
    js = sorted((r for r in historia(liga) if r["f"] < hasta), key=lambda r: r["f"])
    dentro = [r for r in js if r["f"] >= desde]
    if cajas is None:
        with ThreadPoolExecutor(8) as x:
            cajas = dict(zip((r["id"] for r in dentro), x.map(lambda r: props.caja(liga, r["id"]), dentro)))
    if dep == "nfl":
        props.pon_ceros(dentro, cajas)
    m, juegos, res = Equipos(dep), {}, {}
    for r in js:
        c = cajas.get(r["id"])
        if c:
            a, b = m.predice(r)
            for eq, s in ((r["l"], 1), (r["v"], -1)):
                hoy, g = {j: d for j, d in c.items() if d.get("_eq") == eq}, juegos.setdefault(eq, [])
                if len(g) >= 10 and hoy:
                    props.plantel = lambda *_: {j: j for j in hoy}  # solo cuentan los que de verdad jugaron
                    v = props.vuelven(liga, eq, g, {})
                    if dep == "nba":
                        x = max((x["seguidas"] for x in v if x["prom"] >= 32), default=0)
                        res.setdefault(("modelo de equipos", "regreso tras 5 o más" if x >= 5 else "resto"), []).append(s * ((r["gl"] - r["gv"]) - (a - b)))
                    k = "regresa hoy" if any(x["seguidas"] for x in v) else "ya había vuelto" if v else "sin regreso"
                    for j, d in hoy.items():
                        if any(x["j"] == j for x in v):
                            continue
                        for st, base in (("player_points", 8),) if dep == "nba" else ((y, 15) for y in props.YARDAS):
                            u = [x[j].get(st, 0) for x in g[-10:] if j in x]
                            if len(u) >= 5 and sum(u) / len(u) >= base:
                                res.setdefault((st, k), []).append(d.get(st, 0) - sum(u) / len(u))
                juegos[eq].append(hoy)
        m.aprende(r)
    for k, l in sorted(res.items()):
        print(*k, resumen(l), sep=" | ")


if __name__ == "__main__":
    main(*sys.argv[1:4])
