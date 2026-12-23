"""Datos gratis: ESPN (calendario, marcadores, cuota DraftKings), MLB Stats, nflverse y football-data."""
import csv
import io
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DATOS = RAIZ / "data"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/"
LIGAS = {  # clave: (deporte, ruta ESPN, clave Odds API, nombre)
    "nfl": ("nfl", "football/nfl", "americanfootball_nfl", "NFL"),
    "nba": ("nba", "basketball/nba", "basketball_nba", "NBA"),
    "mlb": ("mlb", "baseball/mlb", "baseball_mlb", "MLB"),
    "mex.1": ("futbol", "soccer/mex.1", "soccer_mexico_ligamx", "Liga MX"),
    "eng.1": ("futbol", "soccer/eng.1", "soccer_epl", "Premier League"),
    "esp.1": ("futbol", "soccer/esp.1", "soccer_spain_la_liga", "LaLiga"),
    "ita.1": ("futbol", "soccer/ita.1", "soccer_italy_serie_a", "Serie A"),
    "ger.1": ("futbol", "soccer/ger.1", "soccer_germany_bundesliga", "Bundesliga"),
    "fra.1": ("futbol", "soccer/fra.1", "soccer_france_ligue_one", "Ligue 1"),
    "atp": ("tenis", "tennis/atp", "tennis_atp", "ATP"),
    "wta": ("tenis", "tennis/wta", "tennis_wta", "WTA"),
}
NFL = {"ARI": "Arizona Cardinals", "ATL": "Atlanta Falcons", "BAL": "Baltimore Ravens", "BUF": "Buffalo Bills", "CAR": "Carolina Panthers", "CHI": "Chicago Bears", "CIN": "Cincinnati Bengals", "CLE": "Cleveland Browns", "DAL": "Dallas Cowboys", "DEN": "Denver Broncos", "DET": "Detroit Lions", "GB": "Green Bay Packers", "HOU": "Houston Texans", "IND": "Indianapolis Colts", "JAX": "Jacksonville Jaguars", "KC": "Kansas City Chiefs", "LA": "Los Angeles Rams", "LAC": "Los Angeles Chargers", "LV": "Las Vegas Raiders", "MIA": "Miami Dolphins", "MIN": "Minnesota Vikings", "NE": "New England Patriots", "NO": "New Orleans Saints", "NYG": "New York Giants", "NYJ": "New York Jets", "PHI": "Philadelphia Eagles", "PIT": "Pittsburgh Steelers", "SEA": "Seattle Seahawks", "SF": "San Francisco 49ers", "TB": "Tampa Bay Buccaneers", "TEN": "Tennessee Titans", "WAS": "Washington Commanders"}


def baja(url, intentos=3):
    for i in range(intentos):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=40) as r:
                return r.read()
        except Exception as e:
            if i == intentos - 1:
                raise RuntimeError(f"No respondió {url.split('?')[0]}: {e}") from None
            time.sleep(1.5 * (i + 1))


def bjson(url):
    return json.loads(baja(url))


def fecha(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def lee(nombre, defecto=None):
    p = DATOS / nombre
    return json.loads(p.read_text()) if p.exists() else defecto


def guarda(nombre, obj, lineas=False):
    p = DATOS / nombre
    p.parent.mkdir(parents=True, exist_ok=True)
    if lineas:
        txt = "[\n" + ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in obj) + "\n]\n"
    else:
        txt = json.dumps(obj, ensure_ascii=False, indent=1) + "\n"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(txt)
    tmp.replace(p)


def _num(s):
    try:
        return float(str(s).lstrip("ou+") if not str(s).startswith("-") else s)
    except ValueError:
        return None


def _cuota_dk(c):
    """Cuotas DraftKings vigentes en momio americano; None si falta algo."""
    o = next((x for x in c.get("odds") or [] if x), None)
    if not o:
        return None

    def v(*ruta):
        x = o
        for k in ruta:
            x = (x or {}).get(k)
        if x is None:
            return None
        return 100.0 if str(x).upper() == "EVEN" else _num(x)
    r = {}
    ml = [v("moneyline", k, "close", "odds") for k in ("home", "draw", "away")]
    if ml[0] and ml[2]:
        r["ml"] = ml
    sp = [v("pointSpread", "home", "close", "line"), v("pointSpread", "home", "close", "odds"), v("pointSpread", "away", "close", "odds")]
    if None not in sp:
        r["spread"] = sp
    to = [v("total", "over", "close", "line"), v("total", "over", "close", "odds"), v("total", "under", "close", "odds")]
    if None not in to:
        r["total"] = to
    return r or None


def cierre(liga, eid):
    """Cuota de cierre de DraftKings; ESPN la conserva después del partido."""
    pc = bjson(f"{ESPN}{LIGAS[liga][1]}/summary?event={eid}").get("pickcenter") or []
    return _cuota_dk({"odds": [x for x in pc if x and "draft" in x.get("provider", {}).get("name", "").lower()]})


ANULADO = {"STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_WALKOVER", "STATUS_RETIRED", "STATUS_ABANDONED", "STATUS_FORFEIT"}


def _evento(liga, c, tipo=None):
    dep = LIGAS[liga][0]
    lados = {x.get("homeAway"): x for x in c["competitors"]}
    if "home" not in lados or "away" not in lados:
        return None
    h, a = lados["home"], lados["away"]

    def nom(x):
        t = x.get("athlete") or x.get("team") or {}
        return t.get("displayName")
    if not nom(h) or not nom(a) or "TBD" in (nom(h), nom(a)):
        return None
    st = c["status"]["type"]
    e = {"id": str(c["id"]), "liga": liga, "ini": c["date"], "l": nom(h), "v": nom(a), "estado": st["state"], "status": st["name"],
         "fin": bool(st.get("completed")) and st["name"] not in ANULADO, "nulo": st["name"] in ANULADO, "tipo": tipo}
    if dep == "tenis":
        ls = [[int(s.get("value", 0)) for s in x.get("linescores", [])] for x in (h, a)]
        e["sets"] = ls
        e["gl"], e["gv"] = (1, 0) if h.get("winner") else (0, 1)
        if not (h.get("winner") or a.get("winner")):
            e["fin"] = False
        e["mejor5"] = c.get("format", {}).get("regulation", {}).get("periods") == 5
    else:
        try:
            e["gl"], e["gv"] = int(h["score"]), int(a["score"])
        except (KeyError, TypeError, ValueError):
            e["gl"] = e["gv"] = None
            e["fin"] = False
        e["dk"] = _cuota_dk(c)
        pr = [((x.get("probables") or [{}])[0].get("athlete") or {}).get("displayName") for x in (h, a)]
        if any(pr):
            e["abre"] = pr
    return e


def marcador(liga, dates):
    """Eventos de una fecha (AAAAMMDD) o mes (AAAAMM)."""
    j = bjson(f"{ESPN}{LIGAS[liga][1]}/scoreboard?dates={dates}&limit=900")
    out = []
    for ev in j.get("events", []):
        if LIGAS[liga][0] == "tenis":
            quiero = "Men's Singles" if liga == "atp" else "Women's Singles"
            for g in ev.get("groupings", []):
                if g["grouping"]["displayName"] == quiero:
                    out += [_evento(liga, c) for c in g["competitions"]]
        else:
            out += [_evento(liga, c, ev.get("season", {}).get("type")) for c in ev["competitions"]]
    vistos = {}
    for e in out:
        if e:
            vistos[e["id"]] = e
    return list(vistos.values())


def proximos(liga, ahora, dias=2):
    fs = [(ahora + timedelta(days=d)).strftime("%Y%m%d") for d in range(-1, dias + 1)]
    with ThreadPoolExecutor(4) as x:
        r = {e["id"]: e for l in x.map(lambda f: marcador(liga, f), fs) for e in l}
    return list(r.values())


def _fila(e):
    f = {"id": e["id"], "f": e["ini"], "l": e["l"], "v": e["v"], "gl": e["gl"], "gv": e["gv"]}
    return f


def _hist_nfl():
    t = baja("https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv").decode()
    out = []
    for r in csv.DictReader(io.StringIO(t)):
        if int(r["season"]) < 2019 or not r["home_score"]:
            continue
        m = {"OAK": "LV", "SD": "LAC", "STL": "LA"}
        n = lambda k: float(r[k]) if r[k] not in ("", "NA") else None
        out.append({"id": r["espn"], "f": r["gameday"] + "T18:00Z", "l": NFL[m.get(r["home_team"], r["home_team"])], "v": NFL[m.get(r["away_team"], r["away_team"])],
                    "gl": int(r["home_score"]), "gv": int(r["away_score"]), "n": r["location"] != "Home", "sp": n("spread_line"), "to": n("total_line")})
    return out


def _hist_mlb(desde, hasta):
    j = bjson(f"https://statsapi.mlb.com/api/v1/schedule?sportId=1&startDate={desde}&endDate={hasta}&gameType=R,F,D,L,W&hydrate=probablePitcher")
    out = []
    for d in j.get("dates", []):
        for g in d["games"]:
            h, a = g["teams"]["home"], g["teams"]["away"]
            if g["status"]["codedGameState"] != "F" or "score" not in h or h["score"] == a["score"]:
                continue
            out.append({"id": str(g["gamePk"]), "f": g["gameDate"], "l": h["team"]["name"], "v": a["team"]["name"], "gl": h["score"], "gv": a["score"],
                        "p": [x.get("probablePitcher", {}).get("fullName") for x in (h, a)]})
    return out


def _meses(desde, hasta):
    y, m = desde.year, desde.month
    while (y, m) <= (hasta.year, hasta.month):
        yield f"{y}{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def historia(liga):
    return lee(f"historia/{liga}.json", [])


def actualiza_historia(liga, ahora):
    """Completa el historial. La primera vez baja unas dos temporadas; luego solo lo reciente."""
    dep = LIGAS[liga][0]
    act = {r["id"]: r for r in historia(liga)}
    antes = json.dumps(sorted(act), sort_keys=True)
    if dep == "nfl":
        act = {r["id"]: r for r in _hist_nfl()}
    elif dep == "mlb":
        ini = max(fecha(r["f"]) for r in act.values()) - timedelta(days=4) if act else datetime(ahora.year - 2, 3, 1, tzinfo=timezone.utc)
        while ini < ahora:
            fin = min(ini + timedelta(days=60), ahora)
            for r in _hist_mlb(ini.date(), fin.date()):
                act[r["id"]] = r
            ini = fin
    else:
        ini = ahora - timedelta(days=4) if act else ahora - timedelta(days=30 * (30 if dep == "futbol" else 27))
        with ThreadPoolExecutor(6) as x:
            for l in x.map(lambda m: marcador(liga, m), _meses(ini, ahora)):
                for e in l:
                    if e["fin"] and e["gl"] is not None and e.get("tipo") != 1:
                        act[e["id"]] = _fila(e)
    filas = sorted(act.values(), key=lambda r: (r["f"], r["id"]))
    if json.dumps(sorted(act), sort_keys=True) != antes or dep == "nfl":
        guarda(f"historia/{liga}.json", filas, lineas=True)
    return filas


if __name__ == "__main__":
    ah = datetime.now(timezone.utc)

    def uno(l):
        try:
            h = actualiza_historia(l, ah)
            return f"{l}: {len(h)} partidos, {h[0]['f'][:10]} a {h[-1]['f'][:10]}"
        except Exception as e:
            return f"{l}: ERROR {e}"
    with ThreadPoolExecutor(4) as x:
        for r in x.map(uno, sys.argv[1:] or LIGAS):
            print(r, flush=True)
