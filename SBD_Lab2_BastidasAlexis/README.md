# SBD Lab 2: Integración de Fuentes de Datos y Acceso mediante APIs

Sistema de Bases de Datos · Práctica N° 4 · NRC 32805

Este proyecto integra **3 fuentes heterogéneas** en **MySQL 8**: un CSV de pedidos, un JSON de productos y la API pública del **Banco Mundial** (World Bank API v2, gratuita y sin API key). Lo hace mediante un **pipeline ETL** transaccional en Python y luego expone los datos en una **API RESTful** hecha con FastAPI.

## Arquitectura

```mermaid
flowchart LR
    A[pedidos.csv<br/>267 filas] --> E
    B[productos.json<br/>anidado] --> E
    C[API Banco Mundial<br/>HTTPS / JSON] --> E
    E["ETL Python<br/>Extract → Transform → Load<br/>(pandas + SQLAlchemy)"] -->|"BEGIN / COMMIT / ROLLBACK"| D[(MySQL 8<br/>sbd_lab2<br/>6 tablas)]
    E --> L[logs: métricas<br/>y rechazados]
    D <-->|"consultas parametrizadas (ORM)"| F[API REST FastAPI<br/>uvicorn]
    F <-->|"HTTP + JSON"| G[Clientes:<br/>Postman / pytest / Swagger]
```

## Estructura

```
SBD_Lab2_ApellidoNombre/
├── sql/
│   ├── schema.sql              DDL: 6 tablas con PK, FK, UNIQUE y CHECK
│   ├── indices.sql             índices de optimización (se crean DESPUÉS de medir)
│   └── consultas_explain.sql   consultas para EXPLAIN ANALYZE en Workbench
├── data/
│   ├── pedidos.csv             fuente CSV (con errores a propósito)
│   ├── productos.json          fuente JSON (con errores a propósito)
│   ├── paises_respaldo.json    copia de la API, por si no hay internet
│   └── generar_datos.py        script que regenera el CSV y el JSON
├── etl/
│   ├── etl.py                  pipeline ETL
│   └── logs/                   métricas, rechazados y bitácora de cada ejecución
├── api/
│   ├── main.py                 endpoints
│   ├── models.py               modelos ORM
│   ├── schemas.py              validación de entrada y salida (Pydantic)
│   └── database.py             conexión (.env) y pool de conexiones
├── tests/
│   ├── test_api.py             21 pruebas pytest
│   └── postman_collection.json 30 peticiones, 42 aserciones
├── perf/
│   ├── benchmark.py            EXPLAIN ANALYZE y latencia antes y después de los índices
│   └── resultados/             aquí se guardan los resultados
├── docs/
│   ├── matriz_mapeo_etl.md     matriz de mapeo y reglas de transformación
│   └── openapi.json            especificación OpenAPI exportada
├── .env.example
├── requirements.txt
└── pytest.ini
```

## Modelo relacional

| Tabla | Origen | PK | FK | UNIQUE | CHECK |
|---|---|---|---|---|---|
| `paises` | API Banco Mundial | pais_id | — | codigo_iso | código `^[A-Z]{2}$`, población ≥ 0 |
| `categorias` | JSON | categoria_id | — | nombre | nombre no vacío |
| `productos` | JSON | producto_id | categoria_id | sku | precio > 0, stock ≥ 0 |
| `clientes` | CSV | cliente_id | pais_id | email | formato de email |
| `pedidos` | CSV / API | pedido_id | cliente_id | codigo | estado ∈ {pendiente, enviado, entregado, cancelado}, total ≥ 0 |
| `detalle_pedido` | CSV / API | detalle_id | pedido_id (CASCADE), producto_id | (pedido_id, producto_id) | cantidad > 0, precio > 0 |

---

## Instalación y ejecución (Windows)

**Requisitos:** MySQL 8.0.18 o superior (probado con 8.0.40), Python 3.10 o superior e internet para consumir la API.

### 1. Instalar las dependencias
Abre una terminal **en la carpeta del proyecto**:
```cmd
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```
> Si PowerShell no te deja activar el entorno, ejecuta antes `Set-ExecutionPolicy -Scope Process Bypass`, o usa CMD.

### 2. Configurar la conexión
Copia `.env.example` como `.env` y pon tu contraseña de MySQL:
```cmd
copy .env.example .env
notepad .env
```

### 3. Crear la base de datos
**Opción A, con MySQL Workbench:** *File → Open SQL Script →* `sql/schema.sql` y luego el botón ⚡ (Execute).

**Opción B, desde CMD:**
```cmd
"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" -u root -p < sql\schema.sql
```

### 4. Ejecutar el ETL
```cmd
python etl\etl.py
```
- Sin internet: `python etl\etl.py --usar-respaldo`
- Para demostrar el ROLLBACK: `python etl\etl.py --simular-fallo`. Provoca un error a mitad de la carga y muestra que la base quedó intacta.

Al final imprime la tabla de métricas (leídos, depurados, duplicados, rechazados, válidos e insertados) y genera estos archivos en `etl/logs/`: `metricas_etl.json`, `rechazados.csv` y `etl_<fecha>.log`.

### 5. Levantar la API
```cmd
uvicorn api.main:app --reload
```
- Swagger (documentación interactiva): http://127.0.0.1:8000/docs
- Especificación OpenAPI: http://127.0.0.1:8000/openapi.json

### 6. Ejecutar las pruebas
**pytest** (no hace falta que la API esté levantada):
```cmd
pytest -v
```
**Postman:** *Import →* `tests/postman_collection.json` *→ Run collection*. En este caso la API **sí** debe estar levantada.

### 7. Comparar el rendimiento con y sin índices
```cmd
python perf\benchmark.py --poblar 100000
python perf\benchmark.py --medir
```
El primer comando inserta 100 000 pedidos simulados (`SIM-…`), porque con 120 pedidos todo tarda menos de 1 ms y los índices no se notan. El segundo mide sin índices, crea los de `sql/indices.sql`, vuelve a medir y guarda `perf/resultados/comparativa.md`, `explain_antes.txt` y `explain_despues.txt`.

Para borrar los datos simulados: `python perf\benchmark.py --limpiar`

---

## Endpoints

| # | Método | Ruta | Parámetros | Éxito | Errores |
|---|---|---|---|---|---|
| 1 | GET | `/pedidos` | `page`, `size` (1–100), `estado`, `pais`, `cliente_id`, `fecha_desde`, `fecha_hasta` | 200 | 400 |
| 2 | GET | `/pedidos/{pedido_id}` | — | 200 | 404 |
| 3 | GET | `/reportes/ventas-por-pais` | `fecha_desde`, `fecha_hasta`, `incluir_cancelados` | 200 | 400 |
| 4 | POST | `/pedidos` | body: `cliente_id`, `fecha?`, `items[{producto_id, cantidad}]` | 201 | 400, 409 |
| 5 | PATCH | `/pedidos/{pedido_id}` | body: `estado` | 200 | 400, 404, 409 |
| 6 | DELETE | `/pedidos/{pedido_id}` | — | 204 | 404, 409 |
| + | POST | `/clientes` | body: `nombre`, `email`, `pais_codigo` | 201 | 400, 409 |
| + | GET | `/productos` | — | 200 | — |

**Códigos de estado:**
- **400:** datos inválidos. Lo detecta Pydantic antes de tocar la base.
- **404:** el recurso no existe.
- **409:** conflicto de integridad. Puede ser una FK inexistente, un email duplicado (UNIQUE), stock insuficiente (CHECK) o una transición de estado no permitida.

**Ejemplo de POST /pedidos:**
```json
{ "cliente_id": 1, "items": [ {"producto_id": 1, "cantidad": 2}, {"producto_id": 5, "cantidad": 1} ] }
```
Toda la operación se ejecuta en **una sola transacción**:
1. Inserta el pedido.
2. Por cada ítem, descuenta el stock (el `CHECK stock >= 0` de MySQL impide quedar en negativo) e inserta el detalle.
3. Hace COMMIT.

Si falla cualquier ítem se hace **ROLLBACK** de todo: no queda el pedido y tampoco se descuenta el stock de los ítems anteriores. Las pruebas `test_rollback_*` lo demuestran.

## Seguridad
- **Sin SQL concatenado:** todas las consultas usan el ORM o SQLAlchemy Core con parámetros enlazados. La prueba `test_intento_de_inyeccion_sql_no_afecta` envía un payload de inyección y verifica que se guarda como texto literal.
- **Credenciales fuera del código:** se leen del archivo `.env`, que no se entrega.
- **Pool de conexiones** con `pool_size=5`, `max_overflow=10` y `pool_pre_ping`.

## Nota sobre los índices
InnoDB crea automáticamente un índice para cada **FK**, por lo que los JOIN ya están indexados. Los índices que se agregan son los de las **columnas de filtrado**: `estado` y `fecha`.
