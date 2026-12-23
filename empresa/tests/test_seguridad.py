import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from empresa.models import PlacaQR, Propietario
from empresa.views import url_publica

RUTAS_PRIVADAS = [
    ("listar_propietarios", []),
    ("listar_mascotas", []),
    ("listar_placas_qr", []),
    ("listar_reportes_mascota", []),
    ("registrar_mascota", []),
    ("generar_placas_qr", []),
    ("imprimir_placas_qr", []),
    ("admin_panel", []),
]


@pytest.mark.django_db
@pytest.mark.parametrize("nombre,args", RUTAS_PRIVADAS)
def test_rutas_privadas_piden_inicio_de_sesion(client, nombre, args):
    respuesta = client.get(reverse(nombre, args=args))

    assert respuesta.status_code == 302
    assert respuesta.url.startswith(reverse("login"))


@pytest.mark.django_db
def test_anonimo_no_puede_eliminar_propietario(client):
    propietario = Propietario.objects.create(
        nombre="Prueba",
        email="prueba@example.com",
        telefono="5555555555",
        direccion="Dirección de prueba",
    )

    respuesta = client.post(reverse("eliminar_propietario", args=[propietario.id]))

    assert respuesta.status_code == 302
    assert respuesta.url.startswith(reverse("login"))
    assert Propietario.objects.filter(id=propietario.id).exists()


@pytest.mark.django_db
def test_lista_de_propietarios_visible_con_sesion(client):
    usuario = User.objects.create_user(username="admin", password="clave-segura-123")
    client.force_login(usuario)

    respuesta = client.get(reverse("listar_propietarios"))

    assert respuesta.status_code == 200


@pytest.mark.django_db
def test_perfil_de_placa_sigue_siendo_publico(client):
    placa = PlacaQR.objects.create(tipo_mascota="Perro", estado="Disponible", activo=True)

    respuesta = client.get(reverse("detalle_placa_qr", args=[placa.id]))

    assert respuesta.status_code == 200


def test_url_publica_usa_site_url(rf, settings):
    settings.SITE_URL = "https://codigomascotasqr.me"
    peticion = rf.get("/", HTTP_HOST="localhost")

    assert url_publica(peticion, "/placa/abc/") == "https://codigomascotasqr.me/placa/abc/"


def test_url_publica_sin_site_url_usa_el_dominio_de_la_peticion(rf, settings):
    settings.SITE_URL = ""
    peticion = rf.get("/", HTTP_HOST="testserver")

    assert url_publica(peticion, "/placa/abc/") == "http://testserver/placa/abc/"


def test_produccion_no_arranca_sin_clave_secreta():
    raiz = Path(__file__).resolve().parents[2]
    entorno = {
        k: v for k, v in os.environ.items() if k not in {"DJANGO_SECRET_KEY", "DJANGO_DEBUG"}
    }
    entorno["DJANGO_DEBUG"] = "False"

    resultado = subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        cwd=raiz,
        env={**entorno, "DJANGO_SETTINGS_MODULE": "djangoProject.settings"},
        capture_output=True,
        text=True,
    )

    assert resultado.returncode != 0
    assert "DJANGO_SECRET_KEY" in resultado.stderr
