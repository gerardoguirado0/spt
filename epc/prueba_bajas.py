"""Error del modelo de NBA cuando falta un titular: python -m epc.prueba_bajas 2025-10-01 2026-07-01

Referencia dic-2026 (2025-26, 2,464 equipos-partido): sin baja de 32+ min, +0.47 ± 0.32 puntos; con ella, de -1.1 a -1.9.
En NFL (2025-26): quarterback distinto al habitual, -2.4 ± 1.1; receptores clave fuera, sin efecto."""
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from . import props
from .fuentes import historia
from .modelos import Equipos


def main(desde, hasta):
    js = sorted((r for r in historia("nba") if r["f"] < hasta), key=lambda r: r["f"])

    def baja(r):
        try:
            return r["id"], props.caja("nba", r["id"])
        except RuntimeError:
            return r["id"], {}
    with ThreadPoolExecutor(8) as x:
        cajas = dict(x.map(baja, [r for r in js if r["f"] >= desde]))
    m, ult, res = Equipos("nba"), {}, {}
    for r in js:
        c = cajas.get(r["id"])
        if c:
            a, b = m.predice(r)
            for eq, s in ((r["l"], 1), (r["v"], -1)):
                hoy, g = {j for j, d in c.items() if d.get("_eq") == eq}, ult.get(eq, [])[-10:]
                if len(g) >= 6 and hoy:
                    mins = {}
                    for d in g:
                        for j, x in d.items():
                            mins.setdefault(j, []).append(x)
                    top = max((sum(v) / len(v) for j, v in mins.items() if j not in hoy and len(v) >= .2 * len(g)), default=0)
                    k = "32 o más" if top >= 32 else "28 a 32" if top >= 28 else "24 a 28" if top >= 24 else "menos de 24"
                    res.setdefault(k, []).append(s * ((r["gl"] - r["gv"]) - (a - b)))
                ult.setdefault(eq, []).append({j: d.get("_min", 0) for j, d in c.items() if d.get("_eq") == eq})
        m.aprende(r)
    for k, l in sorted(res.items()):
        mu = sum(l) / len(l)
        print(f"minutos del mejor ausente {k}: n {len(l)}, error {mu:+.2f} ± {math.sqrt(sum((x - mu) ** 2 for x in l) / (len(l) - 1) / len(l)):.2f} puntos")


if __name__ == "__main__":
    main(*sys.argv[1:3])
