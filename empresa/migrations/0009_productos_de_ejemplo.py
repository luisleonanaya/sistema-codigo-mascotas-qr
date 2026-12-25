from decimal import Decimal

from django.db import migrations

# Productos de ejemplo con precios ficticios. Se editan o se ocultan
# desde el administrador de Django (/admin/ → Productos).
PRODUCTOS = [
    {
        "nombre": "Placa QR redonda de latón",
        "descripcion": "La clásica: 3 cm de diámetro, grabada a láser para que el código no se borre con el uso.",
        "precio": Decimal("150.00"),
        "especie": "Perro",
        "forma": "redonda",
        "orden": 1,
    },
    {
        "nombre": "Placa QR en forma de hueso",
        "descripcion": "Aluminio ligero en color verde. Para perros medianos y grandes.",
        "precio": Decimal("170.00"),
        "especie": "Perro",
        "forma": "hueso",
        "orden": 2,
    },
    {
        "nombre": "Placa QR mini para gato",
        "descripcion": "2 cm y muy ligera, para que no le estorbe. Incluye argolla pequeña.",
        "precio": Decimal("130.00"),
        "especie": "Gato",
        "forma": "mini",
        "orden": 3,
    },
    {
        "nombre": "Collar ajustable con placa QR",
        "descripcion": "Collar de nylon con hebilla y la placa redonda ya colocada. Tallas chica, mediana y grande.",
        "precio": Decimal("280.00"),
        "especie": "Perro",
        "forma": "collar",
        "orden": 4,
    },
    {
        "nombre": "Collar de seguridad para gato con placa",
        "descripcion": "Broche que se abre si el collar se atora, para que no se lastime. Con placa mini.",
        "precio": Decimal("240.00"),
        "especie": "Gato",
        "forma": "collar",
        "orden": 5,
    },
    {
        "nombre": "Placa de repuesto",
        "descripcion": "Si la tuya se perdió o se dañó: misma mascota y mismo perfil, placa nueva.",
        "precio": Decimal("90.00"),
        "especie": "Todas",
        "forma": "repuesto",
        "orden": 6,
    },
]


def crear(apps, schema_editor):
    Producto = apps.get_model("empresa", "Producto")
    for datos in PRODUCTOS:
        Producto.objects.get_or_create(nombre=datos["nombre"], defaults=datos)


def borrar(apps, schema_editor):
    Producto = apps.get_model("empresa", "Producto")
    Producto.objects.filter(nombre__in=[p["nombre"] for p in PRODUCTOS]).delete()


class Migration(migrations.Migration):
    dependencies = [("empresa", "0008_extraviada_ficha_tienda_contacto")]
    operations = [migrations.RunPython(crear, borrar)]
