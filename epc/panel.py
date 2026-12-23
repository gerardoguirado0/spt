"""Datos para el tablero (docs/) y CSV importable en la página El Pick Club."""
import csv
import json
from .aprende import resumen, validado
from .fuentes import LIGAS, RAIZ
from .mat import us
from .mercado import NOMBRE

DEP = {"futbol": "Fútbol", "tenis": "Tenis", "nfl": "NFL", "nba": "NBA", "mlb": "MLB"}


def publica(cfg, est, picks, tablero, W, seg, ahora):
    ok, motivo = validado(picks)
    val = [p for p in picks if p["tipo"] == "valor" and not p["pausado"]]
    ana = [p for p in picks if p["tipo"] == "analisis"]
    grupo = lambda ps, f: [{"k": k, **resumen([p for p in ps if f(p) == k])} for k in sorted({f(p) for p in ps if p["estado"] != "pendiente"})]
    vista = [{**p, "us": us(p["cuota"]), "us_min": us(p["cuota_min"]), "liga_n": LIGAS[p["liga"]][3], "mercado_n": NOMBRE[p["mercado"]]} for p in picks]
    d = {"actualizado": est["actualizado"], "avisos": est["avisos"], "creditos": est.get("creditos", {}), "meta": .10, "validado": ok, "motivo": motivo,
         "valor": resumen(val), "analisis": resumen(ana), "por_dep": grupo(val, lambda p: DEP[p["dep"]]), "por_mercado": grupo(val, lambda p: NOMBRE[p["mercado"]]),
         "pendientes": sorted([p for p in vista if p["estado"] == "pendiente"], key=lambda p: p["ini"]),
         "cerrados": sorted([p for p in vista if p["estado"] != "pendiente"], key=lambda p: p["ini"], reverse=True)[:60],
         "pesos": [{"k": DEP.get(k, "Props"), "margen": v["margen"], "total": v["total"]} for k, v in W.items()],
         "segmentos": [{"k": f"{DEP[k.split('|')[0]]} · {NOMBRE[k.split('|')[1]]}", **s} for k, s in seg.items()], "candidatos": len(tablero)}
    (RAIZ / "docs").mkdir(exist_ok=True)
    (RAIZ / "docs/datos.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
    mk = {"ml": "ML", "spread": "Spread", "total": "O/U", "props": "Props"}
    es = {"pendiente": "Pendiente", "ganada": "Ganada", "perdida": "Perdida", "push": "Push", "anulada": "Push"}
    with open(RAIZ / "docs/picks.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow("fecha,deporte,mercado,descripcion,cuota_decimal,ev_pct,stake_u,estado,casa,cuota_cierre,etiquetas,notas".split(","))
        for p in picks:
            if p["stake"] > 0:
                w.writerow([p["ini"][:10], DEP[p["dep"]], mk[p["mercado"]], f"{p['l']} vs {p['v']}: {p['pick']}", p["cuota"], round(p["ev"] * 100, 2), p["stake"], es[p["estado"]], p["casa"], p.get("cierre_justo", ""), f"algoritmo {p['tipo']}", " ".join(p.get("lectura", []))])
