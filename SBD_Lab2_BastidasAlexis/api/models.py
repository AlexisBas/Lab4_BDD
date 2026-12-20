"""Modelos ORM (SQLAlchemy) mapeados a las tablas creadas por sql/schema.sql."""
from datetime import date
from decimal import Decimal

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class Pais(Base):
    __tablename__ = "paises"
    pais_id: Mapped[int] = mapped_column(primary_key=True)
    codigo_iso: Mapped[str] = mapped_column(String(2), unique=True)
    nombre: Mapped[str]
    region: Mapped[str]
    capital: Mapped[str | None]
    poblacion: Mapped[int]


class Categoria(Base):
    __tablename__ = "categorias"
    categoria_id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str]


class Producto(Base):
    __tablename__ = "productos"
    producto_id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str]
    nombre: Mapped[str]
    categoria_id: Mapped[int] = mapped_column(ForeignKey("categorias.categoria_id"))
    precio: Mapped[Decimal]
    stock: Mapped[int]


class Cliente(Base):
    __tablename__ = "clientes"
    cliente_id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str]
    email: Mapped[str] = mapped_column(unique=True)
    pais_id: Mapped[int] = mapped_column(ForeignKey("paises.pais_id"))
    fecha_registro: Mapped[date]
    pais: Mapped[Pais] = relationship(lazy="joined")


class Pedido(Base):
    __tablename__ = "pedidos"
    pedido_id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(unique=True)
    cliente_id: Mapped[int] = mapped_column(ForeignKey("clientes.cliente_id"))
    fecha: Mapped[date]
    estado: Mapped[str]
    total: Mapped[Decimal]
    cliente: Mapped[Cliente] = relationship(lazy="joined")
    detalles: Mapped[list["DetallePedido"]] = relationship(
        back_populates="pedido", cascade="all, delete-orphan", passive_deletes=True)


class DetallePedido(Base):
    __tablename__ = "detalle_pedido"
    detalle_id: Mapped[int] = mapped_column(primary_key=True)
    pedido_id: Mapped[int] = mapped_column(ForeignKey("pedidos.pedido_id", ondelete="CASCADE"))
    producto_id: Mapped[int] = mapped_column(ForeignKey("productos.producto_id"))
    cantidad: Mapped[int]
    precio_unitario: Mapped[Decimal]
    pedido: Mapped[Pedido] = relationship(back_populates="detalles")
    producto: Mapped[Producto] = relationship(lazy="joined")
