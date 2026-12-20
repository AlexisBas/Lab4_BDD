"""
API RESTful - SBD Laboratorio 2 (Práctica 4)
Ejecutar desde la raíz del proyecto:   uvicorn api.main:app --reload
Documentación Swagger:                 http://127.0.0.1:8000/docs

Seguridad: todas las consultas usan el ORM / SQLAlchemy Core con parámetros enlazados
(prepared statements). Nunca se concatena texto del usuario dentro de una sentencia SQL.
"""
from datetime import date
from decimal import Decimal
from math import ceil
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import distinct, func, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.orm import Session, selectinload

from .database import get_db
from .models import Cliente, DetallePedido, Pais, Pedido, Producto
from .schemas import (ClienteIn, ClienteOut, Error, Estado, PaginaPedidos, PedidoIn, PedidoOut,
                      PedidoPatch, PedidoResumen, ReporteVentas, VentaPais)

app = FastAPI(
    title="API Ventas Internacionales - SBD Lab 2",
    version="1.0.0",
    description="Acceso a los datos integrados por el ETL (CSV + JSON + API del Banco Mundial) en MySQL.",
)

ERR = {400: {"model": Error, "description": "Datos de entrada inválidos"},
       404: {"model": Error, "description": "Recurso no encontrado"},
       409: {"model": Error, "description": "Conflicto de integridad (FK, UNIQUE, CHECK o regla de negocio)"}}


# =========================================================== manejo de errores
@app.exception_handler(RequestValidationError)
async def error_validacion(_: Request, exc: RequestValidationError):
    """FastAPI responde 422 por defecto; aquí se devuelve 400 Bad Request."""
    errores = [{"campo": ".".join(str(x) for x in e["loc"]), "mensaje": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=400, content=jsonable_encoder(
        {"detail": "Datos de entrada inválidos", "errores": errores}))


MENSAJES_MYSQL = {
    1062: "Registro duplicado: viola una restricción UNIQUE",
    1451: "No se puede eliminar: otros registros dependen de este (FK)",
    1452: "Integridad referencial: la clave foránea no existe (FK)",
    3819: "El dato viola una restricción CHECK",
}


@app.exception_handler(IntegrityError)
@app.exception_handler(DBAPIError)
async def error_bd(_: Request, exc: DBAPIError):
    if isinstance(exc, OperationalError) and getattr(exc.orig, "args", [None])[0] in (2003, 2006, 2013):
        return JSONResponse(status_code=503, content={"detail": "Base de datos no disponible"})
    codigo = getattr(exc.orig, "args", [None])[0]
    if codigo in MENSAJES_MYSQL:
        return JSONResponse(status_code=409, content={"detail": MENSAJES_MYSQL[codigo],
                                                      "mysql_error": codigo})
    return JSONResponse(status_code=500, content={"detail": "Error interno de base de datos"})


def no_encontrado(recurso, ident):
    return HTTPException(status_code=404, detail=f"{recurso} {ident} no existe")


def conflicto(msg):
    return HTTPException(status_code=409, detail=msg)


def a_salida(p: Pedido) -> PedidoOut:
    return PedidoOut(
        pedido_id=p.pedido_id, codigo=p.codigo, fecha=p.fecha, estado=p.estado, total=p.total,
        cliente={"cliente_id": p.cliente.cliente_id, "nombre": p.cliente.nombre,
                 "email": p.cliente.email, "pais": p.cliente.pais.codigo_iso},
        items=[{"producto_id": d.producto_id, "sku": d.producto.sku, "producto": d.producto.nombre,
                "cantidad": d.cantidad, "precio_unitario": d.precio_unitario,
                "subtotal": d.precio_unitario * d.cantidad} for d in p.detalles])


def cargar_pedido(db: Session, pedido_id: int) -> Pedido | None:
    q = select(Pedido).options(selectinload(Pedido.detalles)).where(Pedido.pedido_id == pedido_id)
    return db.execute(q).unique().scalar_one_or_none()


def devolver_stock(db: Session, pedido: Pedido):
    for d in pedido.detalles:
        db.execute(update(Producto).where(Producto.producto_id == d.producto_id)
                   .values(stock=Producto.stock + d.cantidad))


@app.get("/", include_in_schema=False)
def inicio():
    return {"mensaje": "API SBD Lab 2 activa", "documentacion": "/docs"}


# ============================================== 1. GET paginado y filtrado
@app.get("/pedidos", response_model=PaginaPedidos, tags=["Pedidos"], responses={400: ERR[400]},
         summary="Lista pedidos con paginación y filtros")
def listar_pedidos(
    page: int = Query(1, ge=1, description="Número de página"),
    size: int = Query(20, ge=1, le=100, description="Registros por página (máx. 100)"),
    estado: Estado | None = Query(None),
    pais: str | None = Query(None, pattern=r"^[A-Za-z]{2}$", description="Código ISO del país, ej. EC"),
    cliente_id: int | None = Query(None, ge=1),
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    db: Session = Depends(get_db),
):
    if fecha_desde and fecha_hasta and fecha_desde > fecha_hasta:
        raise HTTPException(400, "fecha_desde no puede ser mayor que fecha_hasta")
    filtros = []
    if estado:
        filtros.append(Pedido.estado == estado)
    if pais:
        filtros.append(Pais.codigo_iso == pais.upper())
    if cliente_id:
        filtros.append(Pedido.cliente_id == cliente_id)
    if fecha_desde:
        filtros.append(Pedido.fecha >= fecha_desde)
    if fecha_hasta:
        filtros.append(Pedido.fecha <= fecha_hasta)

    # Conteo total: solo se hace JOIN con clientes/paises si se filtra por país
    conteo = select(func.count(Pedido.pedido_id))
    if pais:
        conteo = (conteo.join(Cliente, Cliente.cliente_id == Pedido.cliente_id)
                  .join(Pais, Pais.pais_id == Cliente.pais_id))
    total = db.execute(conteo.where(*filtros)).scalar_one()

    q = (select(Pedido.pedido_id, Pedido.codigo, Pedido.fecha, Pedido.estado, Pedido.total,
                Cliente.cliente_id, Cliente.nombre.label("cliente"), Pais.codigo_iso.label("pais"))
         .join(Cliente, Cliente.cliente_id == Pedido.cliente_id)
         .join(Pais, Pais.pais_id == Cliente.pais_id)
         .where(*filtros)
         .order_by(Pedido.fecha.desc(), Pedido.pedido_id.desc())
         .limit(size).offset((page - 1) * size))
    filas = [PedidoResumen(**r._mapping) for r in db.execute(q)]
    return PaginaPedidos(page=page, size=size, total=total, pages=ceil(total / size), items=filas)


# ============================================== 2. GET por identificador
@app.get("/pedidos/{pedido_id}", response_model=PedidoOut, tags=["Pedidos"],
         responses={404: ERR[404]}, summary="Obtiene un pedido con su detalle")
def obtener_pedido(pedido_id: int, db: Session = Depends(get_db)):
    p = cargar_pedido(db, pedido_id)
    if not p:
        raise no_encontrado("El pedido", pedido_id)
    return a_salida(p)


# ============================================== 3. GET reporte analítico (JOIN + agregaciones)
@app.get("/reportes/ventas-por-pais", response_model=ReporteVentas, tags=["Reportes"],
         responses={400: ERR[400]}, summary="Ventas, pedidos, clientes y ticket promedio por país")
def ventas_por_pais(fecha_desde: date | None = None, fecha_hasta: date | None = None,
                    incluir_cancelados: bool = False, db: Session = Depends(get_db)):
    if fecha_desde and fecha_hasta and fecha_desde > fecha_hasta:
        raise HTTPException(400, "fecha_desde no puede ser mayor que fecha_hasta")
    ventas = func.sum(DetallePedido.cantidad * DetallePedido.precio_unitario)
    filtros = []
    if fecha_desde:
        filtros.append(Pedido.fecha >= fecha_desde)
    if fecha_hasta:
        filtros.append(Pedido.fecha <= fecha_hasta)
    if not incluir_cancelados:
        filtros.append(Pedido.estado != "cancelado")
    q = (select(Pais.codigo_iso, Pais.nombre.label("pais"),
                func.count(distinct(Pedido.pedido_id)).label("pedidos"),
                func.count(distinct(Cliente.cliente_id)).label("clientes"),
                func.sum(DetallePedido.cantidad).label("unidades"),
                ventas.label("ventas"),
                func.round(ventas / func.count(distinct(Pedido.pedido_id)), 2).label("ticket_promedio"))
         .select_from(Pedido)
         .join(Cliente, Cliente.cliente_id == Pedido.cliente_id)
         .join(Pais, Pais.pais_id == Cliente.pais_id)
         .join(DetallePedido, DetallePedido.pedido_id == Pedido.pedido_id)
         .where(*filtros)
         .group_by(Pais.pais_id, Pais.codigo_iso, Pais.nombre)
         .order_by(ventas.desc()))
    filas = [VentaPais(**r._mapping) for r in db.execute(q)]
    return ReporteVentas(fecha_desde=fecha_desde, fecha_hasta=fecha_hasta,
                         total_ventas=sum((f.ventas for f in filas), Decimal("0")), filas=filas)


# ============================================== 4. POST transaccional
@app.post("/pedidos", response_model=PedidoOut, status_code=201, tags=["Pedidos"],
          responses={400: ERR[400], 409: ERR[409]},
          summary="Crea un pedido con varios productos en UNA transacción")
def crear_pedido(body: PedidoIn, db: Session = Depends(get_db)):
    """BEGIN -> INSERT pedido -> por cada ítem: descuenta stock + INSERT detalle -> COMMIT.
    Si cualquier paso falla (cliente o producto inexistente, stock insuficiente) se hace
    ROLLBACK de todo: no queda el pedido ni se descuenta stock de los ítems anteriores."""
    ids = [i.producto_id for i in body.items]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "Hay productos repetidos en items; agrupe las cantidades")

    with db.begin():  # BEGIN ... COMMIT / ROLLBACK automático
        if db.get(Cliente, body.cliente_id) is None:
            raise conflicto(f"Integridad referencial: el cliente {body.cliente_id} no existe")
        pedido = Pedido(codigo="API-" + uuid4().hex[:10].upper(), cliente_id=body.cliente_id,
                        fecha=body.fecha or date.today(), estado="pendiente", total=Decimal("0"))
        db.add(pedido)
        db.flush()  # INSERT del pedido (obtiene pedido_id dentro de la transacción)

        total = Decimal("0")
        for item in body.items:
            precio = db.execute(select(Producto.precio).where(Producto.producto_id == item.producto_id)
                                .with_for_update()).scalar_one_or_none()
            if precio is None:
                raise conflicto(f"Integridad referencial: el producto {item.producto_id} no existe")
            try:  # el CHECK (stock >= 0) de MySQL impide vender más de lo disponible
                db.execute(update(Producto).where(Producto.producto_id == item.producto_id)
                           .values(stock=Producto.stock - item.cantidad))
            except DBAPIError as e:
                if getattr(e.orig, "args", [None])[0] == 3819:
                    raise conflicto(f"Stock insuficiente para el producto {item.producto_id}") from e
                raise
            db.add(DetallePedido(pedido_id=pedido.pedido_id, producto_id=item.producto_id,
                                 cantidad=item.cantidad, precio_unitario=precio))
            total += precio * item.cantidad
        pedido.total = total
        nuevo_id = pedido.pedido_id
    # aquí ya se hizo COMMIT
    return a_salida(cargar_pedido(db, nuevo_id))


# ============================================== 5. PATCH (actualización parcial)
@app.patch("/pedidos/{pedido_id}", response_model=PedidoOut, tags=["Pedidos"],
           responses={400: ERR[400], 404: ERR[404], 409: ERR[409]}, summary="Cambia el estado de un pedido")
def actualizar_estado(pedido_id: int, body: PedidoPatch, db: Session = Depends(get_db)):
    with db.begin():
        p = db.execute(select(Pedido).options(selectinload(Pedido.detalles))
                       .where(Pedido.pedido_id == pedido_id).with_for_update()).unique().scalar_one_or_none()
        if not p:
            raise no_encontrado("El pedido", pedido_id)
        if p.estado in ("entregado", "cancelado") and body.estado != p.estado:
            raise conflicto(f"Un pedido '{p.estado}' ya no puede cambiar de estado")
        if body.estado == "cancelado" and p.estado != "cancelado":
            devolver_stock(db, p)  # se devuelve el stock en la misma transacción
        p.estado = body.estado
    return a_salida(cargar_pedido(db, pedido_id))


# ============================================== 6. DELETE
@app.delete("/pedidos/{pedido_id}", status_code=204, tags=["Pedidos"],
            responses={404: ERR[404], 409: ERR[409]}, summary="Elimina un pedido pendiente o cancelado")
def eliminar_pedido(pedido_id: int, db: Session = Depends(get_db)):
    with db.begin():
        p = cargar_pedido(db, pedido_id)
        if not p:
            raise no_encontrado("El pedido", pedido_id)
        if p.estado not in ("pendiente", "cancelado"):
            raise conflicto(f"Solo se eliminan pedidos pendientes o cancelados (estado actual: '{p.estado}')")
        if p.estado == "pendiente":
            devolver_stock(db, p)
        db.delete(p)  # detalle_pedido se borra por ON DELETE CASCADE
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ============================================== extra: POST clientes (demuestra UNIQUE -> 409)
@app.post("/clientes", response_model=ClienteOut, status_code=201, tags=["Clientes"],
          responses={400: ERR[400], 409: ERR[409]}, summary="Registra un cliente (email único)")
def crear_cliente(body: ClienteIn, db: Session = Depends(get_db)):
    with db.begin():
        pais = db.execute(select(Pais).where(Pais.codigo_iso == body.pais_codigo.upper())).scalar_one_or_none()
        if not pais:
            raise conflicto(f"Integridad referencial: el país '{body.pais_codigo.upper()}' no existe")
        c = Cliente(nombre=body.nombre.strip(), email=body.email.strip().lower(),
                    pais_id=pais.pais_id, fecha_registro=date.today())
        db.add(c)
        db.flush()  # si el email ya existe, MySQL lanza error 1062 -> 409
        out = ClienteOut(cliente_id=c.cliente_id, nombre=c.nombre, email=c.email,
                         pais_codigo=pais.codigo_iso, fecha_registro=c.fecha_registro)
    return out


# ============================================== extra: GET productos (ver IDs y stock)
@app.get("/productos", tags=["Productos"], summary="Lista productos con su stock")
def listar_productos(db: Session = Depends(get_db)):
    q = select(Producto.producto_id, Producto.sku, Producto.nombre, Producto.precio,
               Producto.stock).order_by(Producto.producto_id)
    return [dict(r._mapping) for r in db.execute(q)]
