import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import boto3
import pytest
from django import forms
from django.core.files.uploadedfile import SimpleUploadedFile
from moto import mock_aws
from PIL import Image

from empresa.imagenes import LADO_MAXIMO_PX, procesar_foto
from empresa.models import Mascota, Propietario
from empresa.views import generar_qr_mascota

# Etiquetas EXIF estándar
GPS_IFD = 0x8825
ORIENTACION = 0x0112
MODELO_CAMARA = 0x0110


def foto_de_prueba(nombre="gato.jpg", tamano=(3000, 2000), formato="JPEG", con_gps=True, orientacion=None, modo="RGB"):
    imagen = Image.new(modo, tamano, (200, 120, 40) if modo == "RGB" else (200, 120, 40, 128))
    exif = Image.Exif()
    exif[MODELO_CAMARA] = "Telefono de prueba"
    if con_gps:
        exif[GPS_IFD] = {1: "N", 2: (19.0, 26.0, 0.0), 3: "W", 4: (99.0, 8.0, 0.0)}
    if orientacion:
        exif[ORIENTACION] = orientacion
    buffer = BytesIO()
    imagen.save(buffer, format=formato, exif=exif.tobytes()) if formato == "JPEG" else imagen.save(buffer, format=formato)
    return SimpleUploadedFile(nombre, buffer.getvalue(), content_type=f"image/{formato.lower()}")


def abrir(archivo):
    archivo.seek(0)
    return Image.open(BytesIO(archivo.read()))


def test_quita_ubicacion_y_datos_del_telefono():
    resultado = abrir(procesar_foto(foto_de_prueba()))

    exif = resultado.getexif()
    assert GPS_IFD not in exif
    assert MODELO_CAMARA not in exif


def test_reduce_fotos_grandes_y_las_guarda_en_jpeg():
    archivo = procesar_foto(foto_de_prueba(tamano=(4160, 6240)))
    resultado = abrir(archivo)

    assert resultado.format == "JPEG"
    assert max(resultado.size) == LADO_MAXIMO_PX
    assert resultado.size == (1067, 1600)
    assert archivo.name.endswith(".jpg")


def test_aplica_la_orientacion_antes_de_quitar_metadatos():
    # Orientación 6 = la cámara guardó la foto girada 90°.
    resultado = abrir(procesar_foto(foto_de_prueba(tamano=(400, 300), orientacion=6)))

    assert resultado.size == (300, 400)


def test_png_con_transparencia_se_convierte_a_fondo_blanco():
    resultado = abrir(procesar_foto(foto_de_prueba("conejo.png", (500, 500), "PNG", con_gps=False, modo="RGBA")))

    assert resultado.mode == "RGB"


def test_el_nombre_original_no_se_conserva():
    archivo = procesar_foto(foto_de_prueba("Juan_Perez_calle_Reforma_12.jpg"))

    assert "Juan" not in archivo.name


def test_rechaza_archivos_que_no_son_imagen():
    falso = SimpleUploadedFile("virus.jpg", b"esto no es una imagen", content_type="image/jpeg")

    with pytest.raises(forms.ValidationError):
        procesar_foto(falso)


def test_rechaza_extensiones_no_permitidas():
    with pytest.raises(forms.ValidationError):
        procesar_foto(foto_de_prueba("gato.gif"))


@pytest.mark.django_db
def test_qr_de_mascota_se_entrega_incrustado(rf, settings):
    settings.SITE_URL = "https://mascotacontigo.me"
    propietario = Propietario.objects.create(
        nombre="Prueba", email="p@example.com", telefono="5555555555", direccion="Calle 1"
    )
    mascota = Mascota.objects.create(nombre="Max", tipo="Gato", propietario=propietario)

    url = generar_qr_mascota(rf.get("/"), mascota)

    assert url.startswith("data:image/png;base64,")


@pytest.mark.django_db
@mock_aws
def test_fotos_se_guardan_en_bucket_s3_con_enlace_firmado(settings):
    """Mismo protocolo que Cloudflare R2, simulado con moto."""
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="fotos-prueba")

    settings.STORAGES = {
        **settings.STORAGES,
        "default": {
            "BACKEND": "storages.backends.s3.S3Storage",
            "OPTIONS": {
                "bucket_name": "fotos-prueba",
                "access_key": "prueba",
                "secret_key": "prueba",
                "region_name": "us-east-1",
                "signature_version": "s3v4",
                "default_acl": None,
                "querystring_auth": True,
                "file_overwrite": False,
            },
        },
    }
    propietario = Propietario.objects.create(
        nombre="Prueba", email="p@example.com", telefono="5555555555", direccion="Calle 1"
    )
    mascota = Mascota.objects.create(nombre="Max", tipo="Gato", propietario=propietario)

    archivo = procesar_foto(foto_de_prueba())
    mascota.foto.save(archivo.name, archivo, save=True)

    claves = [o["Key"] for o in s3.list_objects_v2(Bucket="fotos-prueba")["Contents"]]
    assert claves == [mascota.foto.name]
    assert mascota.foto.name.startswith("mascotas/")
    assert "X-Amz-Signature=" in mascota.foto.url


def test_configuracion_usa_r2_cuando_hay_bucket():
    raiz = Path(__file__).resolve().parents[2]
    codigo = (
        "import django; django.setup();"
        "from django.conf import settings as s;"
        "print(s.STORAGES['default']['BACKEND']);"
        "print(s.STORAGES['default']['OPTIONS']['endpoint_url']);"
        "print(s.SERVE_MEDIA)"
    )
    entorno = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "djangoProject.settings",
        "DJANGO_DEBUG": "True",
        "R2_BUCKET": "mascotacontigo-fotos",
        "R2_ACCOUNT_ID": "abc123",
        "R2_ACCESS_KEY_ID": "x",
        "R2_SECRET_ACCESS_KEY": "y",
    }

    salida = subprocess.run(
        [sys.executable, "-c", codigo], cwd=raiz, env=entorno, capture_output=True, text=True, check=True
    ).stdout.split()

    assert salida == [
        "storages.backends.s3.S3Storage",
        "https://abc123.r2.cloudflarestorage.com",
        "False",
    ]
