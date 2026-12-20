"""Esquemas Pydantic: validan la entrada ANTES de tocar la base y definen la salida JSON."""
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Estado = Literal["pendiente", "enviado", "entregado", "cancelado"]


class Error(BaseModel):
    detail: str


# ------------------------------------------------------------------ clientes
class ClienteIn(BaseModel):
    nombre: str = Field(min_length=2, max_length=120, examples=["María Torres"])
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=150,
                       examples=["maria.torres@correo.com"])
    pais_codigo: str = Field(pattern=r"^[A-Za-z]{2}$", examples=["EC"])


class ClienteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    cliente_id: int
    nombre: str
    email: str
    pais_codigo: str
    fecha_registro: date


# ------------------------------------------------------------------ pedidos
class ItemIn(BaseModel):
    producto_id: int = Field(gt=0, examples=[1])
    cantidad: int = Field(gt=0, le=1000, examples=[2])


class PedidoIn(BaseModel):
    cliente_id: int = Field(gt=0, examples=[1])
    fecha: date | None = Field(default=None, description="Si se omite, se usa la fecha de hoy")
    items: list[ItemIn] = Field(min_length=1, max_length=50)


class PedidoPatch(BaseModel):
    estado: Estado


class ItemOut(BaseModel):
    producto_id: int
    sku: str
    producto: str
    cantidad: int
    precio_unitario: Decimal
    subtotal: Decimal


class ClienteResumen(BaseModel):
    cliente_id: int
    nombre: str
    email: str
    pais: str


class PedidoOut(BaseModel):
    pedido_id: int
    codigo: str
    fecha: date
    estado: Estado
    total: Decimal
    cliente: ClienteResumen
    items: list[ItemOut]


class PedidoResumen(BaseModel):
    pedido_id: int
    codigo: str
    fecha: date
    estado: Estado
    total: Decimal
    cliente_id: int
    cliente: str
    pais: str


class PaginaPedidos(BaseModel):
    page: int
    size: int
    total: int
    pages: int
    items: list[PedidoResumen]


# ------------------------------------------------------------------ reporte
class VentaPais(BaseModel):
    codigo_iso: str
    pais: str
    pedidos: int
    clientes: int
    unidades: int
    ventas: Decimal
    ticket_promedio: Decimal


class ReporteVentas(BaseModel):
    fecha_desde: date | None
    fecha_hasta: date | None
    total_ventas: Decimal
    filas: list[VentaPais]
