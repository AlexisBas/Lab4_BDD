# Matriz de mapeo y reglas de transformación ETL

## Fuente 1 — API externa del Banco Mundial → `paises`
- Países: `GET https://api.worldbank.org/v2/country?format=json&per_page=400`
- Población: `GET https://api.worldbank.org/v2/country/all/indicator/SP.POP.TOTL?format=json&mrnev=1&per_page=400`
- La respuesta tiene la forma `[metadatos, [registros...]]`; se valida esa estructura antes de procesar.
- Respaldo sin internet: `data/paises_respaldo.json`, con el mismo formato.

| Campo origen (JSON) | Columna destino | Tipo destino | Regla de transformación / validación |
|---|---|---|---|
| `region.value` = `"Aggregates"` | — | — | Son agregados regionales ("World", "Euro area"…), no países → **rechazo** |
| `iso2Code` | `paises.codigo_iso` | CHAR(2) UNIQUE | `strip()` + `upper()`; debe cumplir `^[A-Z]{2}$`, si no → **rechazo** |
| `name` | `paises.nombre` | VARCHAR(100) | Quitar espacios extra; vacío → **rechazo** |
| `region.value` | `paises.region` | VARCHAR(50) | Se aplana el objeto anidado `region`; quitar espacios sobrantes (`"Latin America & Caribbean "`); vacío → `"Desconocida"` |
| `capitalCity` | `paises.capital` | VARCHAR(100) NULL | Texto vacío → `NULL` |
| `value` del indicador `SP.POP.TOTL` | `paises.poblacion` | BIGINT CHECK ≥ 0 | Se une por `country.id` = `iso2Code`; nulo o negativo → se imputa `0` |
| — | — | — | Duplicados por `codigo_iso` → se conserva el primero |

## Fuente 2 — `data/productos.json` → `categorias`, `productos`
Estructura anidada `categorias[] → productos[]`, aplanada con `pandas.json_normalize`.

| Campo origen (JSON) | Columna destino | Tipo destino | Regla de transformación / validación |
|---|---|---|---|
| `categorias[].categoria` | `categorias.nombre` | VARCHAR(60) UNIQUE | Quitar espacios extra; primera letra en mayúscula (`"  oficina "` → `"Oficina"`) |
| `productos[].sku` | `productos.sku` | VARCHAR(20) UNIQUE | `strip()` + `upper()`; nulo → **rechazo**; duplicado → se conserva el primero |
| `productos[].nombre` | `productos.nombre` | VARCHAR(120) | Quitar espacios extra, capitalizar; nulo → **rechazo** |
| `productos[].precio` | `productos.precio` | DECIMAL(10,2) CHECK > 0 | Texto `"$79.50"` / `"1,099.00"` → número; nulo o no numérico → **rechazo**; ≤ 0 → **rechazo** |
| `productos[].stock` | `productos.stock` | INT CHECK ≥ 0 | Nulo → se imputa `0`; negativo o no numérico → **rechazo** |
| (categoría del padre) | `productos.categoria_id` | FK → categorias | Se resuelve el ID generado al insertar la categoría |

## Fuente 3 — `data/pedidos.csv` → `clientes`, `pedidos`, `detalle_pedido`
Se lee todo como texto (`dtype=str`) para convertir los tipos de forma controlada.

| Columna origen (CSV) | Columna destino | Tipo destino | Regla de transformación / validación |
|---|---|---|---|
| (fila completa) | — | — | Duplicados exactos → se eliminan (`drop_duplicates`) |
| `cliente_email` | `clientes.email` | VARCHAR(150) UNIQUE | `strip()` + `lower()`; vacío → **rechazo**; formato inválido → **rechazo** |
| `cliente_nombre` | `clientes.nombre` | VARCHAR(120) | Quitar espacios extra; vacío → se imputa `"Cliente sin nombre"` |
| `pais_codigo` | `clientes.pais_id` | FK → paises | `strip()` + `upper()`; si no existe en la Fuente 1 → **rechazo (integridad referencial)** |
| `fecha` (mínima del cliente) | `clientes.fecha_registro` | DATE | Fecha del primer pedido del cliente |
| `codigo_pedido` | `pedidos.codigo` | VARCHAR(20) UNIQUE | `strip()` + `upper()`; vacío → **rechazo** |
| `fecha` | `pedidos.fecha` | DATE | Acepta `AAAA-MM-DD`, `DD/MM/AAAA` y `DD-Mon-AAAA` → ISO; vacía o imposible (`2025-13-45`) → **rechazo** |
| `estado` | `pedidos.estado` | VARCHAR(12) CHECK IN (...) | `strip()`, `lower()`, quitar puntos (`" Enviado"` → `"enviado"`); valor fuera del dominio → **rechazo** |
| (calculado) | `pedidos.total` | DECIMAL(12,2) CHECK ≥ 0 | Σ cantidad × precio del producto |
| `sku` | `detalle_pedido.producto_id` | FK → productos | `strip()` + `upper()`; si no existe o fue rechazado en la Fuente 2 → **rechazo (integridad referencial)** |
| `cantidad` | `detalle_pedido.cantidad` | INT CHECK > 0 | Texto → entero; no numérico (`"dos"`) → **rechazo**; ≤ 0 → **rechazo** |
| (precio del producto) | `detalle_pedido.precio_unitario` | DECIMAL(10,2) | Se toma de `productos.precio` al momento de la carga |
| — | — | — | Mismo pedido + mismo SKU repetido tras normalizar → se conserva el primero (UNIQUE pedido_id, producto_id) |

## Carga (Load)
- Orden respetando las FK: `paises → categorias → productos → clientes → pedidos → detalle_pedido`.
- **Una sola transacción** (`engine.begin()` = BEGIN … COMMIT); ante cualquier excepción → **ROLLBACK** total.
- Recarga completa con `DELETE` (no `TRUNCATE`, porque en MySQL `TRUNCATE` hace COMMIT implícito y no se podría revertir).
- Inserción masiva con sentencias parametrizadas (`executemany`).
- Las filas rechazadas se registran con su motivo en `etl/logs/rechazados.csv`.
