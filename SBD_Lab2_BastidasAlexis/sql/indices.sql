-- =====================================================================
-- Índices de optimización (ejecutar DESPUÉS de medir el rendimiento "antes")
-- =====================================================================
USE sbd_lab2;

-- Filtro principal de GET /pedidos?estado=...  (ordena por fecha DESC)
CREATE INDEX idx_pedidos_estado_fecha ON pedidos (estado, fecha);

-- Filtro por rango de fechas de GET /reportes/ventas-por-pais
CREATE INDEX idx_pedidos_fecha ON pedidos (fecha);

-- Para volver al estado "sin índices":
-- DROP INDEX idx_pedidos_estado_fecha ON pedidos;
-- DROP INDEX idx_pedidos_fecha ON pedidos;
