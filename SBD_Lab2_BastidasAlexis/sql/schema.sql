-- =====================================================================
-- SBD - Laboratorio 2 (Práctica 4): Integración de Fuentes de Datos y APIs
-- Script DDL del esquema relacional destino  -  MySQL 8.0.16+
-- Dominio: Ventas internacionales
-- =====================================================================

CREATE DATABASE IF NOT EXISTS sbd_lab2
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE sbd_lab2;

-- Se eliminan en orden inverso a las dependencias (FK)
DROP TABLE IF EXISTS detalle_pedido;
DROP TABLE IF EXISTS pedidos;
DROP TABLE IF EXISTS clientes;
DROP TABLE IF EXISTS productos;
DROP TABLE IF EXISTS categorias;
DROP TABLE IF EXISTS paises;

-- ---------------------------------------------------------------------
-- 1. paises  (origen: API externa del Banco Mundial)
-- ---------------------------------------------------------------------
CREATE TABLE paises (
    pais_id     INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    codigo_iso  CHAR(2)       NOT NULL,
    nombre      VARCHAR(100)  NOT NULL,
    region      VARCHAR(50)   NOT NULL,
    capital     VARCHAR(100)  NULL,
    poblacion   BIGINT        NOT NULL DEFAULT 0,
    CONSTRAINT pk_paises            PRIMARY KEY (pais_id),
    CONSTRAINT uq_paises_codigo     UNIQUE (codigo_iso),
    CONSTRAINT ck_paises_codigo     CHECK (codigo_iso REGEXP '^[A-Z]{2}$'),
    CONSTRAINT ck_paises_poblacion  CHECK (poblacion >= 0)
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- 2. categorias  (origen: JSON productos.json)
-- ---------------------------------------------------------------------
CREATE TABLE categorias (
    categoria_id  INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    nombre        VARCHAR(60)   NOT NULL,
    CONSTRAINT pk_categorias         PRIMARY KEY (categoria_id),
    CONSTRAINT uq_categorias_nombre  UNIQUE (nombre),
    CONSTRAINT ck_categorias_nombre  CHECK (CHAR_LENGTH(TRIM(nombre)) > 0)
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- 3. productos  (origen: JSON productos.json)
-- ---------------------------------------------------------------------
CREATE TABLE productos (
    producto_id   INT UNSIGNED   NOT NULL AUTO_INCREMENT,
    sku           VARCHAR(20)    NOT NULL,
    nombre        VARCHAR(120)   NOT NULL,
    categoria_id  INT UNSIGNED   NOT NULL,
    precio        DECIMAL(10,2)  NOT NULL,
    stock         INT            NOT NULL DEFAULT 0,
    CONSTRAINT pk_productos           PRIMARY KEY (producto_id),
    CONSTRAINT uq_productos_sku       UNIQUE (sku),
    CONSTRAINT fk_productos_categoria FOREIGN KEY (categoria_id)
        REFERENCES categorias (categoria_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT ck_productos_precio    CHECK (precio > 0),
    CONSTRAINT ck_productos_stock     CHECK (stock >= 0)
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- 4. clientes  (origen: CSV pedidos.csv)
-- ---------------------------------------------------------------------
CREATE TABLE clientes (
    cliente_id      INT UNSIGNED  NOT NULL AUTO_INCREMENT,
    nombre          VARCHAR(120)  NOT NULL,
    email           VARCHAR(150)  NOT NULL,
    pais_id         INT UNSIGNED  NOT NULL,
    fecha_registro  DATE          NOT NULL,
    CONSTRAINT pk_clientes        PRIMARY KEY (cliente_id),
    CONSTRAINT uq_clientes_email  UNIQUE (email),
    CONSTRAINT fk_clientes_pais   FOREIGN KEY (pais_id)
        REFERENCES paises (pais_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT ck_clientes_email  CHECK (email LIKE '%_@_%._%')
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- 5. pedidos  (origen: CSV pedidos.csv + API propia)
-- ---------------------------------------------------------------------
CREATE TABLE pedidos (
    pedido_id   INT UNSIGNED   NOT NULL AUTO_INCREMENT,
    codigo      VARCHAR(20)    NOT NULL,
    cliente_id  INT UNSIGNED   NOT NULL,
    fecha       DATE           NOT NULL,
    estado      VARCHAR(12)    NOT NULL DEFAULT 'pendiente',
    total       DECIMAL(12,2)  NOT NULL DEFAULT 0,
    CONSTRAINT pk_pedidos          PRIMARY KEY (pedido_id),
    CONSTRAINT uq_pedidos_codigo   UNIQUE (codigo),
    CONSTRAINT fk_pedidos_cliente  FOREIGN KEY (cliente_id)
        REFERENCES clientes (cliente_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT ck_pedidos_estado   CHECK (estado IN ('pendiente','enviado','entregado','cancelado')),
    CONSTRAINT ck_pedidos_total    CHECK (total >= 0)
) ENGINE = InnoDB;

-- ---------------------------------------------------------------------
-- 6. detalle_pedido  (origen: CSV pedidos.csv + API propia)
-- ---------------------------------------------------------------------
CREATE TABLE detalle_pedido (
    detalle_id       INT UNSIGNED   NOT NULL AUTO_INCREMENT,
    pedido_id        INT UNSIGNED   NOT NULL,
    producto_id      INT UNSIGNED   NOT NULL,
    cantidad         INT            NOT NULL,
    precio_unitario  DECIMAL(10,2)  NOT NULL,
    CONSTRAINT pk_detalle                PRIMARY KEY (detalle_id),
    CONSTRAINT uq_detalle_pedido_prod    UNIQUE (pedido_id, producto_id),
    CONSTRAINT fk_detalle_pedido         FOREIGN KEY (pedido_id)
        REFERENCES pedidos (pedido_id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_detalle_producto       FOREIGN KEY (producto_id)
        REFERENCES productos (producto_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT ck_detalle_cantidad       CHECK (cantidad > 0),
    CONSTRAINT ck_detalle_precio         CHECK (precio_unitario > 0)
) ENGINE = InnoDB;

-- NOTA: InnoDB crea automáticamente un índice para cada columna FK
-- (cliente_id, pais_id, categoria_id, pedido_id, producto_id).
-- Los índices de OPTIMIZACIÓN sobre columnas de filtrado (estado, fecha)
-- NO se crean aquí: están en sql/indices.sql para poder medir el
-- rendimiento ANTES y DESPUÉS de crearlos.
