import json
from unittest import mock
from urllib.parse import unquote

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.urls import reverse

from empresa import avisos
from empresa.models import EventoQR, Mascota, PlacaQR, Propietario

CELULAR = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36"


@pytest.fixture
def mascota(db):
    propietario = Propietario.objects.create(
        nombre="Ana López",
        email="ana@example.com",
        telefono="55 1234 5678",
        mostrar_contacto_publico=True,
    )
    placa = PlacaQR.objects.create(tipo_mascota="Perro", estado="Asignada")
    return Mascota.objects.create(
        propietario=propietario, placa_qr=placa, nombre="Toby", tipo="Perro"
    )


# --------------------------------------------------------------------------
# Números y enlaces de WhatsApp
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "escrito, esperado",
    [
        ("55 1234 5678", "525512345678"),
        ("(55) 1234-5678", "525512345678"),
        ("+52 55 1234 5678", "525512345678"),
        ("521 55 1234 5678", "525512345678"),
        ("1234", ""),
        ("", ""),
        (None, ""),
    ],
)
def test_numero_whatsapp(escrito, esperado):
    assert avisos.numero_whatsapp(escrito) == esperado


@pytest.mark.parametrize(
    "lat, lon, valido",
    [
        ("19.4326", "-99.1332", True),
        ("91", "0", False),
        ("0", "181", False),
        ("abc", "1", False),
        ("NaN", "1", False),
        (None, None, False),
        ("", "", False),
    ],
)
def test_coordenadas(lat, lon, valido):
    assert (avisos.coordenadas(lat, lon) is not None) == valido


@pytest.mark.django_db
def test_perfil_publico_tiene_whatsapp_del_dueno(client, mascota):
    respuesta = client.get(reverse("detalles_mascota", args=[mascota.id]))
    html = unquote(respuesta.content.decode())
    assert "https://wa.me/525512345678?text=Hola, encontré a Toby" in html
    assert "Escribir a su familia por WhatsApp" in html


def compartir(client, mascota, latitud=19.4326, longitud=-99.1332, agente=CELULAR):
    """Lo mismo que hace el botón "Compartir mi ubicación" del perfil."""
    return client.post(
        reverse("guardar_ubicacion", args=[mascota.id]),
        data=json.dumps({"latitud": latitud, "longitud": longitud}),
        content_type="application/json",
        HTTP_USER_AGENT=agente,
    )


@pytest.mark.django_db
def test_whatsapp_incluye_ubicacion_si_la_compartio(client, mascota):
    datos = compartir(client, mascota).json()
    assert datos["mapa"] == "https://www.google.com/maps?q=19.4326000,-99.1332000"
    assert datos["whatsapp"].startswith("https://wa.me/525512345678?text=")
    assert f"Estoy aquí: {datos['mapa']}" in unquote(datos["whatsapp"])


@pytest.mark.django_db
def test_la_ubicacion_no_viaja_en_la_direccion_de_la_pagina(client, mascota):
    url = reverse("detalles_mascota", args=[mascota.id])
    # El perfil ya no arma direcciones con coordenadas...
    assert "?lat=" not in client.get(url).content.decode()
    # ...y si alguien abre un enlace viejo, se ignoran.
    html = client.get(url + "?lat=19.4326&lon=-99.1332", HTTP_USER_AGENT=CELULAR).content.decode()
    assert "19.4326" not in html
    assert not EventoQR.objects.exists()


@pytest.mark.django_db
def test_dueno_privado_manda_whatsapp_al_equipo(client, mascota, settings):
    settings.WHATSAPP_EQUIPO = "525599998888"
    mascota.propietario.mostrar_contacto_publico = False
    mascota.propietario.save()

    html = unquote(client.get(reverse("detalles_mascota", args=[mascota.id])).content.decode())
    assert "https://wa.me/525599998888?text=" in html
    assert "525512345678" not in html
    assert "55 1234 5678" not in html
    assert mascota.placa_qr.codigo in html


@pytest.mark.django_db
def test_inicio_publico_tiene_boton_para_pedir_placa(client, settings):
    settings.WHATSAPP_EQUIPO = "525599998888"
    settings.PRECIO_PLACA = "$199 MXN"
    html = unquote(client.get(reverse("inicio")).content.decode())
    assert "https://wa.me/525599998888?text=Hola, quiero una placa QR" in html
    assert "$199 MXN" in html
    assert 'id="como-funciona"' in html
    assert 'id="preguntas"' in html
    # El QR del dibujo de la placa es real, no una imagen externa.
    assert 'class="placa-svg"' in html


# --------------------------------------------------------------------------
# Avisos por correo
# --------------------------------------------------------------------------
@pytest.mark.django_db
def test_escaneo_avisa_al_dueno_y_al_equipo(client, mascota, settings):
    settings.ALERTAS_EMAIL = ["equipo@example.com"]
    client.get(reverse("detalles_mascota", args=[mascota.id]), HTTP_USER_AGENT=CELULAR)

    destinatarios = sorted(m.to[0] for m in mail.outbox)
    assert destinatarios == ["ana@example.com", "equipo@example.com"]
    assert "escanearon la placa de Toby" in mail.outbox[0].subject


@pytest.mark.django_db
def test_escaneos_repetidos_no_llenan_el_correo(client, mascota):
    url = reverse("detalles_mascota", args=[mascota.id])
    for _ in range(3):
        client.get(url, HTTP_USER_AGENT=CELULAR)
    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_ubicacion_compartida_genera_aviso_con_mapa_y_evento(client, mascota):
    url = reverse("detalles_mascota", args=[mascota.id])
    client.get(url, HTTP_USER_AGENT=CELULAR)
    assert compartir(client, mascota).status_code == 200
    # Tocar otra vez el botón con la misma ubicación no duplica nada.
    assert compartir(client, mascota).status_code == 200

    assert len(mail.outbox) == 2
    assert "compartieron la ubicación de Toby" in mail.outbox[1].subject
    assert "https://www.google.com/maps?q=19.4326000,-99.1332000" in mail.outbox[1].body
    assert EventoQR.objects.filter(mascota=mascota).count() == 1


@pytest.mark.django_db
def test_dueno_que_no_acepta_avisos_no_recibe_correo(client, mascota, settings):
    settings.ALERTAS_EMAIL = ["equipo@example.com"]
    mascota.propietario.recibir_avisos = False
    mascota.propietario.save()

    client.get(reverse("detalles_mascota", args=[mascota.id]), HTTP_USER_AGENT=CELULAR)
    assert [m.to[0] for m in mail.outbox] == ["equipo@example.com"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "agente",
    [
        "",
        "WhatsApp/2.23.20.0",
        "facebookexternalhit/1.1",
        "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    ],
)
def test_vistas_previas_y_buscadores_no_avisan(client, mascota, agente):
    client.get(reverse("detalles_mascota", args=[mascota.id]), HTTP_USER_AGENT=agente)
    assert mail.outbox == []


@pytest.mark.django_db
def test_administrador_viendo_el_perfil_no_avisa(client, mascota):
    User.objects.create_user("admin", password="clave-segura-123")
    client.login(username="admin", password="clave-segura-123")
    client.get(reverse("detalles_mascota", args=[mascota.id]), HTTP_USER_AGENT=CELULAR)
    assert mail.outbox == []


@pytest.mark.django_db
def test_reporte_avisa_y_solo_el_equipo_ve_el_enlace_interno(client, mascota, settings):
    settings.ALERTAS_EMAIL = ["equipo@example.com"]
    respuesta = client.post(
        reverse("reportar_mascota_encontrada", args=[mascota.id]),
        data={
            "nombre_reportante": "Pedro",
            "telefono_reportante": "5587654321",
            "mensaje": "Está en el parque.",
            "referencia_ubicacion": "Frente a la iglesia",
            "latitud": "19.4326000",
            "longitud": "-99.1332000",
        },
        HTTP_USER_AGENT=CELULAR,
    )
    assert respuesta.status_code == 200
    assert "Escribir a su familia por WhatsApp" in respuesta.content.decode()

    correos = {m.to[0]: m for m in mail.outbox}
    assert set(correos) == {"ana@example.com", "equipo@example.com"}
    for correo in correos.values():
        assert "reportaron a Toby como encontrada" in correo.subject
        assert "https://wa.me/525587654321" in correo.body
        assert "https://www.google.com/maps?q=19.4326000,-99.1332000" in correo.body
    assert "/reportes-mascotas/" in correos["equipo@example.com"].body
    assert "/reportes-mascotas/" not in correos["ana@example.com"].body


@pytest.mark.django_db
def test_guardar_ubicacion_rechaza_coordenadas_invalidas(client, mascota):
    assert compartir(client, mascota, latitud="999", longitud="0").status_code == 400
    url = reverse("guardar_ubicacion", args=[mascota.id])
    for cuerpo in ("no es json", "[1, 2]"):
        respuesta = client.post(url, data=cuerpo, content_type="application/json")
        assert respuesta.status_code == 400
    assert not EventoQR.objects.exists()


@pytest.mark.django_db
def test_ubicacion_del_equipo_no_cuenta_como_escaneo(client, mascota):
    client.force_login(User.objects.create_user("equipo", password="x"))
    assert compartir(client, mascota).status_code == 200
    assert not EventoQR.objects.exists()
    assert mail.outbox == []


@pytest.mark.django_db
def test_fallo_de_correo_no_rompe_la_pagina(client, mascota):
    with mock.patch("empresa.cola.send_mail", side_effect=OSError("SMTP caído")):
        respuesta = client.get(
            reverse("detalles_mascota", args=[mascota.id]), HTTP_USER_AGENT=CELULAR
        )
    assert respuesta.status_code == 200


# --------------------------------------------------------------------------
# Telegram
# --------------------------------------------------------------------------
@pytest.mark.django_db
def test_telegram_recibe_el_aviso(client, mascota, settings):
    settings.TELEGRAM_BOT_TOKEN = "123:abc"
    settings.TELEGRAM_CHAT_ID = "-100200300"

    with mock.patch("empresa.cola.urlrequest.urlopen") as abrir:
        client.get(reverse("detalles_mascota", args=[mascota.id]), HTTP_USER_AGENT=CELULAR)

    peticion = abrir.call_args.args[0]
    assert peticion.full_url == "https://api.telegram.org/bot123:abc/sendMessage"
    datos = json.loads(peticion.data)
    assert datos["chat_id"] == "-100200300"
    assert "escanearon la placa de Toby" in datos["text"]


@pytest.mark.django_db
def test_telegram_caido_no_rompe_la_pagina(client, mascota, settings, caplog):
    settings.TELEGRAM_BOT_TOKEN = "123:secreto"
    settings.TELEGRAM_CHAT_ID = "1"
    with mock.patch("empresa.cola.urlrequest.urlopen", side_effect=OSError("sin red")):
        respuesta = client.get(
            reverse("detalles_mascota", args=[mascota.id]), HTTP_USER_AGENT=CELULAR
        )
    assert respuesta.status_code == 200
    assert "secreto" not in caplog.text
