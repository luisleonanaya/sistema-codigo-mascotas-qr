import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from empresa import avisos
from empresa.models import Mascota, Propietario

pytestmark = pytest.mark.django_db


@pytest.fixture
def enviados(monkeypatch, settings):
    settings.AVISOS_EN_SEGUNDO_PLANO = False
    settings.TELEGRAM_BOT_TOKEN = "prueba"
    settings.TELEGRAM_CHAT_ID = "equipo"
    settings.TELEGRAM_CHAT_DIFUSION = "comunidad"
    registro = []
    monkeypatch.setattr(
        avisos,
        "_enviar_telegram",
        lambda texto, chat_id=None: registro.append((chat_id or "equipo", texto)),
    )
    return registro


@pytest.fixture
def mascota():
    dueno = Propietario.objects.create(
        nombre="Ana Pérez", email="ana@example.com", telefono="5512345678"
    )
    return Mascota.objects.create(nombre="Max", tipo="Perro", propietario=dueno)


@pytest.fixture
def equipo(client):
    client.force_login(User.objects.create_user("equipo", password="x"))
    return client


def marcar(cliente, mascota, accion, **extra):
    return cliente.post(
        reverse("estado_extravio", args=[mascota.id]),
        {"accion": accion, "mensaje_extravio": "Cerca del mercado.", **extra},
    )


def test_sin_autorizacion_solo_avisa_al_equipo(equipo, mascota, enviados):
    marcar(equipo, mascota, "perdida")
    assert [chat for chat, _ in enviados] == ["equipo"]


def test_difusion_no_incluye_datos_del_dueno(equipo, mascota, enviados):
    marcar(equipo, mascota, "perdida", difundir="si")
    assert [chat for chat, _ in enviados] == ["equipo", "comunidad"]
    texto = enviados[1][1]
    assert "Se busca a Max" in texto
    for dato in ("Ana", "ana@example.com", "5512345678"):
        assert dato not in texto


def test_actualizar_mensaje_no_repite_el_aviso(equipo, mascota, enviados):
    marcar(equipo, mascota, "perdida")
    marcar(equipo, mascota, "perdida")
    assert len(enviados) == 1


def test_aviso_cuando_aparece(equipo, mascota, enviados):
    marcar(equipo, mascota, "perdida", difundir="si")
    enviados.clear()
    marcar(equipo, mascota, "encontrada", difundir="si")
    assert [chat for chat, _ in enviados] == ["equipo", "comunidad"]
    assert "ya está con su familia" in enviados[1][1]
    enviados.clear()
    marcar(equipo, mascota, "encontrada", difundir="si")
    assert enviados == []


def test_aviso_de_privacidad_es_publico(client):
    respuesta = client.get(reverse("privacidad"))
    assert respuesta.status_code == 200
    assert "253101110@cuautitlan.tecnm.mx" in respuesta.content.decode()
