-- =====================================================================
-- Consultas de la API para analizar con EXPLAIN ANALYZE (MySQL 8.0.18+)
-- Ejecutar en MySQL Workbench ANTES y DESPUÉS de sql/indices.sql
-- =====================================================================
USE sbd_lab2;

-- Q1: GET /pedidos?estado=pendiente&page=1&size=20
EXPLAIN ANALYZE
SELECT p.pedido_id, p.codigo, p.fecha, p.estado, p.total
FROM pedidos p
WHERE p.estado = 'pendiente'
ORDER BY p.fecha DESC, p.pedido_id DESC
LIMIT 20 OFFSET 0;

-- Q2: GET /reportes/ventas-por-pais?fecha_desde=2025-06-01&fecha_hasta=2025-06-30
EXPLAIN ANALYZE
SELECT pa.codigo_iso, pa.nombre AS pais,
       COUNT(DISTINCT p.pedido_id)              AS pedidos,
       COUNT(DISTINCT c.cliente_id)             AS clientes,
       SUM(d.cantidad)                          AS unidades,
       SUM(d.cantidad * d.precio_unitario)      AS ventas
FROM pedidos p
JOIN clientes c        ON c.cliente_id = p.cliente_id
JOIN paises pa         ON pa.pais_id   = c.pais_id
JOIN detalle_pedido d  ON d.pedido_id  = p.pedido_id
WHERE p.fecha BETWEEN '2025-06-01' AND '2025-06-30'
  AND p.estado <> 'cancelado'
GROUP BY pa.pais_id, pa.codigo_iso, pa.nombre
ORDER BY ventas DESC;
