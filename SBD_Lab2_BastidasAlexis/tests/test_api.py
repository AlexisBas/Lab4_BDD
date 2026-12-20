"""
Pruebas automatizadas de la API (pytest) contra la base MySQL real.
Requisitos: haber ejecutado sql/schema.sql y etl/etl.py.
Ejecutar desde la raíz:   pytest -v
Las pruebas crean sus propios datos (cliente y productos de prueba) y los borran al final.
"""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.database import engine
from api.main import app

client = TestClient(app)


def sql(query, **params):
    with engine.begin() as c:
        return c.execute(text(query), params)


def stock(pid):
    return sql("SELECT stock FROM productos WHERE producto_id = :p", p=pid).scalar_one()


def contar_pedidos():
    return sql("SELECT COUNT(*) FROM pedidos").scalar_one()


@pytest.fixture(scope="module")
def datos():
    """Crea 2 productos de prueba (stock 10 y 3) y un cliente; los elimina al terminar."""
    sufijo = uuid4().hex[:6].upper()
    cat = sql("SELECT categoria_id FROM categorias LIMIT 1").scalar_one()
    for sku, st in ((f"TEST-A{sufijo}", 10), (f"TEST-B{sufijo}", 3)):
        sql("INSERT INTO productos (sku, nombre, categoria_id, precio, stock) "
            "VALUES (:s, 'Producto de prueba', :c, 10.00, :st)", s=sku, c=cat, st=st)
    pa = sql("SELECT producto_id FROM productos WHERE sku = :s", s=f"TEST-A{sufijo}").scalar_one()
    pb = sql("SELECT producto_id FROM productos WHERE sku = :s", s=f"TEST-B{sufijo}").scalar_one()
    email = f"test.{sufijo.lower()}@pruebas.com"
    r = client.post("/clientes", json={"nombre": "Cliente Pytest", "email": email, "pais_codigo": "ec"})
    assert r.status_code == 201, r.text
    d = {"producto_a": pa, "producto_b": pb, "cliente_id": r.json()["cliente_id"], "email": email}
    yield d
    sql("DELETE FROM pedidos WHERE cliente_id = :c", c=d["cliente_id"])
    sql("DELETE FROM clientes WHERE cliente_id = :c", c=d["cliente_id"])
    sql("DELETE FROM productos WHERE producto_id IN (:a, :b)", a=pa, b=pb)


def crear_pedido(datos, items):
    return client.post("/pedidos", json={"cliente_id": datos["cliente_id"], "items": items})


# ------------------------------------------------------------ GET paginado
def test_listar_pedidos_paginado():
    r = client.get("/pedidos", params={"page": 1, "size": 5})
    assert r.status_code == 200
    body = r.json()
    assert body["page"] == 1 and body["size"] == 5
    assert len(body["items"]) <= 5
    assert body["pages"] == -(-body["total"] // 5)


def test_listar_pedidos_filtrado_por_estado_y_pais():
    r = client.get("/pedidos", params={"estado": "entregado", "pais": "ec", "size": 100})
    assert r.status_code == 200
    assert all(p["estado"] == "entregado" and p["pais"] == "EC" for p in r.json()["items"])


def test_listar_pedidos_parametros_invalidos_400():
    assert client.get("/pedidos", params={"size": 500}).status_code == 400
    assert client.get("/pedidos", params={"estado": "perdido"}).status_code == 400
    assert client.get("/pedidos", params={"fecha_desde": "2025-12-01",
                                          "fecha_hasta": "2025-01-01"}).status_code == 400


def test_intento_de_inyeccion_sql_no_afecta():
    """El parámetro se envía como dato, nunca como parte del SQL."""
    antes = contar_pedidos()
    r = client.get("/pedidos", params={"pais": "EC' OR '1'='1"})
    assert r.status_code == 400  # ni siquiera pasa la validación
    r = client.post("/clientes", json={"nombre": "x'); DROP TABLE pedidos; --",
                                       "email": f"inj{uuid4().hex[:6]}@x.com", "pais_codigo": "EC"})
    assert r.status_code == 201  # se guarda como texto literal
    sql("DELETE FROM clientes WHERE cliente_id = :c", c=r.json()["cliente_id"])
    assert contar_pedidos() == antes


# ------------------------------------------------------------ GET por id
def test_obtener_pedido_por_id():
    pid = sql("SELECT pedido_id FROM pedidos ORDER BY pedido_id LIMIT 1").scalar_one()
    r = client.get(f"/pedidos/{pid}")
    assert r.status_code == 200
    body = r.json()
    assert body["pedido_id"] == pid and len(body["items"]) >= 1
    assert abs(float(body["total"]) - sum(float(i["subtotal"]) for i in body["items"])) < 0.01


def test_obtener_pedido_inexistente_404():
    assert client.get("/pedidos/999999999").status_code == 404


# ------------------------------------------------------------ reporte
def test_reporte_ventas_por_pais():
    r = client.get("/reportes/ventas-por-pais")
    assert r.status_code == 200
    body = r.json()
    assert len(body["filas"]) > 0
    ventas = [float(f["ventas"]) for f in body["filas"]]
    assert ventas == sorted(ventas, reverse=True)
    assert abs(sum(ventas) - float(body["total_ventas"])) < 0.01
    esperado = sql("""SELECT SUM(d.cantidad * d.precio_unitario) FROM detalle_pedido d
                      JOIN pedidos p ON p.pedido_id = d.pedido_id
                      WHERE p.estado <> 'cancelado'""").scalar_one()
    assert abs(float(esperado) - float(body["total_ventas"])) < 0.01


def test_reporte_con_rango_de_fechas():
    r = client.get("/reportes/ventas-por-pais",
                   params={"fecha_desde": "2025-06-01", "fecha_hasta": "2025-06-30"})
    assert r.status_code == 200


# ------------------------------------------------------------ POST clientes (UNIQUE / FK)
def test_cliente_email_duplicado_409(datos):
    r = client.post("/clientes", json={"nombre": "Otro", "email": datos["email"], "pais_codigo": "EC"})
    assert r.status_code == 409
    assert "UNIQUE" in r.json()["detail"]


def test_cliente_pais_inexistente_409():
    r = client.post("/clientes", json={"nombre": "Otro", "email": "zz@zz.com", "pais_codigo": "XX"})
    assert r.status_code == 409


def test_cliente_datos_invalidos_400():
    r = client.post("/clientes", json={"nombre": "A", "email": "no-es-email", "pais_codigo": "ECU"})
    assert r.status_code == 400
    assert len(r.json()["errores"]) == 3


# ------------------------------------------------------------ POST pedidos (transacción)
def test_crear_pedido_exitoso_201(datos):
    a = datos["producto_a"]
    antes = stock(a)
    r = crear_pedido(datos, [{"producto_id": a, "cantidad": 2}])
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["estado"] == "pendiente" and float(body["total"]) == 20.0
    assert stock(a) == antes - 2  # COMMIT: el stock se descontó


def test_rollback_producto_inexistente_409(datos):
    a = datos["producto_a"]
    stock_antes, pedidos_antes = stock(a), contar_pedidos()
    r = crear_pedido(datos, [{"producto_id": a, "cantidad": 1}, {"producto_id": 999999999, "cantidad": 1}])
    assert r.status_code == 409
    assert stock(a) == stock_antes            # ROLLBACK: no se descontó el primer ítem
    assert contar_pedidos() == pedidos_antes  # ROLLBACK: no quedó el pedido


def test_rollback_stock_insuficiente_409(datos):
    a, b = datos["producto_a"], datos["producto_b"]
    sa, sb, pedidos_antes = stock(a), stock(b), contar_pedidos()
    r = crear_pedido(datos, [{"producto_id": a, "cantidad": 1}, {"producto_id": b, "cantidad": sb + 1}])
    assert r.status_code == 409
    assert "Stock insuficiente" in r.json()["detail"]
    assert (stock(a), stock(b), contar_pedidos()) == (sa, sb, pedidos_antes)


def test_pedido_cliente_inexistente_409(datos):
    r = client.post("/pedidos", json={"cliente_id": 999999999,
                                      "items": [{"producto_id": datos["producto_a"], "cantidad": 1}]})
    assert r.status_code == 409


def test_pedido_datos_invalidos_400(datos):
    assert crear_pedido(datos, []).status_code == 400
    assert crear_pedido(datos, [{"producto_id": datos["producto_a"], "cantidad": 0}]).status_code == 400
    assert crear_pedido(datos, [{"producto_id": datos["producto_a"], "cantidad": 1},
                                {"producto_id": datos["producto_a"], "cantidad": 2}]).status_code == 400


# ------------------------------------------------------------ PATCH
def test_patch_estado(datos):
    pid = crear_pedido(datos, [{"producto_id": datos["producto_a"], "cantidad": 1}]).json()["pedido_id"]
    r = client.patch(f"/pedidos/{pid}", json={"estado": "enviado"})
    assert r.status_code == 200 and r.json()["estado"] == "enviado"
    assert client.patch(f"/pedidos/{pid}", json={"estado": "perdido"}).status_code == 400
    assert client.patch(f"/pedidos/{pid}", json={"estado": "entregado"}).status_code == 200
    assert client.patch(f"/pedidos/{pid}", json={"estado": "pendiente"}).status_code == 409
    assert client.patch("/pedidos/999999999", json={"estado": "enviado"}).status_code == 404


def test_patch_cancelar_devuelve_stock(datos):
    a = datos["producto_a"]
    antes = stock(a)
    pid = crear_pedido(datos, [{"producto_id": a, "cantidad": 3}]).json()["pedido_id"]
    assert stock(a) == antes - 3
    assert client.patch(f"/pedidos/{pid}", json={"estado": "cancelado"}).status_code == 200
    assert stock(a) == antes


# ------------------------------------------------------------ DELETE
def test_delete_pedido_pendiente_204(datos):
    a = datos["producto_a"]
    antes = stock(a)
    pid = crear_pedido(datos, [{"producto_id": a, "cantidad": 1}]).json()["pedido_id"]
    assert client.delete(f"/pedidos/{pid}").status_code == 204
    assert client.get(f"/pedidos/{pid}").status_code == 404
    assert sql("SELECT COUNT(*) FROM detalle_pedido WHERE pedido_id = :p", p=pid).scalar_one() == 0
    assert stock(a) == antes


def test_delete_pedido_entregado_409():
    pid = sql("SELECT pedido_id FROM pedidos WHERE estado = 'entregado' LIMIT 1").scalar_one()
    assert client.delete(f"/pedidos/{pid}").status_code == 409


def test_delete_inexistente_404():
    assert client.delete("/pedidos/999999999").status_code == 404
