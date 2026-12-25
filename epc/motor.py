"""Una corrida completa. Se puede repetir las veces que haga falta: no duplica picks ni gasta créditos de más."""
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from . import aprende, fuentes, mat, mercado, props
from .fuentes import LIGAS, RAIZ, fecha, guarda, lee
from .modelos import entrena
from .oddsapi import PROPS, Cliente, ErrorOdds, empareja, libros, libros_props
import json

CERRADO = ("ganada", "perdida", "push", "anulada")


def lectura(m, dep, e, c=None):
    """Datos objetivos del partido para acompañar el pick."""
    out = []
    if c and c["mercado"] == "props":
        v = c.get("ultimos") or []
        if v:
            pasa = sum(x > c["linea"] for x in v)
            out.append(f"Pasó de {c['linea']:g} en {pasa} de sus últimos {len(v)} juegos; {f'mediana {statistics.median(v):.1f}' if c['prop'] in props.YARDAS else f'promedio {sum(v) / len(v):.1f}'}.")
        else:
            out.append("Sin muestra propia suficiente: el valor sale solo de comparar casas.")
        return out
    for eq in (e["l"], e["v"]):
        f = m.forma.get(eq)
        if not f:
            continue
        g = sum(a > b for a, b in f)
        if dep == "tenis":
            out.append(f"{eq}: {g}-{len(f) - g} en sus últimos {len(f)} partidos.")
        else:
            t = f"{eq}: ganó {g} de sus últimos {len(f)}, diferencia media {sum(a - b for a, b in f) / len(f):+.1f}"
            u = m.ult.get(eq)
            d = (fecha(e["ini"]) - u).total_seconds() / 86400 if u else None
            out.append(t + (f", con {d:.0f} días de descanso." if d and d < 20 else "."))
    if dep == "nba":
        for eq in (e["l"], e["v"]):
            u = m.ult.get(eq)
            if u and (fecha(e["ini"]) - u).total_seconds() < 30 * 3600:
                out.append(f"{eq} juega su segundo partido en dos noches.")
    if e.get("abre"):
        out.append("Abridores: " + " (local) vs ".join(x or "por definir" for x in e["abre"]) + " (visita).")
    return out


def precio_minimo(p, accion, umbral):
    """Peor cuota que conserva el EV mínimo."""
    return (1 + umbral / accion) / p


def arma_pick(c, e, dep, cfg, seg, ahora, tipo="valor"):
    s = seg.get(f"{dep}|{c['mercado']}", {"confianza": 1.0, "factor": 1.0, "pausa": False})
    ea = c["ev"] * s["confianza"] if c["ev"] > 0 else c["ev"]
    c = {**c, "ev_aj": round(ea, 4), "p_aj": (1 + ea / c["accion"]) / c["cuota"]}
    um = cfg["ev_minimo_props"] if c["mercado"] == "props" else cfg["ev_minimo"]
    p = {"id": f"{e['id']}|{c['mercado']}|{c.get('jugador', '')}|{c.get('prop', '')}|{tipo}", "partido": e["id"], "liga": e["liga"], "dep": dep, "tipo": tipo, "ini": e["ini"], "l": e["l"], "v": e["v"],
         "creado": ahora.strftime("%Y-%m-%dT%H:%MZ"), "estado": "pendiente", **c}
    p.pop("ultimos", None)
    p["p_aj"] = round(p["p_aj"], 4)
    if c["mercado"] == "props":
        p["pick"] = f"{c['jugador']}, {'más' if c['lado'] == 'over' else 'menos'} de {c['linea']:g} {PROPS[dep][c['prop']]}"
    else:
        p["pick"] = mercado.texto(c, e["l"], e["v"])
    p["cuota_min"] = round(max(cfg["momio_minimo_decimal"], precio_minimo(p["p_aj"], c["accion"], um if tipo == "valor" else cfg["analisis_ev_minimo"])) + .0049, 2)
    p["stake"] = mercado.stake(p, cfg, s["factor"]) if tipo == "valor" else cfg["analisis_tope_u"]
    p["pausado"] = s["pausa"]
    return p


def pasa_filtro(c, cfg, confianza=1.0):
    um = cfg["ev_minimo_props"] if c["mercado"] == "props" else cfg["ev_minimo"]
    return not c.get("riesgo") and c["cuota"] >= cfg["momio_minimo_decimal"] and c["ev"] * confianza >= um and c["ev"] <= cfg["ev_maximo_creible"]


def elige(cands, picks, cfg, seg, ahora):
    """Convierte candidatos en picks: uno por mercado y partido, con topes por partido y por día."""
    ya = {p["id"] for p in picks}
    hoy = ahora.strftime("%Y-%m-%d")
    dia = sum(p["stake"] for p in picks if p["creado"][:10] == hoy and p["tipo"] == "valor")
    n_props = sum(p["creado"][:10] == hoy and p["tipo"] == "valor" and p["mercado"] == "props" for p in picks)
    por = {}
    for p in picks:
        por[p["partido"]] = por.get(p["partido"], 0) + p["stake"]
    nuevos = []
    orden = sorted(cands, key=lambda t: -t[0]["ev"] * seg.get(f"{t[2]}|{t[0]['mercado']}", {}).get("confianza", 1))
    for c, e, dep, lec in orden:
        s = seg.get(f"{dep}|{c['mercado']}", {})
        if not pasa_filtro(c, cfg, s.get("confianza", 1.0)):
            continue
        p = arma_pick(c, e, dep, cfg, seg, ahora)
        if p["id"] in ya or (c["mercado"] == "props" and n_props >= cfg["props_max_dia"]):
            continue
        if not p["pausado"]:
            u = min(p["stake"], cfg["tope_partido_u"] - por.get(e["id"], 0), cfg["tope_dia_u"] - dia)
            if u < .1:
                continue
            p["stake"] = round(u, 2)
            por[e["id"]] = por.get(e["id"], 0) + u
            dia += u
        p["lectura"] = lec
        n_props += c["mercado"] == "props"
        ya.add(p["id"])
        nuevos.append(p)
    return nuevos


def toma_analisis(prop, tablero, picks, cfg, seg, ahora):
    """Picks con EV negativo o chico que traen argumento deportivo (data/analisis.json)."""
    ya, avisos, nuevos = {p["id"] for p in picks}, [], []
    hoy = ahora.strftime("%Y-%m-%d")
    n = sum(p["tipo"] == "analisis" and p["creado"][:10] == hoy for p in picks)
    idx = {c["id"]: c for c in tablero}
    for a in prop or []:
        c = idx.get(a.get("id"))
        if not c or fecha(c["ini"]) <= ahora:
            continue
        arg = [x for x in a.get("argumento", []) if len(str(x)) > 20]
        if len(arg) < 2 or c["cuota"] < cfg["momio_minimo_decimal"] or not cfg["analisis_ev_minimo"] <= c["ev"] < cfg["ev_minimo"]:
            avisos.append(f"Análisis descartado ({c['pick']}): no cumple cuota, EV o al menos 2 argumentos.")
            continue
        if n >= cfg["analisis_max_dia"]:
            break
        e = {"id": c["partido"], "liga": c["liga"], "ini": c["ini"], "l": c["l"], "v": c["v"]}
        base = {k: c[k] for k in ("mercado", "lado", "linea", "casa", "cuota", "p_mercado", "p", "ev", "accion", "casas", "jugador", "prop", "p_modelo") if k in c}
        p = arma_pick(base, e, c["dep"], cfg, seg, ahora, "analisis")
        if p["id"] in ya or any(q["partido"] == p["partido"] and q["mercado"] == p["mercado"] for q in picks):
            continue
        p["stake"] = min(cfg["analisis_tope_u"], float(a.get("stake", cfg["analisis_tope_u"])))
        p["lectura"] = arg
        nuevos.append(p)
        n += 1
    return nuevos, avisos


def cierra(picks, eventos, cierres, ahora, avisos):
    for p in picks:
        if p["estado"] in CERRADO or fecha(p["ini"]) > ahora:
            continue
        e = eventos.get(p["partido"])
        if e is None:
            try:
                dia = fecha(p["ini"])
                for d in (0, -1):
                    for x in fuentes.marcador(p["liga"], (dia + timedelta(days=d)).strftime("%Y%m%d")):
                        eventos.setdefault(x["id"], x)
                e = eventos.get(p["partido"])
            except RuntimeError as x:
                avisos.append(str(x))
        viejo = ahora - fecha(p["ini"]) > timedelta(days=4)
        if e is None or not (e["fin"] or e["nulo"]):
            if viejo:
                p.update(estado="anulada", unidades=0.0, por_u=0.0)
            continue
        if e["nulo"]:
            p.update(estado="anulada", unidades=0.0, por_u=0.0)
            continue
        gl, gv = e["gl"], e["gv"]
        if p["dep"] == "tenis" and p["mercado"] != "ml":
            gl, gv = (sum(x) for x in e["sets"])
        if p["mercado"] == "props":
            try:
                caja = props.caja(p["liga"], p["partido"])
                j = props.limpia(p["jugador"])
                if p["dep"] == "nfl" and j not in caja:  # ¿jugó sin estadísticas (cuenta como 0) o no jugó (se anula)?
                    js = props.jugaron(p)
                    if js is None and ahora - fecha(p["ini"]) < timedelta(days=12):
                        continue
                    if any(props.sin_sufijo(j) in x for x in (js or {}).values()):
                        caja[j] = {}
                r, st = aprende.liquida_prop(p, caja)
            except RuntimeError as x:
                avisos.append(str(x))
                continue
        else:
            r, st = aprende.liquida(p, gl, gv)
        p.update(estado=st, por_u=round(r, 4), unidades=round(r * p["stake"], 3), marcador=f"{e['gl']}-{e['gv']}")
        dk = None
        if p["mercado"] != "props" and p["dep"] != "tenis":
            try:  # la de ESPN tras el partido es el cierre real; la vista antes queda de respaldo
                dk = fuentes.cierre(p["liga"], p["partido"])
            except RuntimeError:
                pass
            dk = dk or cierres.get(p["partido"])
        if dk:
            q = mercado.prob_cierre(p["dep"], dk, p["mercado"], p["lado"], p["linea"])
            if q:
                p["clv"] = round(mat.ev(q[0], p["cuota"], q[1]), 4)
                p["cierre_justo"] = round(1 / q[0], 3)


def corrida(ahora=None, cliente=None, sin_red_odds=False):
    ahora = ahora or datetime.now(timezone.utc)
    cfg = json.loads((RAIZ / "config.json").read_text())
    est, picks, libro = lee("estado.json", {}), lee("picks.json", []), lee("partidos.json", [])
    tablero = lee("tablero.json", [])
    avisos = []

    def carga(l):
        try:
            h = est.get("hist", {}).get(l, "")
            if h[:13] <= (ahora - timedelta(hours=5)).strftime("%Y-%m-%dT%H"):
                fuentes.actualiza_historia(l, ahora)
                est.setdefault("hist", {})[l] = ahora.strftime("%Y-%m-%dT%H:%MZ")
            return l, fuentes.proximos(l, ahora), None
        except Exception as x:
            return l, [], f"{LIGAS[l][3]}: no se pudieron leer los partidos ({x})."
    por_liga = {}
    with ThreadPoolExecutor(5) as x:
        for l, ev, av in x.map(carga, LIGAS):
            por_liga[l] = ev
            if av:
                avisos.append(av)
    if not any(por_liga.values()):
        raise SystemExit("Ninguna fuente respondió: no se cambió nada.")
    eventos = {e["id"]: e for l in por_liga.values() for e in l}

    # cierre: última cuota de DraftKings vista antes de empezar
    cierres = est.setdefault("cierres", {})
    for e in eventos.values():
        if e["estado"] == "pre" and e.get("dk") and ahora < fecha(e["ini"]) < ahora + timedelta(hours=40):
            cierres[e["id"]] = e["dk"]

    cierra(picks, eventos, cierres, ahora, avisos)

    # modelos: fútbol entrena por liga
    modelos = {}
    for l, (dep, *_) in LIGAS.items():
        modelos[l] = entrena(dep, fuentes.historia(l))

    def propio(e):
        dep, m = LIGAS[e["liga"]][0], modelos[e["liga"]]
        r = {"l": e["l"], "v": e["v"], "f": e["ini"], "p": e.get("abre"), "mejor5": e.get("mejor5")}
        if not m.listo(r):
            return None
        x = m.predice(r)
        return x if dep == "tenis" else (x[0] - x[1], x[0] + x[1])

    _faltas = {}

    def faltas(e):
        if e["id"] not in _faltas:
            _faltas[e["id"]] = props.bajas_modelo(e, ahora)
        return _faltas[e["id"]]

    # libro de aprendizaje: todos los partidos con cuota, se apueste o no
    vistos = {r["id"]: r for r in libro}
    for e in eventos.values():
        dep = LIGAS[e["liga"]][0]
        r = vistos.get(e["id"])
        if r and e["fin"]:
            if dep == "tenis":
                r.setdefault("y", e["gl"])
            else:
                r.setdefault("rm", e["gl"] - e["gv"]); r.setdefault("rt", e["gl"] + e["gv"])
        elif not r and e["estado"] == "pre" and e.get("dk") and dep != "tenis" and e.get("tipo") != 1 and fecha(e["ini"]) < ahora + timedelta(hours=36):
            pm, mk = propio(e), mercado.implicito(dep, {"dk": mercado.dk_a_libro(e["dk"])}, {}, una=True)
            if pm and mk:
                libro.append({"id": e["id"], "dep": dep, "liga": e["liga"], "f": e["ini"], "mm": round(pm[0], 2), "mt": round(pm[1], 2), "km": round(mk[0], 2), "kt": round(mk[1], 2), **({"baja": 1} if faltas(e) else {})})
    W, seg = aprende.pesos(libro, picks), aprende.segmentos(picks)
    peso = lambda d: {k: v["w"] for k, v in W[d].items()}

    # cuotas de varias casas: una vez al día por liga, según presupuesto
    cli = cliente or Cliente(est, ahora)
    hoy = ahora.strftime("%Y-%m-%d")
    pedidos = est.setdefault("consultas", {})
    if est.get("dia_consultas") != hoy:
        est["dia_consultas"] = hoy
        pedidos.clear()
    lim = ahora + timedelta(hours=cfg["horas_adelante"])
    cands, nuevo_tablero = [], None
    if not sin_red_odds and not cli.clave:
        avisos.append("Falta la clave de Odds API (secreto ODDS_API_KEY): no se buscan picks nuevos.")
    elif not sin_red_odds and "quedan" not in cli.e and ahora.hour < cfg["hora_consulta_utc"]:
        try:  # clave recién puesta: se comprueba con una consulta que no gasta créditos
            cli.abre()
        except ErrorOdds as x:
            avisos.append(str(x) + ".")
    elif not sin_red_odds and ahora.hour >= cfg["hora_consulta_utc"] and not pedidos.get("_listo"):
        nuevo_tablero = []

        def procesa(ev, ps):
            e, inv = empareja(ev, ps)
            if not e or e["estado"] != "pre" or e.get("tipo") == 1:
                return None
            dep = LIGAS[e["liga"]][0]
            lb, pm, fal = libros(ev, inv), propio(e), faltas(e)
            if fal:  # el mercado ya sabe de la baja y el modelo no: solo se comparan casas
                pm = None
                for r in libro:
                    if r["id"] == e["id"]:
                        r["baja"] = 1
            cs, mk = mercado.candidatos(dep, lb, pm, peso(dep), cfg["peso_casa"])
            lec = lectura(modelos[e["liga"]], dep, e) + [f"{x} El modelo no opina: el precio sale solo de comparar casas." for x in fal]
            if dep == "tenis" and pm is not None and e["id"] not in vistos:
                q = mercado.consenso({c: b["ml"][::2] for c, b in lb.items() if "ml" in b}, cfg["peso_casa"])
                if q:
                    libro.append({"id": e["id"], "dep": dep, "liga": e["liga"], "f": e["ini"], "pm": round(pm, 4), "pk": round(q[0], 4)})
            for c in cs:
                cands.append((c, e, dep, lec))
                nuevo_tablero.append(_fila_tablero(c, e, dep, lec))
            return e
        try:
            activos = cli.abre()
            for l in cfg["orden"]:
                ps = [e for e in por_liga[l] if e["estado"] == "pre" and ahora < fecha(e["ini"]) < lim and e.get("tipo") != 1]
                k = LIGAS[l][2]
                if ps and k in activos and l not in pedidos and cli.alcanza(3):
                    evs = cli.cuotas(k, "h2h,spreads,totals", cfg["casas"], ahora, lim)
                    pedidos[l] = len(evs)
                    perd = [ev for ev in evs if procesa(ev, ps) is None]
                    if perd:
                        avisos.append(f"{LIGAS[l][3]}: {len(perd)} de {len(evs)} partidos sin emparejar con ESPN.")
            torneos = sorted(k for k in activos if k.startswith(("tennis_atp", "tennis_wta")) and "doubles" not in k)
            costo = len(cfg["mercados_tenis"].split(","))
            for k in torneos[:cfg["torneos_tenis_max"]]:
                if k not in pedidos and cli.alcanza(costo):
                    evs = cli.cuotas(k, cfg["mercados_tenis"], cfg["casas"], ahora, lim)
                    pedidos[k] = len(evs)
                    for ev in evs:
                        procesa(ev, por_liga["atp" if "_atp" in k else "wta"])
            # props: el partido con mayor total que quepa en el presupuesto
            for l in ("nfl", "nba", "mlb"):
                dep, k = l, LIGAS[l][2]
                if not pedidos.get(l) or not cli.alcanza(len(PROPS[dep])):
                    continue
                ps = [e for e in por_liga[l] if e["estado"] == "pre" and ahora + timedelta(hours=1) < fecha(e["ini"]) < lim]
                for ev in cli.pide(f"sports/{k}/events"):
                    e, _ = empareja(ev, ps)
                    if not e or not cli.alcanza(len(PROPS[dep])) or f"props|{e['id']}" in pedidos:
                        continue
                    lb = libros_props(cli.props(k, ev["id"], PROPS[dep], cfg["casas"]))
                    pedidos[f"props|{e['id']}"] = len(lb)
                    if lb:
                        rec, ries = props.recientes(e, ahora)
                        for c in props.candidatos(lb, rec, dep, W["props"]["margen"]["w"], cfg["peso_casa"], ries):
                            lec = lectura(modelos[l], dep, e, c)
                            cands.append((c, e, dep, lec))
                            nuevo_tablero.append(_fila_tablero(c, e, dep, lec))
            pedidos["_listo"] = True
        except (ErrorOdds, RuntimeError) as x:
            avisos.append(str(x) + ".")
        nuevos = elige(cands, picks, cfg, seg, ahora)
        picks += nuevos
        if nuevo_tablero:
            nuevo_tablero.sort(key=lambda c: -c["ev"])
            tablero = [c for c in nuevo_tablero if c["ev"] >= cfg["analisis_ev_minimo"] and c["cuota"] >= cfg["momio_minimo_decimal"]]
    mas, av = toma_analisis(lee("analisis.json", []), tablero, picks, cfg, seg, ahora)
    picks += mas
    avisos += av

    vivos = {p["partido"] for p in picks if p["estado"] not in CERRADO}
    est["cierres"] = {k: v for k, v in cierres.items() if k in vivos or k in eventos}
    est.update(actualizado=ahora.strftime("%Y-%m-%dT%H:%MZ"), avisos=avisos)
    guarda("estado.json", est)
    guarda("picks.json", picks, lineas=True)
    guarda("partidos.json", libro, lineas=True)
    guarda("tablero.json", tablero, lineas=True)
    from .panel import publica
    publica(cfg, est, picks, tablero, W, aprende.segmentos(picks), ahora)
    pend = [p for p in picks if p["estado"] == "pendiente"]
    print(f"{est['actualizado']} · {len(eventos)} partidos · {len(libro)} en el libro · {len(pend)} picks pendientes · créditos {est.get('creditos', {}).get('quedan', '?')}")
    for a in avisos:
        print("AVISO:", a)
    return picks


def _fila_tablero(c, e, dep, lec):
    f = {k: v for k, v in c.items() if k != "ultimos"}
    f.update(partido=e["id"], liga=e["liga"], dep=dep, ini=e["ini"], l=e["l"], v=e["v"], datos=lec,
             id=f"{e['id']}|{c['mercado']}|{c['lado']}|{c['linea']:g}|{c.get('jugador', '')}|{c.get('prop', '')}")
    f["pick"] = mercado.texto(c, e["l"], e["v"]) if c["mercado"] != "props" else f"{c['jugador']}, {'más' if c['lado'] == 'over' else 'menos'} de {c['linea']:g} {PROPS[dep][c['prop']]}"
    return f


if __name__ == "__main__":
    corrida(sin_red_odds="--sin-odds" in sys.argv)
