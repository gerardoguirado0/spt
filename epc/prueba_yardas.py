"""Calibración del modelo de yardas, partido por partido y solo con datos anteriores: python -m epc.prueba_yardas

Línea sintética = mediana reciente del jugador (x0.8, x1, x1.2). No mide ganancia contra líneas reales."""
import math
from concurrent.futures import ThreadPoolExecutor
from . import props
from .fuentes import historia


def main():
    js = sorted((r for r in historia("nfl") if r["f"] > max(x["f"] for x in historia("nfl"))[:4] + "-08"), key=lambda r: r["f"])
    with ThreadPoolExecutor(8) as x:
        cajas = dict(zip([r["id"] for r in js], x.map(lambda r: props.caja("nfl", r["id"]), js)))
    js = [r for r in js if props.jugaron(r)]
    props.pon_ceros(js, cajas)
    hist, res = {}, {}
    for r in js:
        for j, d in cajas[r["id"]].items():
            for m in props.YARDAS:
                h = hist.setdefault((m, j), [])
                v = h[-10:]
                if len(v) >= 5:
                    q = (sorted(v)[len(v) // 2] + sorted(v)[(len(v) - 1) // 2]) / 2
                    if q >= 4:
                        for f in (.8, 1, 1.2):
                            ln = math.floor(q * f) + .5
                            res.setdefault((m, "menos de 25" if q < 25 else "25 o más"), []).append((props.prob_over(m, v, ln), d[m] > ln))
                h.append(d[m])
    for k, l in sorted(res.items()):
        n = len(l)
        print(*k, f"| n {n} | modelo {sum(p for p, _ in l) / n:.1%} | real {sum(z for _, z in l) / n:.1%} | logloss {-sum(math.log(p if z else 1 - p) for p, z in l) / n:.4f} (moneda 0.6931)")


if __name__ == "__main__":
    main()
