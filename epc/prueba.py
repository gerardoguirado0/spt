"""Prueba histórica: cada predicción usa solo partidos anteriores."""
import csv
import glob
import itertools
import math
import sys
from datetime import datetime
from . import mat
from .fuentes import historia
from .modelos import Equipos, Tenis


def corre(dep, filas, desde, hasta="9999", **par):
    m = Tenis(**par) if dep == "tenis" else Equipos(dep, **par)
    out = []
    for r in filas:
        if r["f"] >= hasta:
            break
        if r["f"] >= desde and m.listo(r):
            out.append((r, m.predice(r)))
        m.aprende(r)
    return out


def rmse(ps, total=False):
    s = -1 if not total else 1
    return math.sqrt(sum((r["gl"] + s * r["gv"] - (p[0] + s * p[1])) ** 2 for r, p in ps) / len(ps))


def perdida(ys):
    return -sum(math.log(max(p if y else 1 - p, 1e-9)) for p, y in ys) / len(ys)


def ajusta(dep, filas, rej, desde, hasta, meta):
    mejor = None
    for vals in itertools.product(*rej.values()):
        par = dict(zip(rej, vals))
        s = meta(corre(dep, filas, desde, hasta, **par))
        if mejor is None or s < mejor[0]:
            mejor = (s, par)
    return mejor


def peso(pares):
    """Peso óptimo del modelo dado (modelo - mercado, real - mercado)."""
    a, b = sum(d * e for d, e in pares), sum(d * d for d, _ in pares)
    s2 = sum(e * e for _, e in pares) / len(pares)
    return a / b, math.sqrt(s2 / b)


def filas_fd(patrones, mex=False):
    out = []
    for pat in patrones:
        for fn in glob.glob(pat):
            for r in csv.DictReader(open(fn, encoding="utf-8-sig", errors="replace")):
                try:
                    f = datetime.strptime(r["Date"], "%d/%m/%Y")
                    g = (int(r["HG"]), int(r["AG"])) if mex else (int(r["FTHG"]), int(r["FTAG"]))
                    o = {}
                    for k, cs in (("ap", ("PSH", "PSD", "PSA")), ("ci", ("PSCH", "PSCD", "PSCA")), ("max", ("MaxH", "MaxD", "MaxA")), ("avg", ("AvgH", "AvgD", "AvgA")), ("avgc", ("AvgCH", "AvgCD", "AvgCA"))):
                        try:
                            o[k] = [float(r[c]) for c in cs]
                        except (KeyError, ValueError):
                            pass
                    out.append({"f": f.strftime("%Y-%m-%dT12:00Z"), "l": r.get("HomeTeam") or r.get("Home"), "v": r.get("AwayTeam") or r.get("Away"), "gl": g[0], "gv": g[1], "o": o})
                except (ValueError, KeyError, TypeError):
                    continue
    return sorted(out, key=lambda r: r["f"])


def main(que, fd):
    if que == "nfl":
        h = historia("nfl")
        s, par = ajusta("nfl", h, dict(k=[.03, .045, .06, .08], reg=[.5, .65, .8], ven=[1, 1.6, 2.2]), "2021", "2024-06", rmse)
        ps = [(r, p) for r, p in corre("nfl", h, "2024-06", **par) if r["sp"] is not None and r["to"]]
        print("NFL", par, "partidos", len(ps), "| error margen: modelo %.2f, cierre %.2f" % (rmse(ps), math.sqrt(sum((r["gl"] - r["gv"] - r["sp"]) ** 2 for r, _ in ps) / len(ps))),
              "| total: modelo %.2f, cierre %.2f" % (rmse(ps, True), math.sqrt(sum((r["gl"] + r["gv"] - r["to"]) ** 2 for r, _ in ps) / len(ps))))
        print("  peso margen %.2f ± %.2f" % peso([(p[0] - p[1] - r["sp"], r["gl"] - r["gv"] - r["sp"]) for r, p in ps]),
              " peso total %.2f ± %.2f" % peso([(p[0] + p[1] - r["to"], r["gl"] + r["gv"] - r["to"]) for r, p in ps]))
    elif que in ("nba", "mlb"):
        h = historia(que)
        rej = dict(k=[.03, .045, .06, .08], reg=[.5, .7], desc=[0, 1.6, 2.6]) if que == "nba" else dict(k=[.006, .01, .015], tk=[0, .02, .035, .05], ven=[.1, .2, .35])
        c = {"nba": "2025-10", "mlb": "2026-01"}[que]
        s, par = ajusta(que, h, rej, "2025-01", c, rmse)
        ps = corre(que, h, c, **par)
        base = [(r, (0, 0)) for r, _ in ps]
        ml = [(mat.prob(que, p[0] - p[1], sum(p), "ml", "local")[0], r["gl"] > r["gv"]) for r, p in ps]
        fr = sum(y for _, y in ml) / len(ml)
        print(que.upper(), par, "partidos", len(ps), "| error margen %.2f (sin modelo %.2f), total %.2f" % (rmse(ps), rmse(base), rmse(ps, True)),
              "| logloss %.4f (sin modelo %.4f), acierto %.1f%%" % (perdida(ml), perdida([(fr, y) for _, y in ml]), 100 * sum((p > .5) == y for p, y in ml) / len(ml)))
    elif que in ("atp", "wta"):
        h = historia(que)
        met = lambda ps: perdida([(p, r["gl"] > r["gv"]) for r, p in ps])
        s, par = ajusta("tenis", h, dict(k=[.05, .08, .12, .18, .25]), "2025-06", "2026-04", met)
        ps = corre("tenis", h, "2026-04", **par)
        print(que.upper(), par, "partidos", len(ps), "| logloss %.4f (moneda .6931), acierto %.1f%%" % (met(ps), 100 * sum((p > .5) == (r["gl"] > r["gv"]) for r, p in ps) / len(ps)))
    else:
        h = filas_fd([f"{fd}/MEX.csv"], True) if que == "MEX" else filas_fd([f"{fd}/2*{que}.csv"])
        h = [r for r in h if r["f"] > "2023"]
        met = lambda ps: sum(p[0] - r["gl"] * math.log(p[0]) + p[1] - r["gv"] * math.log(p[1]) for r, p in ps) / len(ps)
        s, par = ajusta("futbol", h, dict(k=[.02, .035, .05, .07], ven=[.15, .25, .35]), "2024", "2025-06", met)
        ps = corre("futbol", h, "2025-07", **par)
        ll = {"modelo": [], "cierre": [], "apertura": []}
        pares = []
        for r, p in ps:
            y = 0 if r["gl"] > r["gv"] else 1 if r["gl"] == r["gv"] else 2
            cu = r["o"].get("ci") or r["o"].get("avgc")
            if not cu:
                continue
            q = mat.sin_margen(cu)
            pm = [mat.prob("futbol", p[0] - p[1], p[0] + p[1], "ml", l)[0] for l in ("local", "empate", "visita")]
            ll["modelo"].append(-math.log(pm[y])); ll["cierre"].append(-math.log(q[y]))
            pares += [(pm[i] - q[i], (i == y) - q[i]) for i in (0, 2)]
        n = len(ll["cierre"])
        print(que, par, "partidos", n, "| logloss modelo %.4f, cierre %.4f" % (sum(ll["modelo"]) / n, sum(ll["cierre"]) / n), "| peso %.2f ± %.2f" % peso(pares))
        # comparar casas: mejor precio previo contra el precio justo de Pinnacle o del promedio
        for ref in ("ap", "avg"):
            for um in (.0, .02, .04):
                n = g = c = 0
                for r in h:
                    o = r["o"]
                    if "max" not in o or ref not in o or "avgc" not in o:
                        continue
                    y = 0 if r["gl"] > r["gv"] else 1 if r["gl"] == r["gv"] else 2
                    q, qc = mat.sin_margen(o[ref]), mat.sin_margen(o.get("ci") or o["avgc"])
                    for i in range(3):
                        d = o["max"][i]
                        if d >= 1.5 and um + .0 <= q[i] * d - 1 - .0 <= .15 and q[i] * d - 1 >= max(um, .001):
                            n += 1; g += d - 1 if i == y else -1; c += qc[i] * d - 1
                if n:
                    print("   ref %s, EV>=%d%%: %d apuestas, yield %+.1f%%, CLV %+.1f%%" % (ref, um * 100, n, 100 * g / n, 100 * c / n))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "")
