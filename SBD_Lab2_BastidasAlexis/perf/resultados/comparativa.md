# Comparativa de rendimiento antes/después de índices

Pedidos en la tabla: **100123** · Mediana de 30 ejecuciones · Latencia en milisegundos

| Consulta | Endpoint | SQL antes (ms) | SQL después (ms) | API antes (ms) | API después (ms) | Mejora API |
|---|---|---:|---:|---:|---:|---:|
| Q1 Listado filtrado por estado | `GET /pedidos?estado=pendiente&page=1&size=20` | 78.84 | 4.67 | 141.47 | 24.09 | 83.0 % |
| Q2 Listado por rango de fechas | `GET /pedidos?fecha_desde=2025-06-01&fecha_hasta=2025-06-07&page=1&size=20` | 66.42 | 1.64 | 132.93 | 16.89 | 87.3 % |
| Q3 Reporte ventas por país (1 mes) | `GET /reportes/ventas-por-pais?fecha_desde=2025-06-01&fecha_hasta=2025-06-30` | 147.83 | 99.74 | 166.88 | 126.89 | 24.0 % |
