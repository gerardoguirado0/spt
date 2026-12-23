"""Cuotas, margen de la casa y distribuciones de marcador."""
import math
from functools import lru_cache


def dec(us):
    us = float(us)
    return 1 + us / 100 if us > 0 else 1 + 100 / -us


def us(d):
    return round((d - 1) * 100) if d >= 2 else round(-100 / (d - 1))


def logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def expit(x):
    return 1 / (1 + math.exp(-x))


def cdf(z):
    return 0.5 * math.erfc(-z / math.sqrt(2))


def sin_margen(decs):
    """Quita el margen con el método de potencia: sum(q_i**k) = 1."""
    q = [1 / d for d in decs]
    lo, hi = 0.2, 5.0
    for _ in range(60):
        k = (lo + hi) / 2
        if sum(x ** k for x in q) > 1:
            lo = k
        else:
            hi = k
    r = [x ** k for x in q]
    s = sum(r)
    return [x / s for x in r]


def biseccion(f, lo, hi, n=45):
    """Raíz de f creciente."""
    for _ in range(n):
        m = (lo + hi) / 2
        if f(m) > 0:
            hi = m
        else:
            lo = m
    return (lo + hi) / 2


# Frecuencia de márgenes NFL frente a la normal (3, 6, 7, 10, 14...).
# Se usan como multiplicador de la curva, nunca como % fijo.
CLAVE_NFL = {0: 0.05, 1: 0.8, 2: 0.85, 3: 2.6, 4: 0.95, 5: 0.75, 6: 1.25, 7: 1.75, 8: 0.8,
             9: 0.45, 10: 1.25, 11: 0.6, 12: 0.45, 13: 0.7, 14: 1.3, 15: 0.5, 16: 0.75, 17: 1.2}


def _normal_pmf(mu, sd, lo, hi, mult=None):
    out = {}
    for x in range(lo, hi + 1):
        p = cdf((x + .5 - mu) / sd) - cdf((x - .5 - mu) / sd)
        if mult:
            p *= mult.get(abs(x), 1.0)
        if p > 1e-9:
            out[x] = p
    s = sum(out.values())
    return {k: v / s for k, v in out.items()}


def _poisson(mu, n):
    out = [math.exp(-mu)]
    for k in range(1, n):
        out.append(out[-1] * mu / k)
    return out


def _binneg(mu, r, n):
    p = r / (r + mu)
    out = [p ** r]
    for k in range(1, n):
        out.append(out[-1] * (k - 1 + r) / k * (1 - p))
    return out


SD = {"nfl": (13.5, 13.0), "nba": (13.0, 18.0)}


@lru_cache(maxsize=20000)
def _dist(dep, margen, total):
    """(pmf margen local-visitante, pmf total)"""
    if dep == "nfl":
        return _normal_pmf(margen, SD[dep][0], -60, 60, CLAVE_NFL), _normal_pmf(total, SD[dep][1], 0, 110)
    if dep == "nba":
        return _normal_pmf(margen, SD[dep][0], -80, 80, {0: 0.0}), _normal_pmf(total, SD[dep][1], 120, 340)
    h, a = max((total + margen) / 2, .05), max((total - margen) / 2, .05)
    if dep == "mlb":
        n = 26
        ph, pa = _binneg(h, 4.0, n), _binneg(a, 4.0, n)
    else:
        n = 13
        ph, pa = _poisson(h, n), _poisson(a, n)
    m, t = {}, {}
    emp = 0.0
    for i in range(n):
        for j in range(n):
            p = ph[i] * pa[j]
            if dep == "futbol" and i < 2 and j < 2:  # ajuste Dixon-Coles
                rho = -0.06
                p *= {(0, 0): 1 - h * a * rho, (0, 1): 1 + h * rho, (1, 0): 1 + a * rho, (1, 1): 1 - rho}[(i, j)]
            if dep == "mlb" and i == j:  # extra innings: gana alguien, casi siempre por 1
                emp += p
                t[i + j + 1] = t.get(i + j + 1, 0) + p
                continue
            m[i - j] = m.get(i - j, 0) + p
            t[i + j] = t.get(i + j, 0) + p
    if emp:
        f = .5 + .25 * (h - a) / (h + a)
        m[1] = m.get(1, 0) + emp * f
        m[-1] = m.get(-1, 0) + emp * (1 - f)
    sm, st = sum(m.values()), sum(t.values())
    return {k: v / sm for k, v in m.items()}, {k: v / st for k, v in t.items()}


def dist(dep, margen, total):
    return _dist(dep, round(margen, 3), round(total, 3))


def parte(dif):
    """Resultado por unidad de una línea asiática: (gana, pierde)."""
    if dif >= .5:
        return 1, 0
    if dif == .25:
        return .5, 0
    if dif == 0:
        return 0, 0
    if dif == -.25:
        return 0, .5
    return 0, 1


def cubre(pmf, linea, signo=1):
    """(gana, pierde) de signo*X + linea > 0."""
    g = p = 0.0
    for x, pr in pmf.items():
        w, l = parte(signo * x + linea)
        g += pr * w
        p += pr * l
    return g, p


def prob(dep, margen, total, mercado, lado, linea=0.0):
    """(prob. de ganar sin contar push, fracción en acción)."""
    m, t = dist(dep, margen, total)
    if mercado == "ml":
        if dep == "futbol":
            v = {"local": sum(p for x, p in m.items() if x > 0), "empate": m.get(0, 0),
                 "visita": sum(p for x, p in m.items() if x < 0)}[lado]
            return v, 1.0
        g, p = cubre(m, 0, 1 if lado == "local" else -1)
    elif mercado == "spread":
        g, p = cubre(m, linea, 1 if lado == "local" else -1)
    else:
        g, p = cubre(t, -linea if lado == "over" else linea, 1 if lado == "over" else -1)
    s = g + p
    return (g / s if s else .5), s


def implica(dep, mercado_local, over, base_total):
    """Margen y total que explican el mercado.
    mercado_local = ('ml'|'spread', prob_local, linea); over = (linea, prob) o None."""
    margen, total = 0.0, base_total
    amp = {"nfl": 30, "nba": 40, "mlb": 7, "futbol": 4}[dep]
    lim = {"nfl": (20, 80), "nba": (150, 290), "mlb": (3, 18), "futbol": (.8, 6)}[dep]
    for _ in range(4):
        if over:
            total = biseccion(lambda T: prob(dep, margen, T, "total", "over", over[0])[0] - over[1], *lim, n=22)
        tipo, p, lin = mercado_local
        tope = min(amp, total * .95) if dep in ("mlb", "futbol") else amp

        def f(x):
            if tipo == "ml" and dep == "futbol":
                h, a = prob(dep, x, total, "ml", "local")[0], prob(dep, x, total, "ml", "visita")[0]
                return h / (h + a) - p
            return prob(dep, x, total, tipo, "local", lin)[0] - p
        margen = biseccion(f, -tope, tope, n=22)
        if dep in ("nfl", "nba"):
            break
    return margen, total


def ev(p, d, accion=1.0):
    return accion * (p * d - 1)


def kelly(p, d):
    return max(0.0, (p * d - 1) / (d - 1))
