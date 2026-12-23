"""Props: estadísticas de jugador desde ESPN y precio entre casas."""
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from . import mat
from .fuentes import ESPN, LIGAS, bjson, fecha, historia, marcador
from .mercado import consenso
from .oddsapi import PROPS, limpia

# mercado -> (grupo de ESPN, columna)
COL = {"player_points": (None, "PTS"), "player_rebounds": (None, "REB"), "player_assists": (None, "AST"),
       "player_pass_yds": ("passing", "YDS"), "player_rush_yds": ("rushing", "YDS"), "player_reception_yds": ("receiving", "YDS"),
       "pitcher_strikeouts": ("pitching", "K"), "batter_hits": ("batting", "H")}
CONTEO = {"player_rebounds", "player_assists", "pitcher_strikeouts", "batter_hits"}


def lee_caja(j, dep):
    """{jugador: {mercado: valor}} de quienes jugaron."""
    out = {}
    for eq in j.get("boxscore", {}).get("players", []):
        for g in eq.get("statistics", []):
            et = g.get("labels") or g.get("names") or []
            for a in g.get("athletes", []):
                st = a.get("stats") or []
                if a.get("didNotPlay") or not st:
                    continue
                d = out.setdefault(limpia(a["athlete"]["displayName"]), {})
                d.setdefault("_jugo", 1)
                for m in PROPS[dep]:
                    grupo, col = COL[m]
                    if (grupo is None or g.get("type", g.get("name")) == grupo) and col in et and et.index(col) < len(st):
                        try:
                            d[m] = float(str(st[et.index(col)]).split("-")[0] or 0)
                        except ValueError:
                            pass
    return out


def caja(liga, eid):
    return lee_caja(bjson(f"{ESPN}{LIGAS[liga][1]}/summary?event={eid}"), LIGAS[liga][0])


def recientes(p, ahora):
    """Valores por jugador en los últimos partidos de los dos equipos."""
    liga, eqs = p["liga"], (p["l"], p["v"])
    if LIGAS[liga][0] == "mlb":
        dias = [(ahora - timedelta(days=d)).strftime("%Y%m%d") for d in range(1, 13)]
        with ThreadPoolExecutor(4) as x:
            js = [e for l in x.map(lambda f: marcador(liga, f), dias) for e in l if e["fin"]]
    else:
        js = historia(liga)
    ids = []
    for eq in eqs:
        ids += [r["id"] for r in js if eq in (r["l"], r["v"])][-10:]
    out = {}
    with ThreadPoolExecutor(5) as x:
        for c in x.map(lambda i: caja(liga, i), dict.fromkeys(ids)):
            for j, d in c.items():
                for m, val in d.items():
                    if m != "_jugo":
                        out.setdefault((m, j), []).append(val)
    return out


def prob_over(m, vals, ln):
    """Prob. propia de pasar la línea, sin contar push. None con menos de 5 juegos."""
    if len(vals) < 5:
        return None
    mu = sum(vals) / len(vals)
    if m in CONTEO:
        mu = max(mu, .05)
        k = math.floor(ln)
        ac = sum(math.exp(-mu) * mu ** i / math.factorial(i) for i in range(k + 1))
        if ln == k:
            igual = math.exp(-mu) * mu ** k / math.factorial(k)
            return (1 - ac) / max(1 - igual, 1e-6)
        return 1 - ac
    sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / (len(vals) - 1))
    return 1 - mat.cdf((ln - mu) / max(sd, .3 * abs(mu), 3))


def candidatos(libros, rec, dep, w, pesos_c):
    out = []
    for (m, jug, ln), pc in libros.items():
        if m not in PROPS[dep]:
            continue
        vals = rec.get((m, limpia(jug)), [])
        po = prob_over(m, vals, ln)
        for i, lado in enumerate(("over", "under")):
            mejor = None
            for c, ds in pc.items():
                q = consenso(pc, pesos_c, sin=c)
                if not q:
                    continue
                p = q[i]
                if po is not None:
                    pm = po if i == 0 else 1 - po
                    p = mat.expit(mat.logit(p) + w * (mat.logit(pm) - mat.logit(p)))
                e = mat.ev(p, ds[i])
                if mejor is None or e > mejor["ev"]:
                    mejor = {"mercado": "props", "prop": m, "jugador": jug, "lado": lado, "linea": ln, "casa": c, "cuota": ds[i], "p_mercado": round(q[i], 4),
                             "p_modelo": None if po is None else round(po if i == 0 else 1 - po, 4), "p": round(p, 4), "ev": round(e, 4), "accion": 1.0, "casas": len(pc),
                             "ultimos": vals[-10:]}
            if mejor:
                out.append(mejor)
    return out
