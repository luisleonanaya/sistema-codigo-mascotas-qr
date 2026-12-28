"""Qué datos quedan a la vista de cualquiera."""

from urllib.parse import unquote

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.urls import reverse

from empresa.forms import FichaMedicaForm, MascotaActualizarForm, PropietarioForm
from empresa.models import Mascota, PlacaQR, Propietario
from empresa.validacion import tiene_datos_de_contacto


@pytest.fixture
def equipo(client):
    client.force_login(User.objects.create_user("equipo", password="x"))
    return client


def test_el_contacto_nace_oculto():
    assert Propietario().mostrar_contacto_publico is False
    casilla = str(PropietarioForm()["mostrar_contacto_publico"])
    assert "checkbox" in casilla and "checked" not in casilla


@pytest.mark.django_db
def test_si_la_familia_no_elige_nada_su_contacto_no_se_publica(equipo, client, settings):
    settings.WHATSAPP_EQUIPO = "525599998888"
    placa = PlacaQR.objects.create(tipo_mascota="Perro")
    respuesta = equipo.post(
        reverse("registrar_mascota"),
        {
            "propietario-nombre": "Ana López",
            "propietario-email": "ana@example.com",
            "propietario-telefono": "55 1234 5678",
            "propietario-direccion": "Calle Falsa 123",
            "propietario-recibir_avisos": "on",
            "mascota-placa_qr": str(placa.id),
            "mascota-nombre": "Toby",
            "mascota-tipo": "Perro",
        },
    )
    mascota = Mascota.objects.get()
    assert respuesta.url == reverse("detalles_mascota", args=[mascota.id])

    client.logout()
    html = unquote(client.get(respuesta.url).content.decode())
    for dato in ("Ana López", "ana@example.com", "5512345678", "55 1234 5678", "Calle Falsa"):
        assert dato not in html
    assert "https://wa.me/525599998888" in html


@pytest.mark.parametrize(
    "texto",
    [
        "Llámame al 5512345678",
        "Mi cel: 55 1234 5678.",
        "(55) 1234-5678",
        "+52 1 55 1234 5678",
        "55.12.34.56.78",
        "Escribe a ana.lopez@example.com",
    ],
)
def test_reconoce_telefonos_y_correos(texto):
    assert tiene_datos_de_contacto(texto)


@pytest.mark.parametrize(
    "texto",
    [
        "Se perdió el 24/12/2026 a las 18:30 cerca del mercado.",
        "Se perdió el 24-12-2026 18 30, traía collar rojo",
        "Vista el 2026-12-24 1830",
        "Chip 941000012345678",
        "Chip 941 000 012 345 678",
        "Calle 5 de Mayo 123, C.P. 54700",
        "Recompensa de $1,500 a quien la encuentre @ parque",
        "",
    ],
)
def test_no_confunde_fechas_chips_ni_domicilios(texto):
    assert not tiene_datos_de_contacto(texto)


@pytest.mark.django_db
def test_mensaje_de_extravio_con_telefono_no_se_publica(equipo, client, settings):
    settings.ALERTAS_EMAIL = ["equipo@example.com"]
    mascota = Mascota.objects.create(nombre="Toby", tipo="Perro")
    respuesta = equipo.post(
        reverse("estado_extravio", args=[mascota.id]),
        {"accion": "perdida", "mensaje_extravio": "Es miedoso. Llamen al 55 1234 5678.", "difundir": "si"},
    )
    assert "Este texto es público" in respuesta.content.decode()
    mascota.refresh_from_db()
    assert not mascota.extraviada and mascota.mensaje_extravio == ""
    assert mail.outbox == []


@pytest.mark.django_db
def test_los_demas_textos_publicos_tambien_se_revisan():
    datos = {"nombre": "Toby", "tipo": "Perro"}
    telefono = "Su dueño contesta en el 5512345678"
    for campo in ("senas_particulares", "descripcion", "estado_salud"):
        assert campo in MascotaActualizarForm({**datos, campo: telefono}, instance=Mascota()).errors
    for campo in ("alergias", "medicamentos", "estado_salud"):
        assert campo in FichaMedicaForm({campo: telefono}, instance=Mascota()).errors
    # El teléfono del veterinario tiene su propio campo.
    formulario = FichaMedicaForm(
        {"veterinario_nombre": "Clínica San José", "veterinario_telefono": "5512345678"}, instance=Mascota()
    )
    assert formulario.is_valid(), formulario.errors


@pytest.mark.django_db
def test_abrir_un_enlace_no_borra_a_una_mascota(equipo):
    mascota = Mascota.objects.create(nombre="Toby", tipo="Perro")
    assert equipo.get(reverse("borrar_mascota", args=[mascota.id])).status_code == 405
    assert Mascota.objects.filter(pk=mascota.pk).exists()


@pytest.mark.django_db
def test_la_lista_de_placas_libres_pide_sesion(client):
    PlacaQR.objects.create(tipo_mascota="Perro")
    respuesta = client.get(reverse("placas_disponibles"), {"tipo": "Perro"})
    assert respuesta.status_code == 302 and respuesta.url.startswith(reverse("login"))
