from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from empresa import validacion as v
from empresa.forms import (
    ActualizarReporteMascotaForm,
    MascotaActualizarForm,
    PropietarioForm,
    ReporteMascotaEncontradaForm,
)
from empresa.models import Mascota, MensajeContacto, PlacaQR, Producto, Propietario, Vacuna

CELULAR = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36"


@pytest.fixture
def mascota(db):
    propietario = Propietario.objects.create(
        nombre="Ana López", email="ana@example.com", telefono="5512345678"
    )
    placa = PlacaQR.objects.create(tipo_mascota="Gato", estado="Asignada")
    return Mascota.objects.create(propietario=propietario, placa_qr=placa, nombre="Michi", tipo="Gato")


@pytest.fixture
def admin_client(client, db):
    User.objects.create_user("equipo", password="clave-segura-123")
    client.login(username="equipo", password="clave-segura-123")
    return client


# --------------------------------------------------------------------------
# Páginas públicas
# --------------------------------------------------------------------------
@pytest.mark.django_db
@pytest.mark.parametrize("nombre", ["consejos", "manual", "tienda", "contacto"])
def test_paginas_publicas_abren_sin_sesion(client, nombre):
    assert client.get(reverse(nombre)).status_code == 200


@pytest.mark.django_db
def test_manual_muestra_seccion_del_equipo_solo_con_sesion(client):
    respuesta = client.get(reverse("manual"))
    assert 'id="equipo"' not in respuesta.content.decode()

    User.objects.create_user("equipo", password="clave-segura-123")
    client.login(username="equipo", password="clave-segura-123")
    respuesta = client.get(reverse("manual"))
    assert 'id="equipo"' in respuesta.content.decode()


@pytest.mark.django_db
def test_tienda_muestra_solo_productos_visibles(client):
    assert Producto.objects.count() == 6  # productos de ejemplo de la migración
    oculto = Producto.objects.get(nombre="Placa de repuesto")
    oculto.activo = False
    oculto.save()

    html = client.get(reverse("tienda")).content.decode()
    assert "Placa QR redonda de latón" in html
    assert "Placa de repuesto" not in html
    assert 'id="productos-datos"' in html


@pytest.mark.django_db
def test_consejos_tienen_fuentes(client):
    html = client.get(reverse("consejos")).content.decode()
    assert "aspca.org" in html
    assert "cevece.edomex.gob.mx" in html


# --------------------------------------------------------------------------
# Contacto
# --------------------------------------------------------------------------
@pytest.mark.django_db
def test_contacto_guarda_y_avisa_al_equipo(client, settings):
    settings.ALERTAS_EMAIL = ["equipo@example.com"]
    respuesta = client.post(
        reverse("contacto"),
        {"nombre": "Luis Pérez", "correo": "LUIS@Example.com", "telefono": "", "mensaje": "¿Tienen placas para conejo?"},
    )
    assert respuesta.status_code == 302
    mensaje = MensajeContacto.objects.get()
    assert mensaje.correo == "luis@example.com"
    assert [m.to[0] for m in mail.outbox] == ["equipo@example.com"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "datos, campo",
    [
        ({"nombre": "Luis", "correo": "no-es-correo", "mensaje": "Hola, una duda sobre placas"}, "correo"),
        ({"nombre": "Luis", "correo": "luis@example.com", "mensaje": "Hola"}, "mensaje"),
        ({"nombre": "L1u1s", "correo": "luis@example.com", "mensaje": "Hola, una duda sobre placas"}, "nombre"),
        ({"nombre": "Luis", "correo": "luis@example.com", "telefono": "123", "mensaje": "Hola, una duda sobre placas"}, "telefono"),
        ({"nombre": "Luis", "correo": "luis@example.com", "mensaje": "Hola, una duda sobre placas", "sitio_web": "spam.com"}, "sitio_web"),
    ],
)
def test_contacto_rechaza_datos_invalidos(client, datos, campo):
    respuesta = client.post(reverse("contacto"), datos)
    assert respuesta.status_code == 200
    assert campo in respuesta.context["form"].errors
    assert not MensajeContacto.objects.exists()


# --------------------------------------------------------------------------
# Modo extraviada
# --------------------------------------------------------------------------
@pytest.mark.django_db
def test_paginas_del_equipo_requieren_sesion(client, mascota):
    for nombre in ("ficha_medica", "estado_extravio"):
        respuesta = client.get(reverse(nombre, args=[mascota.id]))
        assert respuesta.status_code == 302
        assert "/accounts/login/" in respuesta["Location"]


@pytest.mark.django_db
def test_marcar_extraviada_cambia_el_perfil_publico(admin_client, client, mascota):
    admin_client.post(
        reverse("estado_extravio", args=[mascota.id]),
        {"accion": "perdida", "mensaje_extravio": "Se perdió cerca del mercado."},
    )
    mascota.refresh_from_db()
    assert mascota.extraviada
    assert mascota.extraviada_desde is not None

    admin_client.logout()
    html = client.get(reverse("detalles_mascota", args=[mascota.id])).content.decode()
    assert "¡Se busca a Michi!" in html
    assert "Se perdió cerca del mercado." in html
    assert "aviso-extraviada" in html


@pytest.mark.django_db
def test_actualizar_mensaje_conserva_la_fecha_de_extravio(admin_client, mascota):
    url = reverse("estado_extravio", args=[mascota.id])
    admin_client.post(url, {"accion": "perdida", "mensaje_extravio": "Primero"})
    mascota.refresh_from_db()
    desde = mascota.extraviada_desde
    admin_client.post(url, {"accion": "perdida", "mensaje_extravio": "Segundo"})
    mascota.refresh_from_db()
    assert mascota.extraviada_desde == desde
    assert mascota.mensaje_extravio == "Segundo"


@pytest.mark.django_db
def test_ya_aparecio_quita_el_aviso(admin_client, client, mascota):
    mascota.extraviada = True
    mascota.extraviada_desde = timezone.now()
    mascota.mensaje_extravio = "x"
    mascota.save()

    admin_client.post(reverse("estado_extravio", args=[mascota.id]), {"accion": "encontrada"})
    mascota.refresh_from_db()
    assert not mascota.extraviada
    assert mascota.extraviada_desde is None
    assert mascota.mensaje_extravio == ""


@pytest.mark.django_db
def test_escaneo_de_mascota_extraviada_es_urgente(client, mascota):
    mascota.extraviada = True
    mascota.save()
    client.get(reverse("detalles_mascota", args=[mascota.id]), HTTP_USER_AGENT=CELULAR)
    assert mail.outbox[0].subject.startswith("URGENTE:")


# --------------------------------------------------------------------------
# Ficha médica
# --------------------------------------------------------------------------
def _datos_ficha(**extra):
    datos = {
        "esterilizada": "Sí",
        "alergias": "Pollo",
        "medicamentos": "",
        "estado_salud": "",
        "veterinario_nombre": "Clínica San José",
        "veterinario_telefono": "55 8765 4321",
        "vacunas-TOTAL_FORMS": "1",
        "vacunas-INITIAL_FORMS": "0",
        "vacunas-MIN_NUM_FORMS": "0",
        "vacunas-MAX_NUM_FORMS": "30",
        "vacunas-0-nombre": "Antirrábica",
        "vacunas-0-fecha_aplicacion": "2026-03-10",
        "vacunas-0-proxima_dosis": "2027-03-10",
    }
    datos.update(extra)
    return datos


@pytest.mark.django_db
def test_ficha_medica_se_guarda_y_aparece_en_el_perfil(admin_client, client, mascota):
    respuesta = admin_client.post(reverse("ficha_medica", args=[mascota.id]), _datos_ficha())
    assert respuesta.status_code == 302
    mascota.refresh_from_db()
    assert mascota.alergias == "Pollo"
    assert mascota.veterinario_telefono == "5587654321"
    assert Vacuna.objects.filter(mascota=mascota, nombre="Antirrábica").exists()

    admin_client.logout()
    html = client.get(reverse("detalles_mascota", args=[mascota.id])).content.decode()
    assert "Ficha médica" in html
    assert "Pollo" in html
    assert "Antirrábica, aplicada el 10/03/2026" in html
    assert 'href="tel:5587654321"' in html


@pytest.mark.django_db
@pytest.mark.parametrize(
    "extra, error",
    [
        ({"vacunas-0-proxima_dosis": "2026-01-01"}, "La próxima dosis debe ser después"),
        ({"vacunas-0-fecha_aplicacion": (timezone.localdate() + timedelta(days=3)).isoformat()}, "no puede ser posterior a hoy"),
        ({"veterinario_nombre": ""}, "Escribe el nombre del veterinario"),
        ({"veterinario_telefono": "12345"}, "10 dígitos"),
    ],
)
def test_ficha_medica_rechaza_datos_invalidos(admin_client, mascota, extra, error):
    respuesta = admin_client.post(reverse("ficha_medica", args=[mascota.id]), _datos_ficha(**extra))
    assert respuesta.status_code == 200
    assert error in respuesta.content.decode()
    assert not Vacuna.objects.exists()


@pytest.mark.django_db
def test_perfil_sin_ficha_no_muestra_la_seccion(client, mascota):
    html = client.get(reverse("detalles_mascota", args=[mascota.id])).content.decode()
    assert "Ficha médica</h2>" not in html


# --------------------------------------------------------------------------
# Reglas de validación
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "escrito, esperado",
    [
        ("55 1234 5678", "5512345678"),
        ("+52 (55) 1234-5678", "5512345678"),
        ("521 55 1234 5678", "5512345678"),
        ("+1 415 555 0100", "14155550100"),
    ],
)
def test_telefono_se_normaliza(escrito, esperado):
    assert v.telefono(escrito) == esperado


@pytest.mark.parametrize("escrito", ["1234", "0000000000", "55-12a4-5678", "1" * 16])
def test_telefono_invalido(escrito):
    with pytest.raises(Exception):
        v.telefono(escrito)


@pytest.mark.django_db
def test_propietario_rechaza_nombre_con_numeros_y_telefono_falso():
    form = PropietarioForm(data={"nombre": "Ana 2", "email": "ana@example.com", "telefono": "1111111111"})
    assert not form.is_valid()
    assert "nombre" in form.errors
    assert "telefono" in form.errors


@pytest.mark.django_db
def test_mascota_rechaza_fecha_futura_y_nombre_con_simbolos():
    form = MascotaActualizarForm(
        data={
            "nombre": "Michi<script>",
            "tipo": "Gato",
            "fecha_nacimiento": (timezone.localdate() + timedelta(days=1)).isoformat(),
        }
    )
    assert not form.is_valid()
    assert "nombre" in form.errors
    assert "fecha_nacimiento" in form.errors


@pytest.mark.django_db
def test_mascota_exige_tipo_y_acepta_nombre_con_numero():
    form = MascotaActualizarForm(data={"nombre": "R2", "tipo": ""})
    assert not form.is_valid()
    assert "tipo" in form.errors
    assert "nombre" not in form.errors


@pytest.mark.django_db
def test_reporte_exige_mensaje_util_y_coordenadas_validas():
    form = ReporteMascotaEncontradaForm(data={"mensaje": "hola", "latitud": "200", "longitud": "10"})
    assert not form.is_valid()
    assert "mensaje" in form.errors
    assert "latitud" in form.errors


@pytest.mark.django_db
def test_cerrar_reporte_exige_resultado_y_explicacion():
    form = ActualizarReporteMascotaForm(
        data={"estado_reporte": "Resuelto", "resultado_reporte": "Sin definir", "observaciones_cierre": ""}
    )
    assert not form.is_valid()
    assert "resultado_reporte" in form.errors
    assert "observaciones_cierre" in form.errors


@pytest.mark.django_db
def test_formularios_llevan_reglas_para_el_navegador(client):
    html = client.get(reverse("contacto")).content.decode()
    assert 'type="tel"' in html
    assert 'minlength="10"' in html
    assert "data-patron-mensaje" in html
    assert "/static/empresa/js/validacion" in html


@pytest.mark.django_db
def test_pagina_del_proyecto_explica_que_es_sin_fines_de_lucro(client):
    html = client.get(reverse("proyecto")).content.decode()
    assert "sin fines de lucro" in html
    assert "asociación de protección animal" in html
    assert "doi.org/10.3390/ani2020301" in html


@pytest.mark.django_db
def test_inicio_tiene_la_historia_de_max_y_aclara_que_es_sin_fines_de_lucro(client):
    html = client.get(reverse("inicio")).content.decode()
    assert "la historia de Max" in html
    assert html.count("empresa/img/max_") == 6
    assert "sin fines de lucro" in html
    assert reverse("proyecto") in html
