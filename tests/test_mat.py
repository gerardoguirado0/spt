import pytest
from epc import mat


def test_momios():
    assert mat.dec(-200) == 1.5 and mat.dec(120) == pytest.approx(2.2)
    assert mat.us(1.5) == -200 and mat.us(2.2) == 120


def test_sin_margen_suma_uno_y_es_simetrico():
    assert mat.sin_margen([1.909, 1.909]) == pytest.approx([.5, .5])
    r = mat.sin_margen([2.1, 3.4, 3.6])
    assert sum(r) == pytest.approx(1) and r[0] > r[1] > r[2]


@pytest.mark.parametrize("linea,x,esperado", [(-3, 3, (0, 0)), (-2.5, 3, (1, 0)), (-.75, 1, (.5, 0)), (-.25, 0, (0, .5)), (.25, 0, (.5, 0)), (-3.5, 3, (0, 1))])
def test_lineas_asiaticas(linea, x, esperado):
    assert mat.cubre({x: 1.0}, linea) == esperado


@pytest.mark.parametrize("dep,p,over,base", [("nfl", .6, (44.5, .48), 44), ("nba", .3, (221.5, .52), 225), ("mlb", .58, (8.5, .5), 8.8)])
def test_implica_recupera_mercado(dep, p, over, base):
    m, t = mat.implica(dep, ("ml", p, 0), over, base)
    assert mat.prob(dep, m, t, "ml", "local")[0] == pytest.approx(p, abs=.006)
    assert mat.prob(dep, m, t, "total", "over", over[0])[0] == pytest.approx(over[1], abs=.006)


def test_futbol_suma_uno():
    s = sum(mat.prob("futbol", .4, 2.7, "ml", l)[0] for l in ("local", "empate", "visita"))
    assert s == pytest.approx(1)


def test_lados_opuestos_complementarios():
    a = mat.prob("nfl", 2, 44, "spread", "local", -3)[0]
    b = mat.prob("nfl", 2, 44, "spread", "visita", 3)[0]
    assert a + b == pytest.approx(1)
