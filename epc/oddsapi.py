"""The Odds API: consultas, presupuesto de créditos y emparejamiento con ESPN."""
import calendar
import difflib
import json
import os
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta
from .fuentes import LIGAS, fecha

BASE = "https://api.the-odds-api.com/v4/"
PROPS = {
    "nba": {"player_points": "puntos", "player_rebounds": "rebotes", "player_assists": "asistencias"},
    "nfl": {"player_pass_yds": "yardas por pase", "player_rush_yds": "yardas por tierra", "player_reception_yds": "yardas por recepción"},
    "mlb": {"pitcher_strikeouts": "ponches", "batter_hits": "hits"},
}


class ErrorOdds(RuntimeError):
    pass


class Cliente:
    """Lleva la cuenta de créditos. Reparte lo que queda entre los días que faltan del mes."""

    def __init__(self, estado, ahora, clave=None):
        self.clave = clave if clave is not None else os.environ.get("ODDS_API_KEY", "")
        self.e = estado.setdefault("creditos", {})
        self.ahora = ahora
        hoy = ahora.strftime("%Y-%m-%d")
        if self.e.get("dia") != hoy:
            self.e.update(dia=hoy, gastados_hoy=0)
        self.cupo = None

    def pide(self, ruta, **q):
        q["apiKey"] = self.clave
        try:
            with urllib.request.urlopen(BASE + ruta + "?" + urllib.parse.urlencode(q), timeout=40) as r:
                cab, j = r.headers, json.loads(r.read())
        except urllib.error.HTTPError as x:  # sin mostrar la dirección: lleva la clave
            raise ErrorOdds({401: "Odds API rechazó la clave o se acabaron los créditos", 429: "Odds API pidió ir más lento"}.get(x.code, f"Odds API respondió {x.code}")) from None
        except Exception as x:
            raise ErrorOdds(f"Odds API no respondió ({type(x).__name__})") from None
        if cab.get("x-requests-remaining") is not None:
            self.e["quedan"] = int(float(cab["x-requests-remaining"]))
            self.e["gastados_hoy"] += int(float(cab.get("x-requests-last") or 0))
        return j

    def abre(self):
        """Lista de deportes activos (gratis); de paso fija el cupo del día."""
        d = self.pide("sports")
        faltan = calendar.monthrange(self.ahora.year, self.ahora.month)[1] - self.ahora.day + 1
        inicio = self.e.get("quedan", 0) + self.e["gastados_hoy"]
        self.cupo = min(inicio, inicio / faltan * 1.35)
        return {x["key"] for x in d if x.get("active")}

    def alcanza(self, costo):
        return self.e["gastados_hoy"] + costo <= self.cupo and self.e.get("quedan", 0) >= costo

    def cuotas(self, clave, mercados, casas, desde, hasta):
        f = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
        return self.pide(f"sports/{clave}/odds", bookmakers=",".join(casas[:10]), markets=mercados, oddsFormat="decimal",
                         commenceTimeFrom=f(desde), commenceTimeTo=f(hasta))

    def props(self, clave, evento, mercados, casas):
        return self.pide(f"sports/{clave}/events/{evento}/odds", bookmakers=",".join(casas[:10]), markets=",".join(mercados), oddsFormat="decimal")


ALIAS = {"internazionale": "inter milan", "athletic club": "athletic bilbao", "paris saint germain": "psg", "paris sg": "psg", "deportivo guadalajara": "guadalajara chivas",
         "cd guadalajara": "guadalajara chivas", "chivas": "guadalajara chivas", "guadalajara": "guadalajara chivas", "pumas unam": "pumas", "unam pumas": "pumas", "1 fc koln": "koln", "fc cologne": "koln", "1 fc cologne": "koln", "la clippers": "los angeles clippers"}
RUIDO = {"fc", "cf", "afc", "club", "cd", "ac", "as", "sc", "ssc", "rc", "de", "the", "sv", "vfb", "vfl", "tsg", "ud", "calcio", "1", "04", "05", "1899", "uanl", "stade"}


def limpia(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())
    if s in ALIAS:
        return ALIAS[s]
    r = " ".join(t for t in s.split() if t not in RUIDO) or s
    return ALIAS.get(r, r)


def parecido(a, b):
    a, b = limpia(a), limpia(b)
    if a == b:
        return 1.0
    x, y = set(a.split()), set(b.split())
    return max(difflib.SequenceMatcher(None, a, b).ratio(), .95 * len(x & y) / min(len(x), len(y)))


def empareja(ev, partidos):
    """Partido de ESPN que corresponde al evento, o (None, False). El segundo valor dice si local y visita van al revés."""
    t = fecha(ev["commence_time"])
    c = []
    for p in partidos:
        tenis = LIGAS[p["liga"]][0] == "tenis"
        if abs(fecha(p["ini"]) - t) > timedelta(hours=20 if tenis else 5):
            continue
        for inv in ((False, True) if tenis else (False,)):
            x, y = (p["v"], p["l"]) if inv else (p["l"], p["v"])
            s1, s2 = parecido(ev["home_team"], x), parecido(ev["away_team"], y)
            if min(s1, s2) >= .6:
                c.append((s1 + s2 - abs((fecha(p["ini"]) - t).total_seconds()) / 3.6e5, p, inv))
    c.sort(key=lambda z: -z[0])
    if not c or (len(c) > 1 and c[0][0] - c[1][0] < .02 and c[0][1]["id"] != c[1][1]["id"]):
        return None, False
    return c[0][1], c[0][2]


def libros(ev, inv=False):
    """{casa: {'ml': [l, empate, v], 'spread': {linea_local: [l, v]}, 'total': {linea: [over, under]}}} en decimal."""
    l, v = (ev["away_team"], ev["home_team"]) if inv else (ev["home_team"], ev["away_team"])
    out = {}
    for b in ev.get("bookmakers", []):
        r = {}
        for m in b.get("markets", []):
            o = {(x["name"], x.get("point")): x["price"] for x in m["outcomes"]}
            n = {x["name"]: x for x in m["outcomes"]}
            if m["key"] == "h2h" and l in n and v in n:
                r["ml"] = [n[l]["price"], n["Draw"]["price"] if "Draw" in n else None, n[v]["price"]]
            elif m["key"] == "spreads" and l in n and v in n and n[l].get("point") is not None and n[l]["point"] == -n[v]["point"]:
                r["spread"] = {float(n[l]["point"]): [n[l]["price"], n[v]["price"]]}
            elif m["key"] == "totals" and "Over" in n and "Under" in n and n["Over"].get("point") == n["Under"].get("point"):
                r["total"] = {float(n["Over"]["point"]): [n["Over"]["price"], n["Under"]["price"]]}
        if r:
            out[b["key"]] = r
    return out


def libros_props(ev):
    """{(mercado, jugador, linea): {casa: [over, under]}}"""
    out = {}
    for b in ev.get("bookmakers", []):
        for m in b.get("markets", []):
            t = {}
            for x in m["outcomes"]:
                if x.get("point") is not None and x.get("description"):
                    t.setdefault((m["key"], x["description"], float(x["point"])), {})[x["name"]] = x["price"]
            for k, d in t.items():
                if "Over" in d and "Under" in d:
                    out.setdefault(k, {})[b["key"]] = [d["Over"], d["Under"]]
    return out
