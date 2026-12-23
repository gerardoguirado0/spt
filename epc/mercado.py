"""Precio justo sin margen, mezcla con el modelo y candidatos de apuesta."""
from . import mat

BASE_TOTAL = {"nfl": 44, "nba": 226, "mlb": 8.8, "futbol": 2.7}
NOMBRE = {"ml": "Ganador", "spread": "Hándicap", "total": "Total", "props": "Prop"}


def consenso(por_casa, pesos, sin=None):
    """Promedio ponderado de precios sin margen. Exige 3 casas, o 2 si una es de referencia."""
    s, w, ref = None, 0, False
    n = 0
    for c, ds in por_casa.items():
        if c == sin or any(d is None or d <= 1 for d in ds):
            continue
        q = mat.sin_margen(ds)
        k = pesos.get(c, 1)
        s = [x * k for x in q] if s is None else [a + b * k for a, b in zip(s, q)]
        w, n, ref = w + k, n + 1, ref or c in pesos
    if n < 2 or (n < 3 and not ref):
        return None
    return [x / w for x in s]


def _lineas(libros, m):
    r = {}
    for c, b in libros.items():
        for ln, ds in b.get(m, {}).items():
            r.setdefault(ln, {})[c] = ds
    return r


def _ml(libros):
    r = {}
    for c, b in libros.items():
        if "ml" in b:
            r[c] = [x for x in b["ml"] if x is not None]
    n = max((len(v) for v in r.values()), default=0)
    return {c: v for c, v in r.items() if len(v) == n}


def dk_a_libro(dk):
    if not dk:
        return {}
    r = {}
    if dk.get("ml"):
        r["ml"] = [None if x is None else mat.dec(x) for x in dk["ml"]]
    if dk.get("spread"):
        r["spread"] = {dk["spread"][0]: [mat.dec(x) for x in dk["spread"][1:]]}
    if dk.get("total"):
        r["total"] = {dk["total"][0]: [mat.dec(x) for x in dk["total"][1:]]}
    return r


def implicito(dep, libros, pesos, una=False):
    """(margen, total) que explican las cuotas. una=True acepta una sola casa (cierre DraftKings)."""
    def q(pc):
        if una:
            return mat.sin_margen(next(iter(pc.values()))) if pc else None
        return consenso(pc, pesos)
    ln = _lineas(libros, "total")
    over = None
    if ln:
        t = max(ln, key=lambda k: len(ln[k]))
        x = q(ln[t])
        over = (t, x[0]) if x else None
    sp, loc = _lineas(libros, "spread"), None
    if dep in ("nfl", "nba") and sp:
        t = max(sp, key=lambda k: len(sp[k]))
        x = q(sp[t])
        loc = ("spread", x[0], t) if x else None
    if not loc:
        x = q(_ml(libros))
        if not x or (dep == "futbol" and len(x) != 3):
            return None
        loc = ("ml", x[0] / (x[0] + x[2]) if dep == "futbol" else x[0], 0)
    return mat.implica(dep, loc, over, BASE_TOTAL[dep])


def candidatos(dep, libros, modelo, pesos_m, pesos_c):
    """Todas las apuestas posibles con su probabilidad EPC.
    modelo: (margen, total) propio, prob. local en tenis, o None. pesos_m: {'margen': w, 'total': w}."""
    out = []
    mk = implicito(dep, libros, pesos_c) if dep != "tenis" else None
    mez = None
    if mk and modelo:
        mez = (mk[0] + pesos_m["margen"] * (modelo[0] - mk[0]), mk[1] + pesos_m["total"] * (modelo[1] - mk[1]))

    def delta(m, lado, ln):
        """Cuánto mueve el modelo al precio del mercado. Peso 0 => 0."""
        if not mez:
            return 0.0, 1.0
        a, acc = mat.prob(dep, *mez, m, lado, ln)
        return a - mat.prob(dep, *mk, m, lado, ln)[0], acc

    def mete(m, lado, ln, pc, i):
        # mejor precio entre casas; el precio justo excluye a la casa que lo ofrece
        mejor = None
        for c, ds in pc.items():
            if ds[i] is None or ds[i] <= 1:
                continue
            q = consenso(pc, pesos_c, sin=c)
            if not q:
                continue
            p = q[i]
            if dep == "tenis" and modelo is not None and m == "ml":
                pm = modelo if lado == "local" else 1 - modelo
                p = mat.expit(mat.logit(p) + pesos_m["margen"] * (mat.logit(pm) - mat.logit(p)))
                acc = 1.0
            elif dep == "tenis":
                acc = 1.0
            else:
                d, acc = delta(m, lado, ln)
                p = min(max(p + d, .005), .995)
            e = mat.ev(p, ds[i], acc)
            if mejor is None or e > mejor["ev"]:
                mejor = {"mercado": m, "lado": lado, "linea": ln, "casa": c, "cuota": ds[i], "p_mercado": round(q[i], 4), "p": round(p, 4), "ev": round(e, 4), "accion": round(acc, 4), "casas": len(pc)}
        if mejor:
            out.append(mejor)
    ml = _ml(libros)
    if ml:
        n = len(next(iter(ml.values())))
        for i, lado in enumerate(("local", "empate", "visita") if n == 3 else ("local", "visita")):
            mete("ml", lado, 0.0, ml, i)
    for ln, pc in _lineas(libros, "spread").items():
        mete("spread", "local", ln, pc, 0)
        mete("spread", "visita", -ln, pc, 1)
    for ln, pc in _lineas(libros, "total").items():
        mete("total", "over", ln, pc, 0)
        mete("total", "under", ln, pc, 1)
    return out, mk


def prob_cierre(dep, dk, m, lado, ln):
    """Probabilidad justa al cierre de una selección, aunque la línea se haya movido."""
    lib = dk_a_libro(dk)
    if m == "ml" and "ml" in lib:
        ds = [x for x in lib["ml"] if x is not None]
        lados = ("local", "empate", "visita") if len(ds) == 3 else ("local", "visita")
        return mat.sin_margen(ds)[lados.index(lado)], 1.0
    base = {"dk": lib}
    if m in ("spread", "total") and m in lib:
        l0, ds = next(iter(lib[m].items()))
        buscada = ln if lado != "visita" else -ln
        if l0 == buscada:
            mk = implicito(dep, base, {}, una=True) if ("ml" in lib or "spread" in lib) else None
            acc = mat.prob(dep, *mk, m, lado, ln)[1] if mk else 1.0
            return mat.sin_margen(ds)[0 if lado in ("local", "over") else 1], acc
    try:
        mk = implicito(dep, base, {}, una=True)
    except (KeyError, ValueError):
        return None
    return mat.prob(dep, *mk, m, lado, ln) if mk else None


def texto(c, l, v):
    s = {"local": l, "visita": v, "empate": "Empate", "over": "Más de", "under": "Menos de"}[c["lado"]]
    if c["mercado"] == "ml":
        return s if c["lado"] == "empate" else f"{s} gana"
    if c["mercado"] == "spread":
        return f"{s} {c['linea']:+g}"
    return f"{s} {c['linea']:g}"


def stake(c, cfg, factor=1.0):
    t = cfg["tope_props_u"] if c["mercado"] == "props" else cfg["tope_u"]
    u = min(t, cfg["kelly"] * mat.kelly(c["p_aj"], c["cuota"]) * 100) * factor
    return round(u * 20) / 20
