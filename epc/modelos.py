"""Ratings propios. Recorren el historial en orden y predicen ANTES de aprender de cada partido."""
import math
from .fuentes import fecha
from .mat import expit

PAR = {  # valores elegidos con prueba.py; k: aprendizaje, ven: ventaja local, reg: lo que se conserva entre temporadas
    "nfl": dict(k=.06, ven=2.2, reg=.65, mu=22.5, desc=0.0),
    "nba": dict(k=.045, ven=2.2, reg=.5, mu=114.5, desc=2.6),
    "mlb": dict(k=.01, ven=.1, reg=.6, mu=4.45, desc=0.0, tk=.02),
    "futbol": dict(k=.03, ven=.18, reg=.8, mu=1.35),
    "tenis": dict(k=.15),
}


class Equipos:
    """Ataque y defensa de cada equipo, en puntos (o en log-goles para fútbol)."""

    def __init__(self, dep, **par):
        self.dep, self.p = dep, {**PAR[dep], **par}
        self.o, self.d, self.ult, self.n, self.pit, self.forma = {}, {}, {}, {}, {}, {}
        self.mu = self.p["mu"]

    def _temporada(self, eq, f):
        u = self.ult.get(eq)
        if u and (f - u).days > 55:
            self.o[eq] = self.o.get(eq, 0) * self.p["reg"]
            self.d[eq] = self.d.get(eq, 0) * self.p["reg"]

    def predice(self, r):
        """(puntos esperados local, visitante)"""
        l, v = r["l"], r["v"]
        ven = 0 if r.get("n") else self.p["ven"]
        a, b = self.o.get(l, 0) + self.d.get(v, 0), self.o.get(v, 0) + self.d.get(l, 0)
        if self.dep == "futbol":
            return self.mu * math.exp(a + ven / 2), self.mu * math.exp(b - ven / 2)
        h, w = self.mu + a + ven / 2, self.mu + b - ven / 2
        if self.p.get("desc"):
            f = fecha(r["f"])
            for eq, s in ((l, 1), (v, -1)):
                u = self.ult.get(eq)
                if u and (f - u).total_seconds() < 30 * 3600:  # segundo juego en dos noches
                    h, w = h - s * self.p["desc"] / 2, w + s * self.p["desc"] / 2
        if r.get("p"):
            h, w = h + self.pit.get(r["p"][1], 0), w + self.pit.get(r["p"][0], 0)
        return max(h, .3), max(w, .3)

    def aprende(self, r):
        f = fecha(r["f"])
        for eq in (r["l"], r["v"]):
            self._temporada(eq, f)
        h, w = self.predice(r)
        k = self.p["k"]
        tope = {"nfl": 24, "nba": 28, "mlb": 6, "futbol": 3}[self.dep]
        for real, esp, at, de, pi in ((r["gl"], h, r["l"], r["v"], 1), (r["gv"], w, r["v"], r["l"], 0)):
            e = max(-tope, min(tope, real - esp))
            self.o[at] = self.o.get(at, 0) + k * e
            self.d[de] = self.d.get(de, 0) + k * e
            if r.get("p") and r["p"][pi]:
                self.pit[r["p"][pi]] = self.pit.get(r["p"][pi], 0) * .995 + self.p["tk"] * e
            self.mu += (.0015 if self.dep != "futbol" else .001) * e
        for eq, gf, gc in ((r["l"], r["gl"], r["gv"]), (r["v"], r["gv"], r["gl"])):
            self.ult[eq] = f
            self.n[eq] = self.n.get(eq, 0) + 1
            self.forma[eq] = (self.forma.get(eq, []) + [(gf, gc)])[-10:]

    def listo(self, r, minimo=8):
        return min(self.n.get(r["l"], 0), self.n.get(r["v"], 0)) >= minimo


class Tenis:
    """Elo de jugadores con paso mayor para quien tiene pocos partidos."""

    def __init__(self, **par):
        self.p = {**PAR["tenis"], **par}
        self.e, self.n, self.ult, self.forma = {}, {}, {}, {}

    def predice(self, r):
        d = self.e.get(r["l"], 0) - self.e.get(r["v"], 0)
        return expit(d * (1.15 if r.get("mejor5") else 1))

    def aprende(self, r):
        y = 1 if r["gl"] > r["gv"] else 0
        e = y - self.predice(r)
        for j, s, g in ((r["l"], 1, y), (r["v"], -1, 1 - y)):
            k = self.p["k"] * (1 + 2.5 / (1 + self.n.get(j, 0) / 6))
            self.e[j] = self.e.get(j, 0) + s * k * e
            self.n[j] = self.n.get(j, 0) + 1
            self.ult[j] = fecha(r["f"])
            self.forma[j] = (self.forma.get(j, []) + [(g, 1 - g)])[-10:]

    def listo(self, r, minimo=15):
        return min(self.n.get(r["l"], 0), self.n.get(r["v"], 0)) >= minimo


def entrena(dep, filas, **par):
    m = Tenis(**par) if dep == "tenis" else Equipos(dep, **par)
    for r in filas:
        m.aprende(r)
    return m
