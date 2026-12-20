"""
Comparativa de rendimiento ANTES y DESPUÉS de los índices (EXPLAIN ANALYZE + latencia en ms).

Con solo ~120 pedidos cualquier consulta tarda < 1 ms y los índices no se notan, por eso
primero se generan pedidos SIMULADOS (código 'SIM-...') únicamente para esta prueba.

Uso (desde la raíz del proyecto):
  python perf/benchmark.py --poblar 100000   # 1) inserta 100 000 pedidos simulados
  python perf/benchmark.py --medir           # 2) mide sin índices, crea índices, vuelve a medir
  python perf/benchmark.py --limpiar         # 3) (opcional) borra los pedidos simulados
"""
import argparse
import json
import random
import statistics
import sys
import time
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from api.database import engine  # noqa: E402
from api.main import app  # noqa: E402

RES = RAIZ / "perf" / "resultados"
RES.mkdir(parents=True, exist_ok=True)
INDICES = {"idx_pedidos_estado_fecha": "pedidos", "idx_pedidos_fecha": "pedidos"}

# Consultas equivalentes a las que ejecuta la API en cada endpoint medido
CASOS = [
    {
        "nombre": "Q1 Listado filtrado por estado",
        "endpoint": "/pedidos?estado=pendiente&page=1&size=20",
        "sql": """SELECT p.pedido_id, p.codigo, p.fecha, p.estado, p.total, c.cliente_id, c.nombre, pa.codigo_iso
                  FROM pedidos p JOIN clientes c ON c.cliente_id = p.cliente_id
                  JOIN paises pa ON pa.pais_id = c.pais_id
                  WHERE p.estado = 'pendiente'
                  ORDER BY p.fecha DESC, p.pedido_id DESC LIMIT 20 OFFSET 0""",
    },
    {
        "nombre": "Q2 Listado por rango de fechas",
        "endpoint": "/pedidos?fecha_desde=2025-06-01&fecha_hasta=2025-06-07&page=1&size=20",
        "sql": """SELECT p.pedido_id, p.codigo, p.fecha, p.estado, p.total, c.cliente_id, c.nombre, pa.codigo_iso
                  FROM pedidos p JOIN clientes c ON c.cliente_id = p.cliente_id
                  JOIN paises pa ON pa.pais_id = c.pais_id
                  WHERE p.fecha >= '2025-06-01' AND p.fecha <= '2025-06-07'
                  ORDER BY p.fecha DESC, p.pedido_id DESC LIMIT 20 OFFSET 0""",
    },
    {
        "nombre": "Q3 Reporte ventas por país (1 mes)",
        "endpoint": "/reportes/ventas-por-pais?fecha_desde=2025-06-01&fecha_hasta=2025-06-30",
        "sql": """SELECT pa.codigo_iso, pa.nombre, COUNT(DISTINCT p.pedido_id) AS pedidos,
                         COUNT(DISTINCT c.cliente_id) AS clientes, SUM(d.cantidad) AS unidades,
                         SUM(d.cantidad * d.precio_unitario) AS ventas
                  FROM pedidos p JOIN clientes c ON c.cliente_id = p.cliente_id
                  JOIN paises pa ON pa.pais_id = c.pais_id
                  JOIN detalle_pedido d ON d.pedido_id = p.pedido_id
                  WHERE p.fecha >= '2025-06-01' AND p.fecha <= '2025-06-30' AND p.estado <> 'cancelado'
                  GROUP BY pa.pais_id, pa.codigo_iso, pa.nombre ORDER BY ventas DESC""",
    },
]


def poblar(n):
    random.seed(7)
    with engine.connect() as c:
        clientes = [r[0] for r in c.execute(text("SELECT cliente_id FROM clientes"))]
        productos = [(r[0], float(r[1])) for r in c.execute(text("SELECT producto_id, precio FROM productos"))]
        ultimo = c.execute(text("SELECT COUNT(*) FROM pedidos WHERE codigo LIKE 'SIM-%'")).scalar_one()
    if not clientes or not productos:
        sys.exit("Primero ejecute el ETL (etl/etl.py)")
    estados = ["entregado"] * 6 + ["enviado"] * 2 + ["pendiente", "cancelado"]
    inicio, lote = date(2024, 1, 1), 5000
    print(f"Insertando {n} pedidos simulados (fechas 2024-2025)...")
    t0 = time.perf_counter()
    for desde in range(ultimo, ultimo + n, lote):
        hasta = min(desde + lote, ultimo + n)
        peds, dets = [], []
        for i in range(desde, hasta):
            items = random.sample(productos, random.randint(1, 3))
            cant = [random.randint(1, 4) for _ in items]
            peds.append({"codigo": f"SIM-{i + 1:07d}", "cliente_id": random.choice(clientes),
                         "fecha": inicio + timedelta(days=random.randint(0, 730)),
                         "estado": random.choice(estados),
                         "total": round(sum(p[1] * q for p, q in zip(items, cant)), 2)})
            dets.append((items, cant))
        with engine.begin() as c:  # cada lote es una transacción
            c.execute(text("INSERT INTO pedidos (codigo, cliente_id, fecha, estado, total) "
                           "VALUES (:codigo, :cliente_id, :fecha, :estado, :total)"), peds)
            ids = dict(c.execute(text("SELECT codigo, pedido_id FROM pedidos WHERE codigo BETWEEN :a AND :b"),
                                 {"a": peds[0]["codigo"], "b": peds[-1]["codigo"]}).all())
            filas = [{"pedido_id": ids[p["codigo"]], "producto_id": prod[0], "cantidad": q, "precio": prod[1]}
                     for p, (items, cant) in zip(peds, dets) for prod, q in zip(items, cant)]
            c.execute(text("INSERT INTO detalle_pedido (pedido_id, producto_id, cantidad, precio_unitario) "
                           "VALUES (:pedido_id, :producto_id, :cantidad, :precio)"), filas)
        print(f"  {hasta - ultimo:>7} / {n}", end="\r")
    with engine.begin() as c:
        c.execute(text("ANALYZE TABLE pedidos, detalle_pedido"))
    print(f"\nListo en {time.perf_counter() - t0:.1f} s")


def limpiar():
    with engine.begin() as c:
        n = c.execute(text("DELETE FROM pedidos WHERE codigo LIKE 'SIM-%'")).rowcount
    print(f"Eliminados {n} pedidos simulados (y su detalle por ON DELETE CASCADE)")


def indices_existentes(c):
    return {r[0] for r in c.execute(text(
        "SELECT DISTINCT index_name FROM information_schema.statistics "
        "WHERE table_schema = DATABASE() AND table_name IN ('pedidos', 'detalle_pedido')"))}


def quitar_indices():
    with engine.begin() as c:
        for nombre, tabla in INDICES.items():
            if nombre in indices_existentes(c):
                c.execute(text(f"DROP INDEX {nombre} ON {tabla}"))  # nombres fijos del script, no del usuario


def crear_indices():
    sentencias = [s.strip() for s in (RAIZ / "sql" / "indices.sql").read_text(encoding="utf-8").split(";")]
    with engine.begin() as c:
        for s in sentencias:
            lineas = [ln for ln in s.splitlines() if ln.strip() and not ln.strip().startswith("--")]
            s = "\n".join(lineas)
            if s.upper().startswith("CREATE INDEX"):
                print("  " + " ".join(s.split()))
                c.execute(text(s))
        c.execute(text("ANALYZE TABLE pedidos, detalle_pedido"))


def medir(fase, cliente, repeticiones=30):
    resultados = []
    with engine.connect() as c:
        for caso in CASOS:
            plan = c.execute(text("EXPLAIN ANALYZE " + caso["sql"])).scalar_one()
            sql_ms = []
            for _ in range(repeticiones):
                t = time.perf_counter(); c.execute(text(caso["sql"])).all(); sql_ms.append((time.perf_counter() - t) * 1000)
            for _ in range(3):
                cliente.get(caso["endpoint"])  # calentamiento
            api_ms = []
            for _ in range(repeticiones):
                t = time.perf_counter(); r = cliente.get(caso["endpoint"]); api_ms.append((time.perf_counter() - t) * 1000)
                assert r.status_code == 200, r.text
            resultados.append({"caso": caso["nombre"], "endpoint": caso["endpoint"], "fase": fase,
                               "sql_ms": round(statistics.median(sql_ms), 2),
                               "api_ms": round(statistics.median(api_ms), 2),
                               "api_p95_ms": round(sorted(api_ms)[int(len(api_ms) * 0.95) - 1], 2),
                               "explain": plan})
    with open(RES / f"explain_{fase}.txt", "w", encoding="utf-8") as f:
        for r in resultados:
            f.write(f"===== {r['caso']}  ({fase.upper()} de índices)\n-- Endpoint: GET {r['endpoint']}\n")
            f.write(r["explain"] + "\n\n")
    return resultados


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--poblar", type=int, metavar="N")
    ap.add_argument("--medir", action="store_true")
    ap.add_argument("--limpiar", action="store_true")
    a = ap.parse_args()
    if a.poblar:
        poblar(a.poblar)
    if a.limpiar:
        limpiar()
    if not a.medir:
        if not (a.poblar or a.limpiar):
            ap.print_help()
        return

    with engine.connect() as c:
        n = c.execute(text("SELECT COUNT(*) FROM pedidos")).scalar_one()
    print(f"Pedidos en la tabla: {n}")
    cliente = TestClient(app)

    print("\n[1/3] Midiendo SIN índices de optimización...")
    quitar_indices()
    antes = medir("antes", cliente)
    print("[2/3] Creando índices (sql/indices.sql):")
    crear_indices()
    print("[3/3] Midiendo CON índices...")
    despues = medir("despues", cliente)

    linea = "=" * 104
    print("\n" + linea)
    print(f"  COMPARATIVA DE RENDIMIENTO  ({n} pedidos; mediana de 30 ejecuciones)")
    print(linea)
    print(f"  {'Consulta':<36}{'SQL antes':>11}{'SQL desp.':>11}{'API antes':>11}{'API desp.':>11}{'Mejora API':>12}")
    md = ["# Comparativa de rendimiento antes/después de índices", "",
          f"Pedidos en la tabla: **{n}** · Mediana de 30 ejecuciones · Latencia en milisegundos", "",
          "| Consulta | Endpoint | SQL antes (ms) | SQL después (ms) | API antes (ms) | API después (ms) | Mejora API |",
          "|---|---|---:|---:|---:|---:|---:|"]
    for x, y in zip(antes, despues):
        mejora = (1 - y["api_ms"] / x["api_ms"]) * 100
        print(f"  {x['caso']:<36}{x['sql_ms']:>11.2f}{y['sql_ms']:>11.2f}{x['api_ms']:>11.2f}{y['api_ms']:>11.2f}{mejora:>11.1f}%")
        md.append(f"| {x['caso']} | `GET {x['endpoint']}` | {x['sql_ms']:.2f} | {y['sql_ms']:.2f} | "
                  f"{x['api_ms']:.2f} | {y['api_ms']:.2f} | {mejora:.1f} % |")
    print(linea)
    print("  Planes completos: perf/resultados/explain_antes.txt y explain_despues.txt")
    (RES / "comparativa.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (RES / "resultados.json").write_text(json.dumps(
        [{k: v for k, v in r.items() if k != "explain"} for r in antes + despues], indent=2, ensure_ascii=False),
        encoding="utf-8")


if __name__ == "__main__":
    main()
