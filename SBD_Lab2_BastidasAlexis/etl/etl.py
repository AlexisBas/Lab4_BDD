"""
Pipeline ETL - SBD Laboratorio 2 (Práctica 4)
Integra 3 fuentes heterogéneas en MySQL:
  1) API externa del Banco Mundial (World Bank API v2) -> paises
  2) data/productos.json         -> categorias, productos
  3) data/pedidos.csv            -> clientes, pedidos, detalle_pedido

Uso:
  python etl/etl.py                    # ejecución normal
  python etl/etl.py --usar-respaldo    # sin internet: usa data/paises_respaldo.json
  python etl/etl.py --simular-fallo    # provoca un error a mitad de la carga -> ROLLBACK
"""
import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

RAIZ = Path(__file__).resolve().parent.parent
DATA = RAIZ / "data"
LOGS = RAIZ / "etl" / "logs"
LOGS.mkdir(parents=True, exist_ok=True)

# API pública del Banco Mundial (gratuita, sin API key)
API_PAISES = "https://api.worldbank.org/v2/country?format=json&per_page=400"
API_POBLACION = "https://api.worldbank.org/v2/country/all/indicator/SP.POP.TOTL?format=json&mrnev=1&per_page=400"
ESTADOS_VALIDOS = {"pendiente", "enviado", "entregado", "cancelado"}
FORMATOS_FECHA = ["%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y"]
RE_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# ------------------------------------------------------------------ logging
marca = datetime.now().strftime("%Y%m%d_%H%M%S")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout),
              logging.FileHandler(LOGS / f"etl_{marca}.log", encoding="utf-8")],
)
log = logging.getLogger("etl")


# ------------------------------------------------------------------ métricas
class Metricas:
    """Registro de calidad de datos por fuente."""

    def __init__(self):
        self.fuentes = {}
        self.insertados = {}
        self.rechazos = []  # (fuente, id, motivo, registro)

    def fuente(self, nombre):
        return self.fuentes.setdefault(nombre, {"leidos": 0, "depurados": 0, "duplicados": 0,
                                                "rechazados": 0, "validos": 0})

    def rechazar(self, fuente, ident, motivo, registro):
        self.fuente(fuente)["rechazados"] += 1
        self.rechazos.append({"fuente": fuente, "identificador": ident, "motivo": motivo,
                              "registro": json.dumps(registro, ensure_ascii=False, default=str)})


M = Metricas()


def conectar():
    load_dotenv(RAIZ / ".env")
    url = URL.create(
        "mysql+pymysql",
        username=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "3306")),
        database=os.getenv("DB_NAME", "sbd_lab2"),
        query={"charset": "utf8mb4"},
    )
    return create_engine(url, pool_pre_ping=True)


def vacio(v):
    return v is None or (isinstance(v, float) and pd.isna(v)) or (isinstance(v, str) and v.strip() == "")


# ==================================================================== EXTRACT
def _get_worldbank(url):
    """La API del Banco Mundial responde [metadatos, [registros...]]."""
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    cuerpo = r.json()
    if not (isinstance(cuerpo, list) and len(cuerpo) == 2 and isinstance(cuerpo[1], list)):
        raise ValueError(f"formato de respuesta inesperado: {str(cuerpo)[:200]}")
    return r.status_code, cuerpo[0], cuerpo[1]


def extraer_paises(usar_respaldo=False):
    """Devuelve (lista de países, {iso2: población}, origen)."""
    if not usar_respaldo:
        try:
            log.info("EXTRACT  | API Banco Mundial: GET %s", API_PAISES)
            st, meta, paises = _get_worldbank(API_PAISES)
            log.info("EXTRACT  | API respondió HTTP %s con %d registros (total según API: %s)",
                     st, len(paises), meta.get("total"))
            poblacion = {}
            try:
                log.info("EXTRACT  | API Banco Mundial: GET %s", API_POBLACION)
                st, _, filas = _get_worldbank(API_POBLACION)
                poblacion = {(f.get("country") or {}).get("id"): f.get("value") for f in filas}
                log.info("EXTRACT  | API respondió HTTP %s con %d valores de población", st, len(filas))
            except (requests.RequestException, ValueError) as e:
                log.warning("EXTRACT  | No se obtuvo la población (%s): se imputará 0", e)
            return paises, poblacion, "API Banco Mundial"
        except (requests.RequestException, ValueError) as e:
            log.warning("EXTRACT  | No se pudo consumir la API (%s). Se usa el respaldo local.", e)
    datos = json.loads((DATA / "paises_respaldo.json").read_text(encoding="utf-8"))
    log.info("EXTRACT  | Respaldo local paises_respaldo.json: %d registros", len(datos["paises"]))
    return datos["paises"], datos["poblacion"], "Respaldo local (API no disponible)"


def extraer_productos():
    contenido = json.loads((DATA / "productos.json").read_text(encoding="utf-8"))
    df = pd.json_normalize(contenido["categorias"], record_path="productos", meta=["categoria"])
    log.info("EXTRACT  | productos.json: %d productos en %d categorías",
             len(df), len(contenido["categorias"]))
    return df


def extraer_pedidos():
    # dtype=str: se lee todo como texto para validar y convertir tipos de forma controlada
    df = pd.read_csv(DATA / "pedidos.csv", dtype=str, keep_default_na=False, encoding="utf-8")
    log.info("EXTRACT  | pedidos.csv: %d filas, columnas %s", len(df), list(df.columns))
    return df


# ================================================================== TRANSFORM
def transformar_paises(datos, poblacion, origen):
    f = "API paises"
    met = M.fuente(f)
    met["leidos"] = len(datos)
    met["origen"] = origen
    salida, vistos = [], set()
    for p in datos:
        codigo = str(p.get("iso2Code") or "").strip().upper()
        nombre = " ".join(str(p.get("name") or "").split())
        region = " ".join(str((p.get("region") or {}).get("value") or "").split())  # quita espacios sobrantes
        if region == "Aggregates":
            M.rechazar(f, codigo or "?", "Agregado regional del Banco Mundial (no es un país)", p)
            continue
        if not re.fullmatch(r"[A-Z]{2}", codigo) or not nombre:
            M.rechazar(f, codigo or "?", "Código ISO o nombre no válido", p)
            continue
        if codigo in vistos:
            met["duplicados"] += 1
            continue
        vistos.add(codigo)
        capital = " ".join(str(p.get("capitalCity") or "").split()) or None
        pob = poblacion.get(codigo)
        corregido = region != (p.get("region") or {}).get("value")
        if not region:
            region, corregido = "Desconocida", True
        if capital is None:
            corregido = True                      # sin capital -> NULL
        try:
            pob = int(float(pob))
            if pob < 0:
                raise ValueError
        except (TypeError, ValueError):
            pob, corregido = 0, True              # población nula -> 0
        met["depurados"] += corregido
        salida.append({"codigo_iso": codigo, "nombre": nombre, "region": region,
                       "capital": capital, "poblacion": pob})
    met["validos"] = len(salida)
    log.info("TRANSFORM| paises: %d válidos, %d rechazados", len(salida), met["rechazados"])
    return pd.DataFrame(salida)


def a_precio(v):
    """Convierte 79.5, '$79.50' o '1,289.00' a float. Devuelve None si no es posible."""
    if vacio(v):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace("$", "").replace(",", "").strip())
    except ValueError:
        return None


def capitalizar(s):
    s = " ".join(str(s).split())
    return s[:1].upper() + s[1:]


def transformar_productos(df):
    f = "JSON productos"
    met = M.fuente(f)
    met["leidos"] = len(df)
    salida, vistos = [], set()
    for _, r in df.iterrows():
        cruda = r.to_dict()
        if vacio(r["sku"]):
            M.rechazar(f, "?", "SKU nulo", cruda)
            continue
        sku = str(r["sku"]).strip().upper()
        if vacio(r["nombre"]):
            M.rechazar(f, sku, "Nombre de producto nulo", cruda)
            continue
        precio = a_precio(r["precio"])
        if precio is None:
            M.rechazar(f, sku, "Precio nulo o no numérico", cruda)
            continue
        if precio <= 0:
            M.rechazar(f, sku, "Precio <= 0 (viola CHECK precio > 0)", cruda)
            continue
        stock = r["stock"]
        if vacio(stock):
            stock_ok, stock_imp = 0, True
        else:
            try:
                stock_ok, stock_imp = int(stock), False
            except (TypeError, ValueError):
                M.rechazar(f, sku, "Stock no numérico", cruda)
                continue
            if stock_ok < 0:
                M.rechazar(f, sku, "Stock negativo (viola CHECK stock >= 0)", cruda)
                continue
        if sku in vistos:
            met["duplicados"] += 1
            continue
        vistos.add(sku)
        nombre, categoria = capitalizar(r["nombre"]), capitalizar(r["categoria"])
        corregido = (stock_imp or sku != r["sku"] or nombre != r["nombre"] or categoria != r["categoria"]
                     or not isinstance(r["precio"], (int, float)))
        met["depurados"] += bool(corregido)
        salida.append({"sku": sku, "nombre": nombre, "categoria": categoria,
                       "precio": round(precio, 2), "stock": stock_ok})
    met["validos"] = len(salida)
    log.info("TRANSFORM| productos: %d válidos, %d duplicados, %d rechazados",
             len(salida), met["duplicados"], met["rechazados"])
    return pd.DataFrame(salida)


def a_fecha(v):
    v = str(v).strip()
    for fmt in FORMATOS_FECHA:
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            pass
    return None


def transformar_pedidos(df, paises_validos, productos_validos):
    f = "CSV pedidos"
    met = M.fuente(f)
    met["leidos"] = len(df)

    # 1) Duplicados exactos
    antes = len(df)
    df = df.drop_duplicates()
    met["duplicados"] += antes - len(df)

    filas = []
    for _, r in df.iterrows():
        cruda = r.to_dict()
        ident = f"{r['codigo_pedido']}/{r['sku']}"
        codigo = r["codigo_pedido"].strip().upper()
        email = r["cliente_email"].strip().lower()
        pais = r["pais_codigo"].strip().upper()
        sku = r["sku"].strip().upper()
        estado = r["estado"].strip().lower().strip(".")
        nombre = " ".join(r["cliente_nombre"].split())
        nombre_imputado = False

        # 2) Nulos obligatorios
        if not codigo:
            M.rechazar(f, ident, "Código de pedido nulo", cruda); continue
        if not email:
            M.rechazar(f, ident, "Email del cliente nulo", cruda); continue
        if not RE_EMAIL.match(email):
            M.rechazar(f, ident, "Email con formato inválido", cruda); continue
        if not nombre:
            nombre, nombre_imputado = "Cliente sin nombre", True   # imputación
        # 3) Normalización de tipos y fechas
        if not r["fecha"].strip():
            M.rechazar(f, ident, "Fecha nula", cruda); continue
        fecha = a_fecha(r["fecha"])
        if fecha is None:
            M.rechazar(f, ident, "Fecha inválida o en formato desconocido", cruda); continue
        try:
            cantidad = int(r["cantidad"].strip())
        except ValueError:
            M.rechazar(f, ident, "Cantidad no numérica", cruda); continue
        if cantidad <= 0:
            M.rechazar(f, ident, "Cantidad <= 0 (viola CHECK cantidad > 0)", cruda); continue
        if estado not in ESTADOS_VALIDOS:
            M.rechazar(f, ident, f"Estado no permitido: '{r['estado']}'", cruda); continue
        # 4) Integridad referencial contra las otras fuentes
        if pais not in paises_validos:
            M.rechazar(f, ident, f"Integridad referencial: país '{pais}' no existe", cruda); continue
        if sku not in productos_validos:
            M.rechazar(f, ident, f"Integridad referencial: SKU '{sku}' no existe o fue rechazado", cruda)
            continue

        corregido = (nombre_imputado or email != r["cliente_email"] or pais != r["pais_codigo"]
                     or estado != r["estado"] or fecha.isoformat() != r["fecha"])
        met["depurados"] += bool(corregido)
        filas.append({"codigo": codigo, "fecha": fecha, "nombre": nombre, "nombre_imputado": nombre_imputado,
                      "email": email, "pais": pais, "sku": sku, "cantidad": cantidad, "estado": estado})

    limpio = pd.DataFrame(filas)
    # 5) Duplicados tras normalizar (mismo pedido + mismo producto)
    antes = len(limpio)
    limpio = limpio.drop_duplicates(subset=["codigo", "sku"], keep="first")
    met["duplicados"] += antes - len(limpio)
    met["validos"] = len(limpio)

    # 6) Derivar las 3 tablas destino
    limpio = limpio.sort_values(["nombre_imputado", "fecha"])  # prioriza nombres reales
    clientes = (limpio.groupby("email", as_index=False)
                .agg(nombre=("nombre", "first"), pais=("pais", "first"), fecha_registro=("fecha", "min")))
    pedidos = (limpio.groupby("codigo", as_index=False)
               .agg(email=("email", "first"), fecha=("fecha", "first"), estado=("estado", "first")))
    detalle = limpio[["codigo", "sku", "cantidad"]].copy()
    log.info("TRANSFORM| pedidos.csv: %d filas válidas -> %d clientes, %d pedidos, %d detalles",
             len(limpio), len(clientes), len(pedidos), len(detalle))
    return clientes, pedidos, detalle


# ======================================================================= LOAD
def cargar(engine, paises, productos, clientes, pedidos, detalle, simular_fallo=False):
    """Carga masiva en UNA sola transacción: o entra todo, o no entra nada."""
    log.info("LOAD     | BEGIN (transacción única)")
    with engine.begin() as conn:  # COMMIT automático al salir / ROLLBACK si hay excepción
        # Recarga completa. Se usa DELETE (no TRUNCATE) porque TRUNCATE hace COMMIT implícito.
        for t in ["detalle_pedido", "pedidos", "clientes", "productos", "categorias", "paises"]:
            conn.execute(text(f"DELETE FROM {t}"))  # nombre de tabla fijo, no viene del usuario

        conn.execute(text("""INSERT INTO paises (codigo_iso, nombre, region, capital, poblacion)
                             VALUES (:codigo_iso, :nombre, :region, :capital, :poblacion)"""),
                     paises.astype(object).where(paises.notna(), None).to_dict("records"))  # NaN -> NULL
        id_pais = dict(conn.execute(text("SELECT codigo_iso, pais_id FROM paises")).all())

        cats = [{"nombre": c} for c in sorted(productos["categoria"].unique())]
        conn.execute(text("INSERT INTO categorias (nombre) VALUES (:nombre)"), cats)
        id_cat = dict(conn.execute(text("SELECT nombre, categoria_id FROM categorias")).all())

        prods = [{**p, "categoria_id": id_cat[p["categoria"]]} for p in productos.to_dict("records")]
        conn.execute(text("""INSERT INTO productos (sku, nombre, categoria_id, precio, stock)
                             VALUES (:sku, :nombre, :categoria_id, :precio, :stock)"""), prods)
        prod_db = {s: (i, float(p)) for s, i, p in
                   conn.execute(text("SELECT sku, producto_id, precio FROM productos")).all()}

        clis = [{"nombre": c["nombre"], "email": c["email"], "pais_id": id_pais[c["pais"]],
                 "fecha_registro": c["fecha_registro"]} for c in clientes.to_dict("records")]
        conn.execute(text("""INSERT INTO clientes (nombre, email, pais_id, fecha_registro)
                             VALUES (:nombre, :email, :pais_id, :fecha_registro)"""), clis)
        id_cli = dict(conn.execute(text("SELECT email, cliente_id FROM clientes")).all())

        detalle = detalle.assign(precio=detalle["sku"].map(lambda s: prod_db[s][1]))
        totales = (detalle["cantidad"] * detalle["precio"]).groupby(detalle["codigo"]).sum().round(2)
        peds = [{"codigo": p["codigo"], "cliente_id": id_cli[p["email"]], "fecha": p["fecha"],
                 "estado": p["estado"], "total": float(totales[p["codigo"]])} for p in pedidos.to_dict("records")]
        conn.execute(text("""INSERT INTO pedidos (codigo, cliente_id, fecha, estado, total)
                             VALUES (:codigo, :cliente_id, :fecha, :estado, :total)"""), peds)
        id_ped = dict(conn.execute(text("SELECT codigo, pedido_id FROM pedidos")).all())

        if simular_fallo:
            log.warning("LOAD     | --simular-fallo: se lanza un error ANTES de insertar detalle_pedido")
            raise RuntimeError("Fallo simulado durante la carga de detalle_pedido")

        dets = [{"pedido_id": id_ped[d["codigo"]], "producto_id": prod_db[d["sku"]][0],
                 "cantidad": int(d["cantidad"]), "precio_unitario": d["precio"]}
                for d in detalle.to_dict("records")]
        conn.execute(text("""INSERT INTO detalle_pedido (pedido_id, producto_id, cantidad, precio_unitario)
                             VALUES (:pedido_id, :producto_id, :cantidad, :precio_unitario)"""), dets)

        M.insertados = {"paises": len(paises), "categorias": len(cats), "productos": len(prods),
                        "clientes": len(clis), "pedidos": len(peds), "detalle_pedido": len(dets)}
    log.info("LOAD     | COMMIT realizado")


def contar(engine):
    with engine.connect() as c:
        return {t: c.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
                for t in ["paises", "categorias", "productos", "clientes", "pedidos", "detalle_pedido"]}


# ==================================================================== REPORTE
def reporte(exito):
    linea = "=" * 78
    print("\n" + linea)
    print("  MÉTRICAS DE CALIDAD DE DATOS")
    print(linea)
    print(f"  {'Fuente':<16}{'Leídos':>8}{'Depurados':>11}{'Duplicados':>12}{'Rechazados':>12}{'Válidos':>9}")
    for nombre, m in M.fuentes.items():
        print(f"  {nombre:<16}{m['leidos']:>8}{m['depurados']:>11}{m['duplicados']:>12}"
              f"{m['rechazados']:>12}{m['validos']:>9}")
    print("  (Depurados = registros válidos que necesitaron corrección o imputación)")
    print(linea)
    print("  REGISTROS INSERTADOS EN MySQL" + ("" if exito else "  ->  0 (ROLLBACK)"))
    for t, n in (M.insertados if exito else {}).items():
        print(f"  {t:<20}{n:>8}")
    print(linea)
    if M.rechazos:
        print("  MOTIVOS DE RECHAZO")
        resumen = pd.DataFrame(M.rechazos).groupby(["fuente", "motivo"]).size()
        for (fuente, motivo), n in resumen.items():
            print(f"  [{fuente}] {motivo}: {n}")
        print(linea)

    pd.DataFrame(M.rechazos).to_csv(LOGS / "rechazados.csv", index=False, encoding="utf-8")
    (LOGS / "metricas_etl.json").write_text(json.dumps(
        {"fecha_ejecucion": datetime.now().isoformat(timespec="seconds"), "exito": exito,
         "fuentes": M.fuentes, "insertados": M.insertados if exito else {}},
        ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Archivos generados: etl/logs/metricas_etl.json, etl/logs/rechazados.csv, etl/logs/etl_%s.log", marca)


def main():
    ap = argparse.ArgumentParser(description="ETL de fuentes heterogéneas hacia MySQL")
    ap.add_argument("--usar-respaldo", action="store_true", help="no consumir la API, usar el respaldo local")
    ap.add_argument("--simular-fallo", action="store_true", help="forzar un error para demostrar ROLLBACK")
    args = ap.parse_args()

    log.info("===== INICIO DEL PIPELINE ETL =====")
    engine = conectar()

    datos_paises, poblacion, origen = extraer_paises(args.usar_respaldo)
    df_prod = extraer_productos()
    df_ped = extraer_pedidos()

    paises = transformar_paises(datos_paises, poblacion, origen)
    productos = transformar_productos(df_prod)
    clientes, pedidos, detalle = transformar_pedidos(df_ped, set(paises["codigo_iso"]), set(productos["sku"]))

    antes = contar(engine)
    try:
        cargar(engine, paises, productos, clientes, pedidos, detalle, args.simular_fallo)
        exito = True
    except Exception as e:
        log.error("LOAD     | ERROR: %s", e)
        log.error("LOAD     | ROLLBACK ejecutado: no se guardó ningún cambio")
        despues = contar(engine)
        log.info("LOAD     | Conteo antes  del intento: %s", antes)
        log.info("LOAD     | Conteo después del ROLLBACK: %s  (idéntico = BD intacta)", despues)
        exito = False

    reporte(exito)
    if exito:
        log.info("Conteo final en MySQL: %s", contar(engine))
    log.info("===== FIN DEL PIPELINE ETL (%s) =====", "OK" if exito else "CON ROLLBACK")
    sys.exit(0 if exito else 1)


if __name__ == "__main__":
    main()
