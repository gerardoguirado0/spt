"""Props: estadísticas de jugador desde ESPN y precio entre casas."""
import csv
import io
import math
import re
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from . import mat
from .fuentes import ESPN, LIGAS, NFL, baja, bjson, fecha, historia, marcador
from .mercado import consenso
from .oddsapi import PROPS, limpia

# mercado -> (grupo de ESPN, columna)
COL = {"player_points": (None, "PTS"), "player_rebounds": (None, "REB"), "player_assists": (None, "AST"),
       "player_pass_yds": ("passing", "YDS"), "player_rush_yds": ("rushing", "YDS"), "player_reception_yds": ("receiving", "YDS"),
       "pitcher_strikeouts": ("pitching", "K"), "batter_hits": ("batting", "H")}
CONTEO = {"player_rebounds", "player_assists", "pitcher_strikeouts", "batter_hits"}


# uso que hace a un jugador importante para sus compañeros (1.0 = pieza clave)
USO = {"nba": {"MIN": 18}, "nfl": {"C/ATT": 15, "CAR": 8, "TGTS": 5}}
FUERA = ("out", "doubtful", "injured reserve", "suspen", "physically unable", "day il", "day-il")


def _num(x):
    try:
        return float(x)
    except ValueError:
        return 0.0


def lee_caja(j, dep):
    """{jugador: {mercado: valor}} de quienes jugaron."""
    out = {}
    for eq in j.get("boxscore", {}).get("players", []):
        nombre = eq.get("team", {}).get("displayName")
        for g in eq.get("statistics", []):
            et = g.get("labels") or g.get("names") or []
            for a in g.get("athletes", []):
                st = a.get("stats") or []
                if a.get("didNotPlay") or not st:
                    continue
                d = out.setdefault(limpia(a["athlete"]["displayName"]), {})
                d["_eq"] = nombre
                for col, base in USO.get(dep, {}).items():
                    if col in et and et.index(col) < len(st):
                        n = _num(st[et.index(col)].split("/")[-1])
                        d["_uso"] = max(d.get("_uso", 0), n / base)
                        if col == "MIN":
                            d["_min"] = n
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


def lesiones(liga, eid):
    """{equipo: {jugador: (nombre, estado)}} del reporte de ESPN."""
    j = bjson(f"{ESPN}{LIGAS[liga][1]}/summary?event={eid}")
    return {t["team"]["displayName"]: {limpia(a["athlete"]["displayName"]): (a["athlete"]["displayName"], a.get("status") or "") for a in t.get("injuries", [])}
            for t in j.get("injuries", [])}


def riesgos(dep, juegos, les):
    """{(jugador, lado): motivo} cuando el promedio reciente ya no describe el papel de hoy.

    juegos: {equipo: [cajas en orden de fecha]}. Una baja nueva o más minutos hacen dudoso el
    "menos de"; menos minutos, el "más de". Si la baja ya faltaba en la muestra, el promedio la incluye."""
    out = {}

    def marca(j, lados, motivo):
        for l in lados:
            out.setdefault((j, l), motivo)
    for eq, cajas in juegos.items():
        rep, mios = les.get(eq, {}), {}
        for c in cajas:
            for j, d in c.items():
                if d.get("_eq") == eq:
                    mios.setdefault(j, []).append(d)
        for j, (nom, est) in rep.items():
            if est.lower() not in ("active", "probable", "available"):
                marca(j, ("over", "under"), f"{nom} aparece en el reporte de lesiones ({est}).")
        bajas = [(j, nom) for j, (nom, est) in rep.items() if est.lower().startswith(FUERA) or "day il" in est.lower().replace("-", " ")]
        clave = [(j, nom) for j, nom in bajas if len(mios.get(j, [])) >= .3 * len(cajas) and mios.get(j)
                 and sum(d.get("_uso", 0) for d in mios[j]) / len(mios[j]) >= 1]
        for j, ds in mios.items():
            ms = [d["_min"] for d in ds if "_min" in d]
            if len(ms) >= 6:
                a, b = sum(ms[:-3]) / len(ms[:-3]), sum(ms[-3:]) / 3
                if abs(b - a) >= max(5, .2 * a):
                    marca(j, ("under",) if b > a else ("over",), f"Pasó de {a:.0f} a {b:.0f} minutos por juego en sus últimos 3.")
            for k, nom in clave:
                if k != j:
                    marca(j, ("under",) if dep == "nba" else ("over", "under"), f"{nom} está fuera y sí jugó en la muestra: su papel puede cambiar.")
    return out


YARDAS = ("player_reception_yds", "player_rush_yds")


def sin_sufijo(n):
    return re.sub(r" (jr|sr|ii|iii|iv|v)$", "", limpia(n))


@lru_cache(maxsize=2)
def _snaps(anio):
    out = {}
    t = baja(f"https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_{anio}.csv").decode()
    for r in csv.DictReader(io.StringIO(t)):
        if float(r["offense_snaps"] or 0) > 0:
            _, _, v, l = r["game_id"].split("_")
            out.setdefault((NFL.get(l), NFL.get(v)), {}).setdefault(NFL.get(r["team"]), set()).add(sin_sufijo(r["player"]))
    return out


def jugaron(r):
    """{equipo: jugadores con al menos una jugada ofensiva} en un partido de NFL; None si aún no se publica."""
    f = fecha(r.get("f") or r["ini"])
    return _snaps(f.year - (f.month < 4)).get((r["l"], r["v"]))


def pon_ceros(juegos, cajas):
    """Quien jugó sin recibir ni correr suma 0 yardas: la caja de ESPN lo omite y eso inflaba el "más de"."""
    alias = {sin_sufijo(j): j for c in cajas.values() for j in c}
    for r in juegos:
        c = cajas[r["id"]]
        for eq, js in (jugaron(r) or {}).items():
            for j in js:
                c.setdefault(alias.get(j, j), {"_eq": eq})
        for d in c.values():
            for m in YARDAS:
                d.setdefault(m, 0.0)


def recientes(p, ahora):
    """(valores por jugador en los últimos partidos de los dos equipos, riesgos por jugador y lado)."""
    liga, eqs = p["liga"], (p["l"], p["v"])
    if LIGAS[liga][0] == "mlb":
        dias = [(ahora - timedelta(days=d)).strftime("%Y%m%d") for d in range(1, 13)]
        with ThreadPoolExecutor(4) as x:
            js = [e for l in x.map(lambda f: marcador(liga, f), dias) for e in l if e["fin"]]
    else:
        js = historia(liga)
    de = {eq: [r["id"] for r in sorted(js, key=lambda r: r.get("f") or r.get("ini")) if eq in (r["l"], r["v"])][-10:] for eq in eqs}
    ids = list(dict.fromkeys(i for l in de.values() for i in l))
    with ThreadPoolExecutor(5) as x:
        cajas = dict(zip(ids, x.map(lambda i: caja(liga, i), ids)))
    sin_ceros = False
    if LIGAS[liga][0] == "nfl":
        try:
            pon_ceros([r for r in js if r["id"] in cajas], cajas)
        except RuntimeError:
            sin_ceros = True  # sin ese dato el modelo de yardas no opina: queda solo el mercado
    out = {}
    for i in ids:
        for j, d in cajas[i].items():
            for m, val in d.items():
                if m[0] != "_" and not (sin_ceros and m in YARDAS):
                    out.setdefault((m, j), []).append(val)
    try:
        les = lesiones(liga, p["id"])
    except RuntimeError:
        les = None  # sin reporte no se apuesta a ciegas
    return out, None if les is None else riesgos(LIGAS[liga][0], {eq: [cajas[i] for i in de[eq]] for eq in eqs}, les)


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
    if m in YARDAS:
        # pocas jugadas largas inflan el promedio: se trabaja con la raíz (ver epc/prueba_yardas.py)
        q, n = [math.sqrt(max(v, 0)) for v in vals], len(vals)
        mq = sum(q) / n
        var = (sum((x - mq) ** 2 for x in q) + 4 * 1.6 ** 2) / (n + 3)
        return 1 - mat.cdf((math.sqrt(max(ln, 0)) - mq) / math.sqrt(var * (1 + 1 / n)))
    sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / (len(vals) - 1))
    return 1 - mat.cdf((ln - mu) / max(sd, .3 * abs(mu), 3))


def candidatos(libros, rec, dep, w, pesos_c, ries=()):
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
                mot = "No se pudo leer el reporte de lesiones." if ries is None else dict(ries).get((limpia(jug), lado))
                if mot:
                    mejor["riesgo"] = mot
                out.append(mejor)
    return out
