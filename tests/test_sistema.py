import json
import random
import urllib.error
from datetime import datetime, timedelta, timezone
import pytest
from epc import aprende, fuentes, mat, mercado, motor, oddsapi, panel, props

CFG = json.loads((fuentes.RAIZ / "config.json").read_text())
AH = datetime(2026, 12, 23, 16, tzinfo=timezone.utc)
CASAS = ["pinnacle", "betonlineag", "draftkings", "fanduel"]


def libros(ml=(1.9, 1.95), sp=(-1.5, 1.91, 1.91), to=(220.5, 1.91, 1.91)):
    return {c: {"ml": [ml[0], None, ml[1]], "spread": {sp[0]: [sp[1], sp[2]]}, "total": {to[0]: [to[1], to[2]]}} for c in CASAS}


@pytest.mark.parametrize("dep", ["nba", "nfl"])
def test_calibracion_peso_cero_es_el_mercado(dep):
    lb = libros(to=(220.5 if dep == "nba" else 44.5, 1.91, 1.91))
    cs, _ = mercado.candidatos(dep, lb, (15, 200 if dep == "nba" else 60), {"margen": 0, "total": 0}, CFG["peso_casa"])
    assert len(cs) == 6 and all(c["p"] == c["p_mercado"] for c in cs)
    assert all(c["ev"] < 0 for c in cs)  # mercado parejo: no inventa valor


def test_modelo_mueve_todos_los_mercados_hacia_el_mismo_lado():
    cs, _ = mercado.candidatos("nba", libros(), (12, 220), {"margen": .2, "total": 0}, CFG["peso_casa"])
    d = {(c["mercado"], c["lado"]): c["p"] - c["p_mercado"] for c in cs}
    assert d["ml", "local"] > 0 and d["spread", "local"] > 0 and d["ml", "visita"] < 0 and d["total", "over"] == 0


def test_precio_fuera_de_mercado_da_valor_y_excluye_su_propia_casa():
    lb = libros()
    lb["fanduel"]["ml"] = [2.10, None, 1.75]
    c = max(mercado.candidatos("nba", lb, None, {"margen": .1, "total": .1}, CFG["peso_casa"])[0], key=lambda c: c["ev"])
    assert (c["casa"], c["lado"], c["mercado"]) == ("fanduel", "local", "ml") and .03 < c["ev"] < .15


def P(**k):
    return {"dep": "nba", "mercado": "ml", "lado": "local", "linea": 0.0, "cuota": 2.0, "tipo": "valor", "stake": 1.0, "ev": .04, **k}


@pytest.mark.parametrize("k,gl,gv,u", [({}, 2, 1, 1), ({}, 1, 2, -1), ({"dep": "nfl"}, 20, 20, 0), ({"dep": "futbol"}, 1, 1, -1), ({"dep": "futbol", "lado": "empate", "cuota": 3.4}, 1, 1, 2.4),
    ({"mercado": "spread", "linea": -3.0}, 23, 20, 0), ({"mercado": "spread", "lado": "visita", "linea": 3.5}, 23, 20, 1), ({"mercado": "spread", "linea": -.75}, 1, 0, .5),
    ({"mercado": "total", "lado": "over", "linea": 2.5}, 2, 1, 1), ({"mercado": "total", "lado": "under", "linea": 2.25}, 1, 1, .5), ({"mercado": "total", "lado": "over", "linea": 2.25}, 1, 1, -.5), ({"mercado": "total", "lado": "under", "linea": 3.0}, 2, 1, 0)])
def test_liquida(k, gl, gv, u):
    assert aprende.liquida(P(**k), gl, gv)[0] == pytest.approx(u)


def test_prop_de_jugador_que_no_jugo_se_anula():
    p = P(mercado="props", prop="player_points", jugador="Nikola Jokić", linea=27.5, lado="over")
    assert aprende.liquida_prop(p, {"nikola jokic": {"player_points": 30.0}})[1] == "ganada"
    assert aprende.liquida_prop(p, {})[1] == "anulada"


@pytest.mark.parametrize("verdad", [0.0, 0.3])
def test_aprende_el_peso_verdadero_del_modelo(verdad):
    g, libro = random.Random(4), []
    for i in range(4000):
        k = g.gauss(0, 6); m = k + g.gauss(0, 5)
        libro.append({"id": i, "dep": "nba", "mm": m, "km": k, "mt": 220, "kt": 221, "rm": k + verdad * (m - k) + g.gauss(0, 13), "rt": 221})
    assert aprende.pesos(libro, [])["nba"]["margen"]["w"] == pytest.approx(verdad, abs=.09)


def test_segmento_malo_se_pausa_y_uno_bueno_no_sube_stake():
    malos = [P(estado="perdida", clv=-.03 + .001 * (i % 5), por_u=-1) for i in range(60)]
    buenos = [P(dep="nfl", estado="ganada", clv=.06, por_u=1) for _ in range(60)]
    s = aprende.segmentos(malos + buenos)
    assert s["nba|ml"]["pausa"] and s["nba|ml"]["factor"] == 0 and s["nba|ml"]["confianza"] < .5
    assert s["nfl|ml"]["factor"] == 1 and s["nfl|ml"]["confianza"] == 1


def test_clv_si_la_linea_se_movio_a_favor():
    dk = {"ml": [-160, None, 140], "spread": [-3.5, -110, -110], "total": [220.5, -110, -110]}
    q, acc = mercado.prob_cierre("nba", dk, "spread", "local", -1.5)
    assert q > .54 and mat.ev(q, 1.91, acc) > .03
    assert mercado.prob_cierre("nba", dk, "spread", "visita", 3.5)[0] == pytest.approx(.5)


def test_props_poisson_y_normal():
    assert props.prob_over("player_rebounds", [8] * 10, 7.5) == pytest.approx(.547, abs=.01)
    assert props.prob_over("player_points", [25, 20, 30, 25, 25], 24.5) > .5
    assert props.prob_over("player_points", [25] * 4, 24.5) is None


class Resp:
    def __init__(self, j, quedan, costo):
        self.b, self.headers = json.dumps(j).encode(), {"x-requests-remaining": str(quedan), "x-requests-last": str(costo)}
    def read(self): return self.b
    def __enter__(self): return self
    def __exit__(self, *a): pass


def test_presupuesto_reparte_los_500_creditos(monkeypatch):
    monkeypatch.setattr(oddsapi.urllib.request, "urlopen", lambda u, timeout: Resp([], 500, 0))
    c = oddsapi.Cliente({}, datetime(2027, 1, 1, 16, tzinfo=timezone.utc), "k")
    c.abre()
    assert 16 <= c.cupo <= 22 and c.alcanza(9)
    c.e["gastados_hoy"] = 21
    assert not c.alcanza(3)


def test_la_clave_nunca_sale_en_un_error(monkeypatch):
    def falla(u, timeout): raise urllib.error.HTTPError(u, 401, "x", {}, None)
    monkeypatch.setattr(oddsapi.urllib.request, "urlopen", falla)
    with pytest.raises(oddsapi.ErrorOdds) as e:
        oddsapi.Cliente({}, AH, "SECRETA").pide("sports")
    assert "SECRETA" not in str(e.value) and e.value.__cause__ is None


# ---------- corrida completa con red simulada ----------
@pytest.fixture
def mundo(tmp_path, monkeypatch):
    monkeypatch.setattr(fuentes, "DATOS", tmp_path / "data")
    for m in (motor, panel):
        monkeypatch.setattr(m, "RAIZ", tmp_path)
    (tmp_path / "config.json").write_text(json.dumps(CFG))
    eqs = ["Alfa Uno", "Beta Dos", "Gama Tres", "Delta Cuatro"]
    g = random.Random(1)
    h = [{"id": f"h{i}", "f": (AH - timedelta(days=60 - i)).strftime("%Y-%m-%dT%H:%MZ"), "l": eqs[i % 4], "v": eqs[(i + 1) % 4], "gl": 112 + g.randint(-9, 9), "gv": 110 + g.randint(-9, 9)} for i in range(58)]
    monkeypatch.setattr(fuentes, "historia", lambda l: h if l == "nba" else [])
    monkeypatch.setattr(props, "historia", lambda l: h)
    monkeypatch.setattr(props, "lesiones", lambda l, i: {})
    monkeypatch.setattr(fuentes, "cierre", lambda l, i: None)
    monkeypatch.setattr(fuentes, "actualiza_historia", lambda l, a: None)
    ini = (AH + timedelta(hours=8)).strftime("%Y-%m-%dT%H:%MZ")
    dk = {"ml": [-120, None, 100], "spread": [-1.5, -110, -110], "total": [220.5, -110, -110]}
    ev = {"id": "e1", "liga": "nba", "ini": ini, "l": eqs[0], "v": eqs[1], "estado": "pre", "status": "S", "fin": False, "nulo": False, "tipo": 2, "gl": 0, "gv": 0, "dk": dk}
    monkeypatch.setattr(fuentes, "proximos", lambda l, a, dias=2: [dict(ev)] if l == "nba" else [])
    monkeypatch.setattr(props, "caja", lambda l, i: {"juan perez": {"player_points": 30.0, "player_rebounds": 9.0}})
    llam = []

    def red(url, timeout):
        assert "apiKey=k" in url
        ruta = url.split("/v4/")[1].split("?")[0]
        llam.append(ruta)
        cab = {"commence_time": ini.replace("Z", ":00Z"), "home_team": eqs[0], "away_team": eqs[1], "id": "oa1"}
        if ruta == "sports":
            return Resp([{"key": "basketball_nba", "active": True}], 480, 0)
        if ruta.endswith("/events"):
            return Resp([cab], 477, 0)
        def casa(c, x, y, pp):
            if "/events/" in ruta:
                return {"key": c, "markets": [{"key": "player_points", "outcomes": [{"name": "Over", "description": "Juan Pérez", "price": pp, "point": 24.5}, {"name": "Under", "description": "Juan Pérez", "price": 1.87, "point": 24.5}]}]}
            return {"key": c, "markets": [{"key": "h2h", "outcomes": [{"name": eqs[0], "price": x}, {"name": eqs[1], "price": y}]}]}
        bk = [casa(c, 1.83, 2.0, 1.87) for c in CASAS[:3]] + [casa("fanduel", 2.02, 1.8, 2.1)]
        return Resp({**cab, "bookmakers": bk} if "/events/" in ruta else [{**cab, "bookmakers": bk}], 477, 3)
    monkeypatch.setattr(oddsapi.urllib.request, "urlopen", red)
    return monkeypatch, ev, llam, tmp_path


def cli(est=None):
    return oddsapi.Cliente({}, AH, "k")


def test_ciclo_completo(mundo):
    mp, ev, llam, tmp = mundo
    mp.setenv("ODDS_API_KEY", "k")
    ps = motor.corrida(AH)
    val = {p["mercado"]: p for p in ps}
    assert set(val) == {"ml", "props"}
    p = val["ml"]
    assert p["casa"] == "fanduel" and p["ev"] >= .03 and .1 <= p["stake"] <= 1.5 and p["cuota_min"] < p["cuota"] and p["lectura"]
    assert val["props"]["stake"] <= .75 and sum(x["stake"] for x in ps) <= 2.0
    n = len(llam)
    assert len(motor.corrida(AH + timedelta(hours=1))) == 2 and len(llam) == n  # repetir no duplica ni gasta
    # termina el partido; el cierre se movió a favor
    fin = {**ev, "estado": "post", "fin": True, "gl": 110, "gv": 101, "dk": None}
    mp.setattr(fuentes, "proximos", lambda l, a, dias=2: [{**ev, "dk": {**ev["dk"], "ml": [-150, None, 130]}}] if l == "nba" else [])
    motor.corrida(AH + timedelta(hours=7), sin_red_odds=True)
    mp.setattr(fuentes, "proximos", lambda l, a, dias=2: [fin] if l == "nba" else [])
    ps = {p["mercado"]: p for p in motor.corrida(AH + timedelta(hours=12), sin_red_odds=True)}
    assert ps["ml"]["estado"] == ps["props"]["estado"] == "ganada" and ps["ml"]["clv"] > .1
    assert ps["ml"]["unidades"] == pytest.approx(ps["ml"]["stake"] * 1.02, abs=.01)
    libro = json.loads((tmp / "data/partidos.json").read_text())
    assert libro[0]["rm"] == 9
    d = json.loads((tmp / "docs/datos.json").read_text())
    assert d["valor"]["n"] == 2 and not d["validado"]
    assert "SECRETA" not in (tmp / "docs/datos.json").read_text() and "apiKey" not in (tmp / "data/estado.json").read_text()


def test_sin_clave_avisa_y_sigue(mundo):
    mp, *_ , tmp = mundo
    mp.delenv("ODDS_API_KEY", raising=False)
    assert motor.corrida(AH) == []
    assert "clave" in json.loads((tmp / "data/estado.json").read_text())["avisos"][0]


def test_analisis_exige_argumento_y_limites():
    c = {"id": "x", "partido": "e", "liga": "nba", "dep": "nba", "ini": "2026-12-24T00:00Z", "l": "A", "v": "B", "pick": "A gana", "mercado": "ml", "lado": "local", "linea": 0.0, "casa": "pinnacle", "cuota": 1.9, "p_mercado": .52, "p": .52, "ev": -.012, "accion": 1.0, "casas": 4}
    arg = ["El rival juega su segundo partido en dos noches", "Su base titular está fuera por lesión"]
    ok, _ = motor.toma_analisis([{"id": "x", "argumento": arg, "stake": 3}], [c], [], CFG, {}, AH)
    assert ok[0]["stake"] == .5 and ok[0]["tipo"] == "analisis" and ok[0]["cuota_min"] <= 1.9
    assert not motor.toma_analisis([{"id": "x", "argumento": ["corto"]}], [c], [], CFG, {}, AH)[0]
    assert not motor.toma_analisis([{"id": "x", "argumento": arg}], [{**c, "ev": -.08}], [], CFG, {}, AH)[0]
    assert not motor.toma_analisis([{"id": "x", "argumento": arg}], [{**c, "cuota": 1.4}], [], CFG, {}, AH)[0]


def test_empareja_no_confunde_equipos():
    t = "2026-12-26T15:00Z"
    ps = [{"id": i, "liga": "eng.1", "ini": t, "l": l, "v": v} for i, l, v in ((1, "Manchester City", "Arsenal"), (2, "Manchester United", "Chelsea"))]
    e, _ = oddsapi.empareja({"commence_time": "2026-12-26T15:00:00Z", "home_team": "Manchester United", "away_team": "Chelsea"}, ps)
    assert e["id"] == 2
    assert oddsapi.empareja({"commence_time": "2026-12-26T15:00:00Z", "home_team": "Everton", "away_team": "Fulham"}, ps)[0] is None


def test_clave_nueva_se_comprueba_gratis_antes_de_la_hora(mundo):
    mp, _, llam, tmp = mundo
    mp.setenv("ODDS_API_KEY", "k")
    for h in (4, 5):
        motor.corrida(AH.replace(hour=h))
    assert llam == ["sports"]
    assert json.loads((tmp / "data/estado.json").read_text())["creditos"]["quedan"] == 480


def _juegos(mins, otro=30, faltan=0):
    n = len(mins)
    return {"A": [{"juan": {"_eq": "A", "_min": m, "_uso": m / props.USO["nba"]["MIN"]}, **({"astro": {"_eq": "A", "_min": otro, "_uso": otro / props.USO["nba"]["MIN"]}} if i >= faltan else {})} for i, m in enumerate(mins)]}


def test_riesgo_por_baja_nueva_solo_afecta_el_menos_de():
    les = {"A": {"astro": ("Astro", "Out")}}
    r = props.riesgos("nba", _juegos([30] * 10), les)
    assert ("juan", "under") in r and ("juan", "over") not in r
    assert ("juan", "under") not in props.riesgos("nba", _juegos([30] * 10, faltan=8), les)  # ya faltaba: el promedio lo incluye
    assert ("juan", "under") not in props.riesgos("nba", _juegos([30] * 10, otro=10), les)  # suplente
    assert ("juan", "under") not in props.riesgos("nba", _juegos([30] * 10), {"A": {"astro": ("Astro", "Probable")}})


def test_riesgo_por_companero_en_duda():
    """Caso real 27-dic-2026: Kornet, menos de 6.5 rebotes, con Wembanyama Day-To-Day; no jugó y Kornet pasó de 13 a 22 minutos."""
    r = props.riesgos("nba", _juegos([13] * 10, otro=35), {"A": {"astro": ("Astro", "Day-To-Day")}})
    assert "en duda" in r["juan", "under"] and ("juan", "over") not in r


def test_riesgo_por_minutos_y_por_estar_lesionado():
    sube, baja = props.riesgos("nba", _juegos([18, 20, 18, 25, 27, 32, 31]), {}), props.riesgos("nba", _juegos([32, 31, 33, 32, 20, 21, 19]), {})
    assert ("juan", "under") in sube and ("juan", "over") not in sube
    assert ("juan", "over") in baja and ("juan", "under") not in baja
    r = props.riesgos("nba", _juegos([30] * 10), {"A": {"juan": ("Juan", "Day-To-Day")}})
    assert ("juan", "over") in r and ("juan", "under") in r


def test_lee_caja_nfl_uso():
    j = {"boxscore": {"players": [{"team": {"displayName": "A"}, "statistics": [{"name": "passing", "labels": ["C/ATT", "YDS"], "athletes": [{"athlete": {"displayName": "Q"}, "stats": ["23/30", "255"]}]}]}]}}
    d = props.lee_caja(j, "nfl")["q"]
    assert d["_uso"] == 2 and d["_eq"] == "A" and d["player_pass_yds"] == 255


@pytest.mark.parametrize("les", ["lesionado", "sin reporte"])
def test_prop_con_riesgo_no_se_juega(mundo, les):
    mp, *_, tmp = mundo
    mp.setenv("ODDS_API_KEY", "k")

    def rep(l, i):
        if les == "sin reporte":
            raise RuntimeError("caído")
        return {"Alfa Uno": {"juan perez": ("Juan Pérez", "Day-To-Day")}}
    mp.setattr(props, "lesiones", rep)
    assert {p["mercado"] for p in motor.corrida(AH)} == {"ml"}


def test_tope_de_props_por_dia():
    c = [({"mercado": "props", "prop": "player_points", "jugador": f"J{i}", "lado": "over", "linea": 9.5, "casa": "x", "cuota": 2.0, "p": .54, "p_mercado": .53, "ev": .08, "accion": 1.0, "casas": 4},
          {"id": f"e{i}", "liga": "nba", "ini": "2026-12-24T00:00Z", "l": "A", "v": "B"}, "nba", []) for i in range(9)]
    ps = motor.elige(c, [], CFG, {}, AH)
    assert len(ps) == CFG["props_max_dia"] and not motor.elige(c, ps, CFG, {}, AH + timedelta(hours=1))


def test_clv_usa_el_cierre_que_guarda_espn(mundo):
    mp, ev, _, _ = mundo
    mp.setenv("ODDS_API_KEY", "k")
    motor.corrida(AH)
    mp.setattr(fuentes, "cierre", lambda l, i: {"ml": [-200, None, 170]})
    mp.setattr(fuentes, "proximos", lambda l, a, dias=2: [{**ev, "estado": "post", "fin": True, "gl": 110, "gv": 101, "dk": None}] if l == "nba" else [])
    p = next(p for p in motor.corrida(AH + timedelta(hours=12), sin_red_odds=True) if p["mercado"] == "ml")
    assert p["clv"] > .25


def test_riesgo_por_estrella_con_minutos_limitados():
    """Caso real 23-dic-2026: Haliburton jugó 4 de 10 con ~20 minutos y estaba fuera; Nembhard anota el doble sin él."""
    assert ("juan", "under") in props.riesgos("nba", _juegos([30] * 10, otro=20.5, faltan=6), {"A": {"astro": ("Astro", "Out")}})


def test_yardas_una_jugada_larga_no_infla_el_mas_de():
    v = [0, 5, 0, 8, 4, 90, 6, 3]
    assert props.prob_over("player_reception_yds", v, 9.5) < .45  # el promedio es 14.5, pero solo pasó 1 de 8
    assert .4 < props.prob_over("player_reception_yds", [60, 55, 48, 70, 62, 51], 57.5) < .6
    assert props.prob_over("player_rush_yds", v, 3.5) > props.prob_over("player_rush_yds", v, 9.5)


def test_yardas_cuenta_ceros_de_quien_jugo(monkeypatch):
    monkeypatch.setattr(props, "jugaron", lambda r: {"A": {"kenneth walker": .7, "novato": .1}} if r["id"] == "1" else None)
    cajas = {"1": {"otro": {"_eq": "A", "player_rush_yds": 5.0}}, "2": {"kenneth walker iii": {"_eq": "A", "player_reception_yds": 12.0}}}
    props.pon_ceros([{"id": "1"}, {"id": "2"}], cajas)
    assert cajas["1"]["kenneth walker iii"]["player_reception_yds"] == 0.0 and cajas["1"]["otro"]["player_reception_yds"] == 0.0
    assert "novato" not in cajas["2"]


@pytest.mark.parametrize("js,estado", [({"A": {"juan perez": .3}}, "perdida"), ({"A": {"otro": .3}}, "anulada"), (None, "pendiente")])
def test_liquida_prop_nfl_sin_estadisticas(monkeypatch, js, estado):
    p = P(dep="nfl", liga="nfl", partido="n1", ini="2026-12-23T00:00Z", estado="pendiente", mercado="props", prop="player_reception_yds", jugador="Juan Pérez", linea=7.5, lado="over")
    monkeypatch.setattr(props, "caja", lambda l, i: {"alguien": {}})
    monkeypatch.setattr(props, "jugaron", lambda r: js)
    motor.cierra([p], {"n1": {"fin": True, "nulo": False, "gl": 20, "gv": 17}}, {}, AH, [])
    assert p["estado"] == estado


def test_lista_de_lesiones_completa(monkeypatch):
    def red(u):
        a = lambda n, e: {"athlete": {"displayName": n}, "status": e}
        if u.endswith("/injuries"):
            return {"injuries": [{"displayName": "A", "injuries": [a("Tucker Kraft", "Injured Reserve"), a("Uno", "Questionable")]}]}
        return {"injuries": [{"team": {"displayName": "A"}, "injuries": [a("Uno", "Out")]}]}
    monkeypatch.setattr(props, "bjson", red)
    r = props.lesiones("nfl", "prueba-lista")["A"]
    assert r["tucker kraft"][1] == "Injured Reserve" and r["uno"][1] == "Out"
    props._lesiones_liga.cache_clear(); props.lesiones.cache_clear()


@pytest.mark.parametrize("dep,dato,jugados,estado,falta", [
    ("nba", {"_min": 35}, 10, "Out", True), ("nba", {"_min": 35}, 10, "Day-To-Day", True), ("nba", {"_min": 35}, 1, "Out", False),
    ("nba", {"_min": 28}, 10, "Out", False), ("nba", {"_min": 35}, 10, "Probable", False),
    ("nfl", {"_pase": 33}, 9, "Questionable", True), ("nfl", {"_uso": 2}, 9, "Out", False)])
def test_bajas_que_callan_al_modelo(monkeypatch, dep, dato, jugados, estado, falta):
    cajas = {str(i): ({"astro": {"_eq": "A", **dato}} if i < jugados else {}) for i in range(10)}
    monkeypatch.setattr(props, "muestra", lambda p, a, n=10: ({"A": list(cajas), "B": []}, cajas, []))
    monkeypatch.setattr(props, "plantel", lambda l, eq: {})
    monkeypatch.setattr(props, "lesiones", lambda l, i: {"A": {"astro": ("Astro", estado)}})
    assert bool(props.bajas_modelo({"liga": dep, "id": "1", "l": "A", "v": "B"}, AH)) == falta


def test_con_baja_clave_el_precio_sale_solo_del_mercado(mundo):
    mp, _, _, tmp = mundo
    mp.setenv("ODDS_API_KEY", "k")
    mp.setattr(props, "bajas_modelo", lambda e, a: ["Astro (Alfa Uno): Out."])
    motor.corrida(AH)
    t = [c for c in json.loads((tmp / "data/tablero.json").read_text()) if c["mercado"] != "props"]
    assert t and all(c["p"] == c["p_mercado"] for c in t) and any("no opina" in x for x in t[0]["datos"])
    libro = json.loads((tmp / "data/partidos.json").read_text())
    assert libro[0]["baja"] == 1
    assert aprende.pesos([{**libro[0], "rm": 5, "rt": 220}], [])["nba"]["margen"]["n"] == 0


def test_sin_reporte_de_lesiones_el_modelo_no_opina(monkeypatch):
    def cae(*a): raise RuntimeError("caído")
    monkeypatch.setattr(props, "muestra", cae)
    assert props.bajas_modelo({"liga": "nba", "id": "1", "l": "A", "v": "B"}, AH)
    assert props.bajas_modelo({"liga": "eng.1", "id": "1", "l": "A", "v": "B"}, AH) == []


def test_riesgo_nfl_por_reemplazo_de_un_lesionado():
    """Caso real 25-dic-2026: Jonnu Smith pasó de ~25% a 59% de las jugadas al lesionarse Tucker Kraft."""
    js = {"A": [{"smith": {"_eq": "A", "_snap": s}, "kraft": {"_eq": "A", "_snap": k, "_uso": u}} for s, k, u in ((.25, .9, 1), (.3, .8, .6), (.12, .97, 1), (.13, .95, .4), (.59, .24, .8), (.59, .9, .9))]}
    r = props.riesgos("nfl", js, {})
    assert "59%" in r["smith", "under"] and ("smith", "over") not in r
    r = props.riesgos("nfl", {"A": [{"wr": {"_eq": "A", "_snap": .8}, **c} for c in js["A"]]}, {"A": {"kraft": ("Tucker Kraft", "Injured Reserve")}})
    assert ("wr", "under") in r and ("wr", "over") in r


def _vuelve(jugo, dep="nba", **dato):
    """Cajas del equipo A en orden: astro aparece donde jugo es 1."""
    return [{"juan": {"_eq": "A", "_min": 25}, **({"astro": {"_eq": "A", **dato}} if x else {})} for x in jugo]


@pytest.mark.parametrize("jugo,dep,dato,estado,plantel,vuelve", [
    ([1] * 10 + [0] * 12, "nba", {"_min": 33}, None, True, True),         # ya no está en el reporte
    ([1] * 10 + [0] * 12, "nba", {"_min": 33}, "Day-To-Day", True, True),
    ([1] * 10 + [0] * 12, "nba", {"_min": 33}, "Out", True, False),
    ([1] * 10 + [0] * 12, "nba", {"_min": 33}, None, False, False),       # ya no es del equipo
    ([1] * 10 + [0] * 12, "nba", {"_min": 20}, None, True, False),
    ([1] * 10 + [0] * 2, "nba", {"_min": 33}, None, True, False),         # pocas ausencias: el promedio casi no cambia
    ([1] * 8 + [0] * 4 + [1] * 3, "nba", {"_min": 33}, None, True, True), # ya volvió, pero el promedio aún trae juegos sin él
    ([1] * 8 + [0], "nfl", {"_uso": 1.4}, None, True, True),
    ([1] * 8 + [0], "nfl", {"_uso": 2, "_pase": 32}, None, True, False)])
def test_figuras_que_vuelven(monkeypatch, jugo, dep, dato, estado, plantel, vuelve):
    monkeypatch.setattr(props, "plantel", lambda l, eq: {"astro": "Astro"} if plantel else {})
    v = props.vuelven(dep, "A", _vuelve(jugo, **dato), {"astro": ("Astro", estado)} if estado else {})
    assert [x["nombre"] for x in v] == (["Astro"] if vuelve else [])


def test_regreso_solo_afecta_el_mas_de():
    js = {"A": _vuelve([0] * 10)}
    r = props.riesgos("nba", js, {}, {"A": [{"j": "astro", "nombre": "Astro", "faltas": 10}]})
    assert "Astro" in r["juan", "over"] and ("juan", "under") not in r


@pytest.mark.parametrize("minutos,ausente,calla", [(35, 8, True), (35, 4, False), (29, 8, False)])
def test_regreso_de_figura_calla_al_modelo(monkeypatch, minutos, ausente, calla):
    cs = _vuelve([1] * 12 + [0] * ausente, _min=minutos)
    cajas = {str(i): c for i, c in enumerate(cs)}
    monkeypatch.setattr(props, "muestra", lambda p, a, n=10: ({"A": list(cajas)[-n:], "B": []}, cajas, []))
    monkeypatch.setattr(props, "lesiones", lambda l, i: {})
    monkeypatch.setattr(props, "plantel", lambda l, eq: {"astro": "Astro"})
    assert bool(props.bajas_modelo({"liga": "nba", "id": "1", "l": "A", "v": "B"}, AH)) == calla


def test_plantel_lee_lista_plana_y_por_grupos(monkeypatch):
    def red(u):
        if "/roster" in u:
            assert "/teams/7/" in u
            return {"athletes": [{"displayName": "Uno Jr."}] if "basketball" in u else [{"position": "offense", "items": [{"displayName": "Dos"}]}]}
        return {"sports": [{"leagues": [{"teams": [{"team": {"id": "7", "displayName": "A"}}]}]}]}
    monkeypatch.setattr(props, "bjson", red)
    for f in (props._equipos, props.plantel):
        f.cache_clear()
    assert list(props.plantel("nba", "A").values()) == ["Uno Jr."] and list(props.plantel("nfl", "A").values()) == ["Dos"]
    for f in (props._equipos, props.plantel):
        f.cache_clear()


def test_recientes_marca_el_regreso_y_usa_solo_10_juegos(monkeypatch):
    cs = [{"juan": {"_eq": "A", "_min": 25, "player_points": 12.0}, **({"astro": {"_eq": "A", "_min": 34, "player_points": 27.0}} if i < 8 else {})} for i in range(20)]
    h = [{"id": str(i), "f": f"2026-11-{i + 1:02d}T00:00Z", "l": "A", "v": f"R{i}"} for i in range(20)]
    monkeypatch.setattr(props, "historia", lambda l: h)
    monkeypatch.setattr(props, "caja", lambda l, i: cs[int(i)])
    monkeypatch.setattr(props, "lesiones", lambda l, i: {})
    monkeypatch.setattr(props, "plantel", lambda l, eq: {"astro": "Astro"})
    rec, ries = props.recientes({"liga": "nba", "id": "x", "l": "A", "v": "B"}, AH)
    assert len(rec["player_points", "juan"]) == 10 and ("player_points", "astro") not in rec
    assert ("juan", "over") in ries
