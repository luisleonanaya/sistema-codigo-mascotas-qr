"""Pantallas internas: listas por páginas, altas, cambios y bajas."""

import re

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from empresa.models import Mascota, PlacaQR, Propietario, ReporteMascotaEncontrada

pytestmark = pytest.mark.django_db


@pytest.fixture
def equipo(client):
    client.force_login(User.objects.create_user("equipo", password="x"))
    return client


def llenar(n):
    propietarios = Propietario.objects.bulk_create(
        Propietario(nombre=f"Persona {k:03d}", email=f"p{k:03d}@example.com", telefono=f"55{k:08d}")
        for k in range(n)
    )
    placas = [PlacaQR(tipo_mascota="Perro", estado="Asignada", codigo=f"QR-PERRO-{k:03d}") for k in range(n)]
    PlacaQR.objects.bulk_create(placas)
    mascotas = Mascota.objects.bulk_create(
        Mascota(propietario=propietarios[k], placa_qr=placas[k], nombre=f"Mascota {k:03d}", tipo="Perro")
        for k in range(n)
    )
    ReporteMascotaEncontrada.objects.bulk_create(
        ReporteMascotaEncontrada(mascota=m, mensaje=f"Vi a {m.nombre} en el parque.") for m in mascotas
    )


LISTAS = [
    ("listar_mascotas", "Mascota 007"),
    ("listar_propietarios", "Persona 007"),
    ("listar_placas_qr", "QR-PERRO-007"),
    ("listar_reportes_mascota", "Mascota 007"),
]


@pytest.mark.parametrize("ruta, buscar", LISTAS)
def test_las_listas_van_por_paginas_y_se_pueden_buscar(equipo, ruta, buscar, django_assert_max_num_queries):
    llenar(60)
    url = reverse(ruta)
    renglones = lambda html: html.split("<tbody>")[1].count("<tr>")

    with django_assert_max_num_queries(5):
        primera = equipo.get(url).content.decode()
    assert renglones(primera) == 50
    assert "Página 1 de 2" in primera and "(60 en total)" in primera
    assert 'rel="next"' in primera and 'rel="prev"' not in primera

    segunda = equipo.get(url, {"pagina": 2}).content.decode()
    assert renglones(segunda) == 10
    assert 'rel="prev"' in segunda and 'rel="next"' not in segunda
    # Una página que no existe lleva a la última, no a un error.
    assert "Página 2 de 2" in equipo.get(url, {"pagina": 99}).content.decode()

    hallada = equipo.get(url, {"q": f"  {buscar.lower()} "}).content.decode()
    assert renglones(hallada) == 1 and buscar in hallada
    assert "Nada coincide con" in equipo.get(url, {"q": "zzz"}).content.decode()


def test_las_paginas_conservan_la_busqueda(equipo):
    llenar(60)
    html = equipo.get(reverse("listar_mascotas"), {"q": "mascota & co"}).content.decode()
    assert "Nada coincide" in html
    html = equipo.get(reverse("listar_mascotas"), {"q": "mascota"}).content.decode()
    assert "?pagina=2&amp;q=mascota" in html


def datos_de_registro(placa, **cambios):
    datos = {
        "propietario-nombre": "Ana López",
        "propietario-email": "Ana@Example.com",
        "propietario-telefono": "55 1234 5678",
        "propietario-recibir_avisos": "on",
        "mascota-placa_qr": str(placa.id),
        "mascota-nombre": "Toby",
        "mascota-tipo": "Perro",
    }
    return {**datos, **cambios}


def test_registrar_una_mascota_asigna_su_placa(equipo):
    placa = PlacaQR.objects.create(tipo_mascota="Perro")
    url = reverse("registrar_mascota")
    assert equipo.get(url).status_code == 200

    respuesta = equipo.post(url, datos_de_registro(placa))
    mascota = Mascota.objects.select_related("propietario", "placa_qr").get()
    assert respuesta.url == reverse("detalles_mascota", args=[mascota.id])
    assert mascota.propietario.email == "ana@example.com"
    assert mascota.propietario.telefono == "5512345678"
    assert mascota.placa_qr.estado == "Asignada"


def test_registrar_reutiliza_al_propietario_que_ya_existe(equipo):
    ana = Propietario.objects.create(nombre="Ana", email="ana@example.com", telefono="5512345678")
    placa = PlacaQR.objects.create(tipo_mascota="Perro")
    equipo.post(reverse("registrar_mascota"), datos_de_registro(placa))
    assert Propietario.objects.count() == 1
    ana.refresh_from_db()
    assert ana.nombre == "Ana López" and ana.mascotas.count() == 1


def test_registrar_avisa_si_telefono_y_correo_son_de_personas_distintas(equipo):
    Propietario.objects.create(nombre="Ana", email="ana@example.com", telefono="5500000001")
    Propietario.objects.create(nombre="Luis", email="luis@example.com", telefono="5512345678")
    placa = PlacaQR.objects.create(tipo_mascota="Perro")
    html = equipo.post(reverse("registrar_mascota"), datos_de_registro(placa)).content.decode()
    assert "pertenece a otro propietario registrado" in html
    assert not Mascota.objects.exists()


@pytest.fixture
def toby():
    ana = Propietario.objects.create(nombre="Ana López", email="ana@example.com", telefono="5512345678")
    placa = PlacaQR.objects.create(tipo_mascota="Perro", estado="Asignada")
    return Mascota.objects.create(propietario=ana, placa_qr=placa, nombre="Toby", tipo="Perro")


def test_editar_mascota_y_propietario_juntos(equipo, toby):
    url = reverse("editar_mascota", args=[toby.id])
    html = equipo.get(url).content.decode()
    campos = re.findall(r'<(?:input|select|textarea)[^>]*\bname="([^"]+)"', html)
    campos = [campo for campo in campos if campo != "csrfmiddlewaretoken"]
    assert len(campos) == len(set(campos)), "dos campos con el mismo nombre se pisan al guardar"

    respuesta = equipo.post(
        url,
        {
            "propietario-nombre": "Ana López",
            "propietario-email": "ana@example.com",
            "propietario-telefono": "5599999999",
            "mascota-nombre": "Tobías",
            "mascota-tipo": "Perro",
            "mascota-color": "Café",
        },
    )
    assert respuesta.status_code == 302
    toby.refresh_from_db()
    assert (toby.nombre, toby.color) == ("Tobías", "Café")
    assert (toby.propietario.nombre, toby.propietario.telefono) == ("Ana López", "5599999999")


def test_editar_una_mascota_sin_propietario_le_asigna_uno(equipo):
    # Solo pasa si se dio de alta desde el admin de Django.
    sin_familia = Mascota.objects.create(nombre="Nube", tipo="Gato")
    datos = {
        "propietario-nombre": "Eva Ruiz",
        "propietario-email": "eva@example.com",
        "propietario-telefono": "5512345678",
        "mascota-nombre": "Nube",
        "mascota-tipo": "Gato",
    }
    equipo.post(reverse("editar_mascota", args=[sin_familia.id]), datos)
    sin_familia.refresh_from_db()
    assert sin_familia.propietario.nombre == "Eva Ruiz"


def test_editar_no_permite_tomar_los_datos_de_otra_persona(equipo, toby):
    Propietario.objects.create(nombre="Luis", email="luis@example.com", telefono="5500000002")
    ajenos = {"nombre": "Ana López", "email": "luis@example.com", "telefono": "5500000002"}
    juntos = {f"propietario-{campo}": valor for campo, valor in ajenos.items()}
    for url, datos in (
        (
            reverse("editar_mascota", args=[toby.id]),
            {**juntos, "mascota-nombre": "Toby", "mascota-tipo": "Perro"},
        ),
        (reverse("editar_propietario", args=[toby.propietario_id]), ajenos),
    ):
        html = equipo.post(url, datos).content.decode()
        assert "Este correo pertenece a otro propietario." in html
        assert "Este teléfono pertenece a otro propietario." in html


def test_editar_propietario(equipo, toby):
    url = reverse("editar_propietario", args=[toby.propietario_id])
    assert equipo.get(url).status_code == 200
    respuesta = equipo.post(
        url, {"nombre": "Ana Pérez", "email": "ana@example.com", "telefono": "5512345678", "mostrar_contacto_publico": "on"}
    )
    assert respuesta.url == reverse("listar_propietarios")
    toby.propietario.refresh_from_db()
    assert toby.propietario.nombre == "Ana Pérez" and toby.propietario.mostrar_contacto_publico


def test_borrar_a_una_mascota_libera_su_placa(equipo, toby):
    placa = toby.placa_qr
    assert equipo.post(reverse("borrar_mascota", args=[toby.id])).url == reverse("listar_mascotas")
    placa.refresh_from_db()
    assert placa.estado == "Disponible" and not Mascota.objects.exists()


def test_borrar_propietario(equipo, toby):
    equipo.post(reverse("eliminar_propietario", args=[toby.propietario_id]))
    assert not Propietario.objects.exists() and not Mascota.objects.exists()


def test_generar_ver_e_imprimir_placas(equipo):
    url = reverse("generar_placas_qr")
    assert equipo.get(url).status_code == 200
    assert equipo.post(url, {"tipo_mascota": "Gato", "cantidad": 3}).url == reverse("listar_placas_qr")
    placa = PlacaQR.objects.first()
    assert PlacaQR.objects.filter(tipo_mascota="Gato", estado="Disponible").count() == 3

    for ruta in ("ver_qr_placa", "descargar_qr_placa"):
        respuesta = equipo.get(reverse(ruta, args=[placa.id]))
        assert respuesta["Content-Type"] == "image/png" and respuesta.content.startswith(b"\x89PNG")
    assert f'filename="{placa.codigo}.png"' in respuesta["Content-Disposition"]
    assert equipo.get(reverse("imprimir_placas_qr")).content.decode().count('class="placa"') == 3

    libres = equipo.get(reverse("placas_disponibles"), {"tipo": "Gato"}).json()["placas"]
    assert len(libres) == 3
    assert equipo.get(reverse("placas_disponibles"), {"tipo": "Pez"}).json() == {"placas": []}


def test_paginas_sueltas(equipo, client, toby):
    assert equipo.get(reverse("servicios")).status_code == 200
    # La placa lleva al perfil, y el código que muestra el perfil es el de la placa.
    respuesta = client.get(reverse("detalle_placa_qr", args=[toby.placa_qr_id]))
    assert respuesta.url == reverse("detalles_mascota", args=[toby.id])
    assert client.get(respuesta.url).status_code == 200
