"""
Genera los archivos de origen del laboratorio:
  - data/pedidos.csv     (CSV, > 200 registros, con errores a propósito)
  - data/productos.json  (JSON anidado categorías -> productos, con errores)

Los errores incluidos (nulos, duplicados, fechas en varios formatos,
códigos inexistentes, etc.) existen para que el ETL tenga algo que limpiar.
Uso:  python data/generar_datos.py
"""
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(2026)  # resultados reproducibles
DATA = Path(__file__).resolve().parent

# ---------------------------------------------------------------- productos
CATALOGO = {
    "Electrónica": [
        ("Laptop 14 pulgadas", 899.00), ("Monitor 27 4K", 349.90), ("Teclado mecánico", 79.50),
        ("Mouse inalámbrico", 24.99), ("Audífonos Bluetooth", 59.90), ("Tablet 10 pulgadas", 289.00),
        ("Disco SSD 1TB", 94.75),
    ],
    "Hogar": [
        ("Cafetera espresso", 159.00), ("Licuadora 1.5L", 64.90), ("Lámpara LED escritorio", 32.50),
        ("Juego de sábanas", 45.00), ("Aspiradora robot", 249.00), ("Freidora de aire", 119.90),
    ],
    "Deportes": [
        ("Balón de fútbol", 29.90), ("Bicicleta montaña", 499.00), ("Mat de yoga", 22.00),
        ("Mancuernas 10kg", 54.00), ("Zapatillas running", 89.90), ("Botella térmica", 18.50),
    ],
    "Libros": [
        ("Fundamentos de Bases de Datos", 65.00), ("Python para Análisis de Datos", 48.90),
        ("Clean Code", 42.00), ("Diseño de APIs REST", 39.90), ("Estructuras de Datos", 51.00),
    ],
    "Oficina": [
        ("Silla ergonómica", 189.00), ("Escritorio ajustable", 329.00), ("Pizarra blanca", 35.00),
        ("Organizador de cables", 12.90), ("Impresora multifunción", 179.00), ("Resma de papel A4", 6.50),
    ],
}

categorias_json = []
skus = []
n = 1
for cat, prods in CATALOGO.items():
    lista = []
    for nombre, precio in prods:
        sku = f"SKU-{n:04d}"
        skus.append(sku)
        lista.append({"sku": sku, "nombre": nombre, "precio": precio,
                      "stock": random.randint(40, 400), "activo": True})
        n += 1
    categorias_json.append({"categoria": cat, "productos": lista})

# --- errores intencionales en el JSON ---
c0 = categorias_json[0]["productos"]
c0[2]["precio"] = "$79.50"                                   # precio como texto
c0[0]["precio"] = "1,099.00"                                 # separador de miles
categorias_json[1]["productos"][1]["nombre"] = "  licuadora 1.5l  "  # espacios/minúsculas
categorias_json[1]["productos"].append(dict(categorias_json[1]["productos"][0]))  # SKU duplicado
categorias_json[2]["productos"].append(
    {"sku": "SKU-9001", "nombre": "Producto sin precio", "precio": None, "stock": 10, "activo": True})
categorias_json[2]["productos"].append(
    {"sku": "SKU-9002", "nombre": "Producto precio negativo", "precio": -15.0, "stock": 5, "activo": True})
categorias_json[3]["productos"][0]["stock"] = None           # stock nulo -> se imputa 0
categorias_json[3]["productos"].append(
    {"sku": "sku-9003 ", "nombre": None, "precio": 20.0, "stock": 3, "activo": True})  # sin nombre
categorias_json[4]["categoria"] = "  oficina "                # categoría mal escrita

with open(DATA / "productos.json", "w", encoding="utf-8") as f:
    json.dump({"fuente": "Catálogo interno de productos", "version": "2025.12",
               "categorias": categorias_json}, f, ensure_ascii=False, indent=2)

# ---------------------------------------------------------------- pedidos
PAISES = ["EC", "CO", "PE", "CL", "AR", "MX", "US", "ES", "BR", "DE"]
NOMBRES = ["Ana", "Luis", "María", "Carlos", "Sofía", "Diego", "Valeria", "Jorge", "Camila", "Andrés",
           "Lucía", "Mateo", "Paula", "Javier", "Daniela", "Gabriel", "Isabel", "Ricardo", "Elena", "Tomás"]
APELLIDOS = ["Pérez", "Gómez", "Rodríguez", "Torres", "Vargas", "Morales", "Castro", "Ruiz",
             "Herrera", "Mendoza", "Silva", "Rojas", "Flores", "Navarro", "Ortiz"]
ESTADOS = ["pendiente", "enviado", "entregado", "entregado", "entregado", "cancelado"]

clientes = []
usados = set()
while len(clientes) < 45:
    nom, ape = random.choice(NOMBRES), random.choice(APELLIDOS)
    email = f"{nom.lower()}.{ape.lower()}{random.randint(1, 99)}@correo.com"
    email = email.translate(str.maketrans("áéíóúñ", "aeioun"))
    if email in usados:
        continue
    usados.add(email)
    clientes.append({"nombre": f"{nom} {ape}", "email": email, "pais": random.choice(PAISES)})

inicio = date(2025, 1, 1)
filas = []
for i in range(1, 121):
    cli = random.choice(clientes)
    f = inicio + timedelta(days=random.randint(0, 364))
    estado = random.choice(ESTADOS)
    for sku in random.sample(skus, random.randint(1, 3)):
        filas.append({
            "codigo_pedido": f"PED-{i:05d}", "fecha": f.isoformat(),
            "cliente_nombre": cli["nombre"], "cliente_email": cli["email"], "pais_codigo": cli["pais"],
            "sku": sku, "cantidad": str(random.randint(1, 4)), "estado": estado,
        })

# --- errores intencionales en el CSV ---
def fila(i):
    return filas[i]

for i in range(0, len(filas), 9):                    # fechas en formato dd/mm/aaaa
    d = date.fromisoformat(fila(i)["fecha"]); fila(i)["fecha"] = d.strftime("%d/%m/%Y")
for i in range(4, len(filas), 13):                   # fechas tipo 05-Mar-2025
    if "/" not in fila(i)["fecha"]:
        d = date.fromisoformat(fila(i)["fecha"]); fila(i)["fecha"] = d.strftime("%d-%b-%Y")
for i in range(2, len(filas), 11):                   # email con mayúsculas y espacios
    fila(i)["cliente_email"] = "  " + fila(i)["cliente_email"].upper() + " "
for i in range(3, len(filas), 17):                   # estados mal escritos
    fila(i)["estado"] = random.choice(["ENTREGADO", " Enviado", "Pendiente ", "entregado."])
for i in range(6, len(filas), 19):                   # país en minúsculas/espacios
    fila(i)["pais_codigo"] = " " + fila(i)["pais_codigo"].lower()

extra = []
base = fila(10)
extra.append(dict(base))                                             # duplicado exacto
extra.append(dict(fila(20)))                                         # duplicado exacto
extra.append(dict(fila(30)))                                         # duplicado exacto
extra.append({**base, "codigo_pedido": "PED-90001", "cliente_email": ""})          # email nulo
extra.append({**base, "codigo_pedido": "PED-90002", "cliente_email": "correo-invalido"})
extra.append({**base, "codigo_pedido": "PED-90003", "fecha": "2025-13-45"})        # fecha imposible
extra.append({**base, "codigo_pedido": "PED-90004", "fecha": ""})                  # fecha nula
extra.append({**base, "codigo_pedido": "PED-90005", "sku": "SKU-7777"})            # SKU inexistente
extra.append({**base, "codigo_pedido": "PED-90006", "sku": "SKU-9001"})            # SKU rechazado en JSON
extra.append({**base, "codigo_pedido": "PED-90007", "cantidad": "0"})              # cantidad no válida
extra.append({**base, "codigo_pedido": "PED-90008", "cantidad": "dos"})            # cantidad no numérica
extra.append({**base, "codigo_pedido": "PED-90009", "cantidad": "-3"})
extra.append({**base, "codigo_pedido": "PED-90010", "estado": "perdido"})          # estado inválido
extra.append({**base, "codigo_pedido": "PED-90011", "cliente_email": "nuevo.cliente@correo.com",
              "cliente_nombre": "Cliente Extranjero", "pais_codigo": "XX"})        # país inexistente
extra.append({**base, "codigo_pedido": "PED-90012", "cliente_nombre": "",
              "cliente_email": "sin.nombre@correo.com"})                           # nombre nulo -> imputar
filas.extend(extra)
random.shuffle(filas)

campos = ["codigo_pedido", "fecha", "cliente_nombre", "cliente_email", "pais_codigo", "sku", "cantidad", "estado"]
with open(DATA / "pedidos.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=campos)
    w.writeheader()
    w.writerows(filas)

print(f"pedidos.csv   -> {len(filas)} filas")
print(f"productos.json -> {sum(len(c['productos']) for c in categorias_json)} productos")
