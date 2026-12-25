"""Liquida picks y ajusta el sistema con sus propios resultados."""
import math
from . import mat
from .oddsapi import limpia

W0 = {"nfl": .08, "nba": .10, "mlb": .10, "futbol": .06, "tenis": .06, "props": .10}  # peso inicial del modelo (ver prueba.py)
DE_W0 = .08   # duda sobre ese peso: cuánto se deja convencer por los datos
RUIDO = {"nfl": (12.4, 13.0), "nba": (13.0, 18.0), "mlb": (4.5, 4.45), "futbol": (1.65, 1.65)}


def liquida(p, gl, gv):
    """Unidades por unidad apostada (sin contar stake) y estado."""
    m, lado, ln = p["mercado"], p["lado"], p["linea"]
    if m == "ml":
        gana = {"local": gl > gv, "visita": gv > gl, "empate": gl == gv}[lado]
        if not gana and gl == gv and p["dep"] in ("nfl", "nba", "mlb"):
            return 0.0, "push"
        w, l = (1, 0) if gana else (0, 1)
    else:
        x = {"local": gl - gv, "visita": gv - gl, "over": gl + gv, "under": -(gl + gv)}[lado]
        w, l = mat.parte(x + (-ln if lado == "over" else ln))
    r = w * (p["cuota"] - 1) - l
    return r, "ganada" if r > 0 else "perdida" if r < 0 else "push"


def liquida_prop(p, caja):
    d = caja.get(limpia(p["jugador"]))
    if d is None:
        return 0.0, "anulada"
    x = d.get(p["prop"], 0.0)
    w, l = mat.parte((x - p["linea"]) * (1 if p["lado"] == "over" else -1))
    r = w * (p["cuota"] - 1) - l
    return r, "ganada" if r > 0 else "perdida" if r < 0 else "push"


def _bayes(pares, ruido, w0):
    """Regresión con prior: pares (modelo - mercado, resultado - mercado)."""
    a = sum(d * e for d, e in pares) / ruido ** 2 + w0 / DE_W0 ** 2
    b = sum(d * d for d, _ in pares) / ruido ** 2 + 1 / DE_W0 ** 2
    return {"w": round(min(max(a / b, 0), .6), 4), "de": round(1 / math.sqrt(b), 4), "n": len(pares)}


def pesos(libro, picks):
    """Peso del modelo por deporte, con todos los partidos vistos (apostados o no)."""
    out = {}
    for dep, (rm, rt) in RUIDO.items():
        f = [r for r in libro if r["dep"] == dep and "rm" in r and not r.get("baja")]  # sin partidos donde el modelo no opinó
        out[dep] = {"margen": _bayes([(r["mm"] - r["km"], r["rm"] - r["km"]) for r in f], rm, W0[dep]),
                    "total": _bayes([(r["mt"] - r["kt"], r["rt"] - r["kt"]) for r in f], rt, W0[dep])}
    # en probabilidades: resultado - p ≈ w · (logit modelo - logit mercado) · p(1-p)
    def binario(tr, w0):
        ps = [((mat.logit(pm) - mat.logit(pk)) * math.sqrt(pk * (1 - pk)), (y - pk) / math.sqrt(pk * (1 - pk))) for pm, pk, y in tr]
        return _bayes(ps, 1.0, w0)
    t = binario([(r["pm"], r["pk"], r["y"]) for r in libro if r["dep"] == "tenis" and "y" in r], W0["tenis"])
    out["tenis"] = {"margen": t, "total": t}
    pr = [(p["p_modelo"], p["p_mercado"], 1 if p["estado"] == "ganada" else 0) for p in picks if p["mercado"] == "props" and p.get("p_modelo") and p["estado"] in ("ganada", "perdida")]
    w = binario(pr, W0["props"])
    out["props"] = {"margen": w, "total": w}
    return out


def segmentos(picks):
    """Confianza, factor de stake y estado de cada deporte × mercado."""
    g = {}
    for p in picks:
        if p["tipo"] == "valor" and p["estado"] in ("ganada", "perdida", "push"):
            g.setdefault(f"{p['dep']}|{p['mercado']}", []).append(p)
    out = {}
    for k, ps in g.items():
        con = [p for p in ps if p.get("clv") is not None]
        s = {"n": len(ps), "n_clv": len(con), "confianza": 1.0, "factor": 1.0, "pausa": False, "motivo": ""}
        # el cierre dice más con menos muestra; sin cierre se usa el resultado, que tarda más
        xs, prior = ([p["clv"] for p in con], 30) if len(con) >= len(ps) / 2 else ([p["por_u"] for p in ps], 250)
        evs = [p["ev"] for p in (con if prior == 30 else ps)]
        me = sum(evs) / len(evs)
        s["confianza"] = round(min(max((prior * me + sum(xs)) / (prior * me + sum(evs)), 0), 1), 3) if me > 0 else 1.0
        n = len(xs)
        if n >= 2:
            m = sum(xs) / n
            ee = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1) / n)
            corto, largo = (25, 50) if prior == 30 else (100, 200)
            que = "CLV" if prior == 30 else "yield"
            if n >= largo and m + ee < 0:
                s.update(pausa=True, factor=0.0, motivo=f"{que} de {m:+.1%} en {n} picks")
            elif n >= corto and m < 0:
                s.update(factor=.5, motivo=f"{que} de {m:+.1%} en {n} picks: medio stake")
        out[k] = s
    return out


def resumen(ps):
    f = [p for p in ps if p["estado"] in ("ganada", "perdida", "push")]
    ap = sum(p["stake"] for p in f if p["estado"] != "push")
    u = sum(p["unidades"] for p in f)
    c = [p["clv"] for p in f if p.get("clv") is not None]
    r = {"n": len(f), "g": sum(p["estado"] == "ganada" for p in f), "p": sum(p["estado"] == "perdida" for p in f), "e": sum(p["estado"] == "push" for p in f),
         "apostado": round(ap, 2), "u": round(u, 2), "yield": round(u / ap, 4) if ap else None, "n_clv": len(c), "clv": round(sum(c) / len(c), 4) if c else None}
    if ap and len(f) > 1:
        y = u / ap
        r["error"] = round(1.96 * math.sqrt(sum((p["unidades"] - y * p["stake"]) ** 2 for p in f if p["estado"] != "push")) / ap, 4)
    return r


def validado(picks):
    """Listo para dinero real: 100 picks de valor con CLV y media positiva con ~95% de seguridad."""
    c = [p["clv"] for p in picks if p["tipo"] == "valor" and p.get("clv") is not None and p["estado"] in ("ganada", "perdida", "push")]
    if len(c) < 100:
        return False, f"Faltan {100 - len(c)} picks con cuota de cierre"
    m = sum(c) / len(c)
    ee = math.sqrt(sum((x - m) ** 2 for x in c) / (len(c) - 1) / len(c))
    return (True, f"CLV medio {m:+.1%} en {len(c)} picks") if m > 1.645 * ee else (False, f"El CLV medio ({m:+.1%}) aún no se distingue de la suerte")
