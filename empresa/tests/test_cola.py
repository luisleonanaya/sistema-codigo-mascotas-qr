"""La cola de avisos: nada se pierde si falla un proveedor o se reinicia el servidor."""

import io
import smtplib
import threading
import time
from datetime import timedelta
from http.client import InvalidURL
from unittest import mock
from urllib.error import HTTPError, URLError

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from empresa import avisos, cola
from empresa.models import Aviso, Mascota, PlacaQR, Propietario, ReporteMascotaEncontrada

CELULAR = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36"


def crear_mascota():
    propietario = Propietario.objects.create(
        nombre="Ana López", email="ana@example.com", telefono="55 1234 5678"
    )
    placa = PlacaQR.objects.create(tipo_mascota="Perro", estado="Asignada")
    return Mascota.objects.create(propietario=propietario, placa_qr=placa, nombre="Toby", tipo="Perro")


@pytest.fixture
def mascota(db):
    return crear_mascota()


@pytest.fixture
def equipo(settings):
    settings.ALERTAS_EMAIL = ["equipo@example.com"]


@pytest.fixture
def telegram(settings, monkeypatch):
    settings.TELEGRAM_BOT_TOKEN = "123:abc"
    settings.TELEGRAM_CHAT_ID = "equipo"
    mensajes = []
    monkeypatch.setattr(cola, "_enviar_telegram", lambda texto, chat_id: mensajes.append(texto))
    return mensajes


def reportar(client, mascota):
    return client.post(
        reverse("reportar_mascota_encontrada", args=[mascota.id]),
        data={"nombre_reportante": "Pedro", "telefono_reportante": "5587654321", "mensaje": "La tengo conmigo, está bien."},
        HTTP_USER_AGENT=CELULAR,
    )


def correo_suelto(direccion="ana@example.com", **datos):
    return Aviso.objects.create(
        canal="correo", destino="familia", direccion=direccion, asunto="Prueba", cuerpo="Hola", **datos
    )


# --------------------------------------------------------------------------
# El reporte y sus avisos
# --------------------------------------------------------------------------
@pytest.mark.django_db
def test_el_reporte_y_sus_avisos_se_guardan_juntos(client, mascota):
    client.raise_request_exception = False
    with mock.patch("empresa.views.avisar_reporte", side_effect=RuntimeError("falla")):
        assert reportar(client, mascota).status_code == 500
    assert not ReporteMascotaEncontrada.objects.exists()


@pytest.mark.django_db
def test_al_enviar_se_borra_el_texto_y_queda_el_registro(client, mascota, equipo, telegram):
    assert reportar(client, mascota).status_code == 200
    reporte = ReporteMascotaEncontrada.objects.get()
    assert [(a.destino, a.canal, a.estado, a.cuerpo) for a in reporte.avisos.all()] == [
        ("familia", "correo", "enviado", ""),
        ("equipo", "correo", "enviado", ""),
        ("equipo", "telegram", "enviado", ""),
    ]
    assert len(mail.outbox) == 2 and len(telegram) == 1
    # El aviso dice cuándo fue, porque podría salir más tarde.
    assert timezone.localtime(reporte.fecha_reporte).strftime("%d/%m/%Y a las %H:%M") in mail.outbox[0].body


@pytest.mark.django_db
def test_si_el_correo_falla_el_aviso_espera_y_sale_despues(client, mascota, equipo, telegram):
    with mock.patch("empresa.cola.send_mail", side_effect=OSError("sin red")):
        assert reportar(client, mascota).status_code == 200

    pendientes = Aviso.objects.filter(estado="pendiente")
    assert [a.canal for a in pendientes] == ["correo", "correo"]
    assert "no está respondiendo" in pendientes[0].error
    assert "La tengo conmigo" in pendientes[0].cuerpo
    # Que falle el correo no detiene a Telegram.
    assert len(telegram) == 1

    cola.quitar_pausas()  # como si ya hubiera pasado la pausa
    assert cola.enviar_pendientes("correo") == 2
    assert [m.to[0] for m in mail.outbox] == ["ana@example.com", "equipo@example.com"]
    assert not Aviso.objects.exclude(estado="enviado").exists()


# --------------------------------------------------------------------------
# Reintentos
# --------------------------------------------------------------------------
@pytest.mark.django_db
def test_sin_cuenta_de_correo_el_aviso_espera_y_no_se_da_por_enviado(client, mascota, settings, capsys):
    real = settings.EMAIL_BACKEND
    settings.EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
    reportar(client, mascota)
    aviso = Aviso.objects.get()
    assert aviso.estado == "pendiente" and aviso.intentos == 0
    assert aviso.error == "Falta configurar la cuenta de correo en el servidor."
    assert "5587654321" not in capsys.readouterr().out  # el teléfono no queda en el registro

    # Al configurar la cuenta sale lo que estaba esperando.
    settings.EMAIL_BACKEND = real
    cola.quitar_pausas()
    assert cola.enviar_pendientes("correo") == 1
    assert mail.outbox[0].to == ["ana@example.com"]


@pytest.mark.django_db
def test_en_desarrollo_el_correo_sale_por_consola(client, mascota, settings, capsys):
    settings.DEBUG = True
    settings.EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
    reportar(client, mascota)
    assert Aviso.objects.get().estado == "enviado"
    assert "ana@example.com" in capsys.readouterr().out


@pytest.mark.django_db
def test_un_canal_caido_descansa_y_la_pausa_crece():
    for _ in range(3):
        correo_suelto()
    with mock.patch("empresa.cola.send_mail", side_effect=OSError("sin red")) as envio:
        pausas = []
        for _ in range(9):
            assert cola.enviar_pendientes("correo") == 0
            assert cola.enviar_pendientes("correo") == 0  # en pausa: no insiste
            pausas.append(cola._pausas["correo"][1])
            hasta, espera = cola._pausas["correo"]
            cola._pausas["correo"] = (0, espera)
    assert pausas == [5, 10, 20, 40, 80, 160, 300, 300, 300]
    assert envio.call_count == 9
    # La caída del proveedor no gasta los intentos de cada aviso.
    assert set(Aviso.objects.values_list("intentos", "estado")) == {(0, "pendiente")}


@pytest.mark.django_db
def test_una_direccion_rechazada_no_detiene_a_las_demas():
    malo, bueno = correo_suelto("mala@example.com"), correo_suelto("buena@example.com")

    def envio(asunto, cuerpo, remitente, destinatarios):
        if destinatarios == ["mala@example.com"]:
            raise smtplib.SMTPRecipientsRefused({"mala@example.com": (550, b"no existe")})

    with mock.patch("empresa.cola.send_mail", side_effect=envio):
        assert cola.enviar_pendientes("correo") == 1
        bueno.refresh_from_db()
        assert bueno.estado == "enviado"

        esperas = []
        while True:
            malo.refresh_from_db()
            if malo.estado != "pendiente":
                break
            esperas.append(round((malo.proximo_intento - timezone.now()).total_seconds() / 60))
            Aviso.objects.filter(pk=malo.pk).update(proximo_intento=timezone.now())
            cola.enviar_pendientes("correo")

    assert esperas == [1, 5, 15, 60, 180, 360, 720]  # minutos
    assert (malo.estado, malo.intentos, malo.cuerpo) == ("fallido", 8, "")
    assert malo.error == "El correo rechazó la dirección."


@pytest.mark.parametrize(
    "canal, error, todo_el_canal, texto",
    [
        ("correo", TimeoutError("timed out"), True, "no está respondiendo"),
        ("correo", smtplib.SMTPServerDisconnected("cerrado"), True, "no está respondiendo"),
        ("correo", smtplib.SMTPAuthenticationError(535, b"mal"), True, "contraseña"),
        ("correo", smtplib.SMTPDataError(451, b"luego"), True, "no está respondiendo"),
        ("correo", smtplib.SMTPDataError(554, b"spam"), False, "no aceptó el mensaje (554)"),
        ("correo", ValueError("salto de línea"), False, "No se pudo armar"),
        ("telegram", URLError("sin red"), True, "no está respondiendo"),
        ("telegram", HTTPError("u", 500, "x", {}, None), True, "no está respondiendo"),
        ("telegram", HTTPError("u", 401, "x", {}, None), True, "token"),
        ("telegram", HTTPError("u", 404, "x", {}, None), True, "token"),
        ("telegram", HTTPError("u", 403, "x", {}, None), False, "ese grupo (403)"),
        ("telegram", InvalidURL("/bot123:secreto"), True, "no está respondiendo"),
        ("telegram", KeyError("x"), False, "No se pudo armar"),
    ],
)
def test_clasifica_cada_falla(canal, error, todo_el_canal, texto):
    es_del_canal, explicacion, _ = cola._clasificar(canal, error)
    assert es_del_canal == todo_el_canal
    assert texto in explicacion
    assert "secreto" not in explicacion


@pytest.mark.parametrize("cuerpo, espera", [(b'{"parameters": {"retry_after": 17}}', 17), (b"", 30)])
def test_telegram_dice_cuanto_esperar(cuerpo, espera):
    error = HTTPError("u", 429, "x", {}, io.BytesIO(cuerpo))
    assert cola._clasificar("telegram", error)[2] == espera


@pytest.mark.django_db
def test_un_aviso_de_hace_dos_dias_ya_no_se_envia():
    viejo = correo_suelto(creado=timezone.now() - timedelta(hours=49))
    assert cola.enviar_pendientes("correo") == 0
    viejo.refresh_from_db()
    assert (viejo.estado, viejo.cuerpo) == ("fallido", "")
    assert "48 horas" in viejo.error


@pytest.mark.django_db
def test_el_registro_se_limpia_a_los_90_dias():
    hace_mucho = timezone.now() - timedelta(days=91)
    correo_suelto(estado="enviado", creado=hace_mucho)
    reciente = correo_suelto(estado="enviado")
    pendiente = correo_suelto(creado=hace_mucho)
    cola.limpiar_registro()
    assert list(Aviso.objects.values_list("pk", flat=True)) == [reciente.pk, pendiente.pk]


# --------------------------------------------------------------------------
# Varios procesos a la vez
# --------------------------------------------------------------------------
def en_paralelo(funcion, veces):
    """Corre la función en varios hilos, cada uno con su propia conexión."""
    salida, listos = [], threading.Barrier(veces)

    def trabajo():
        try:
            listos.wait(5)
            salida.append(funcion())
        finally:
            connection.close()

    hilos = [threading.Thread(target=trabajo) for _ in range(veces)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(20)
    return salida


@pytest.mark.django_db(transaction=True)
def test_dos_procesos_no_envian_el_mismo_aviso():
    for k in range(30):
        correo_suelto(f"persona{k}@example.com")
    enviados = []

    def envio(asunto, cuerpo, remitente, destinatarios):
        time.sleep(0.01)
        enviados.append(destinatarios[0])

    with mock.patch("empresa.cola.send_mail", side_effect=envio):
        repartidos = en_paralelo(lambda: cola.enviar_pendientes("correo"), 2)

    assert sum(repartidos) == 30 and min(repartidos) > 0
    assert len(enviados) == len(set(enviados)) == 30


@pytest.mark.django_db(transaction=True)
def test_visitas_simultaneas_generan_un_solo_aviso():
    mascota = crear_mascota()

    def visita():
        # Cada proceso leyó a la mascota antes de que alguno anotara el aviso.
        return avisos._toca_avisar(Mascota.objects.get(pk=mascota.pk), "visita", 30)

    assert sorted(en_paralelo(visita, 6)) == [False] * 5 + [True]


@pytest.mark.django_db
def test_el_limite_vence_y_es_mas_corto_si_esta_extraviada(client, mascota):
    url = reverse("detalles_mascota", args=[mascota.id])
    client.get(url, HTTP_USER_AGENT=CELULAR)
    hace_seis = timezone.now() - timedelta(minutes=6)
    Mascota.objects.filter(pk=mascota.pk).update(ultimo_aviso_visita=hace_seis)
    client.get(url, HTTP_USER_AGENT=CELULAR)
    assert len(mail.outbox) == 1

    Mascota.objects.filter(pk=mascota.pk).update(extraviada=True)
    client.get(url, HTTP_USER_AGENT=CELULAR)
    client.get(url, HTTP_USER_AGENT=CELULAR)
    assert len(mail.outbox) == 2
    assert mail.outbox[1].subject.startswith("URGENTE")


@pytest.mark.django_db
def test_familia_y_equipo_con_el_mismo_correo_reciben_uno(client, mascota, settings):
    settings.ALERTAS_EMAIL = ["ana@example.com"]
    client.get(reverse("detalles_mascota", args=[mascota.id]), HTTP_USER_AGENT=CELULAR)
    assert [m.to[0] for m in mail.outbox] == ["ana@example.com"]


# --------------------------------------------------------------------------
# Reinicios del servidor
# --------------------------------------------------------------------------
def esperar_a(condicion, segundos=5):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    return False


@pytest.mark.django_db(transaction=True)
def test_al_arrancar_salen_los_pendientes():
    correo_suelto()
    apartado = correo_suelto("otra@example.com", proximo_intento=timezone.now() + timedelta(seconds=120))
    mensajero = cola.Mensajero("correo")
    mensajero.iniciar()
    try:
        assert esperar_a(lambda: len(mail.outbox) == 1)
        # Uno que se quedó a medias por un apagón espera a que venza su reserva.
        Aviso.objects.filter(pk=apartado.pk).update(proximo_intento=timezone.now())
        mensajero.despertar()
        assert esperar_a(lambda: len(mail.outbox) == 2)
    finally:
        mensajero.pedir_alto()
        mensajero.esperar(5)
    assert not mensajero._hilo.is_alive()


@pytest.mark.django_db(transaction=True)
def test_al_apagar_termina_el_envio_en_curso_y_guarda_los_demas(settings, client, equipo):
    settings.AVISOS_EN_SEGUNDO_PLANO = True
    mascota = crear_mascota()
    empezo, soltar, termino = threading.Event(), threading.Event(), threading.Event()

    def envio(*args):
        empezo.set()
        soltar.wait(5)
        termino.set()

    try:
        with mock.patch("empresa.cola.send_mail", side_effect=envio):
            assert reportar(client, mascota).status_code == 200
            assert empezo.wait(5)
            assert not termino.is_set()  # la página contestó con el correo a medias
            threading.Timer(0.2, soltar.set).start()
            cola.detener()
            assert termino.is_set()
        assert sorted(Aviso.objects.values_list("estado", flat=True)) == ["enviado", "pendiente"]
        # Al volver a arrancar sale lo que faltaba, y nada se repite.
        cola.iniciar()
        assert esperar_a(lambda: len(mail.outbox) == 1)
        assert Aviso.objects.filter(estado="enviado").count() == 2
    finally:
        cola.detener()


@pytest.mark.django_db(transaction=True)
def test_si_la_base_falla_el_hilo_sigue_vivo(monkeypatch, caplog):
    monkeypatch.setattr(cola, "REVISION", 0.02)
    correo_suelto()
    original, fallas = cola.enviar_pendientes, []

    def intermitente(canal, seguir):
        if len(fallas) < 2:
            fallas.append(1)
            raise RuntimeError("la base no responde")
        return original(canal, seguir)

    monkeypatch.setattr(cola, "enviar_pendientes", intermitente)
    mensajero = cola.Mensajero("correo")
    mensajero.iniciar()
    try:
        assert esperar_a(lambda: len(mail.outbox) == 1)
    finally:
        mensajero.pedir_alto()
        mensajero.esperar(5)
    assert "Falló la revisión" in caplog.text


def test_gunicorn_inicia_y_detiene_la_cola():
    import runpy
    from pathlib import Path

    ganchos = runpy.run_path(str(Path(__file__).resolve().parents[2] / "gunicorn.conf.py"))
    with mock.patch.object(cola, "iniciar") as iniciar, mock.patch.object(cola, "detener") as detener:
        ganchos["post_worker_init"](None)
        ganchos["worker_exit"](None, None)
    iniciar.assert_called_once_with()
    detener.assert_called_once_with()


# --------------------------------------------------------------------------
# Lo que ve el equipo
# --------------------------------------------------------------------------
@pytest.mark.django_db
def test_el_equipo_ve_que_paso_con_cada_aviso(client, mascota, equipo, telegram):
    with mock.patch("empresa.cola.send_mail", side_effect=smtplib.SMTPAuthenticationError(535, b"mal")):
        reportar(client, mascota)
    client.force_login(User.objects.create_user("equipo", password="x"))
    reporte = ReporteMascotaEncontrada.objects.get()

    html = client.get(reverse("detalle_reporte_mascota", args=[reporte.id])).content.decode()
    assert "Familia, por correo:" in html and "pendiente. El correo rechazó la cuenta" in html
    assert "Equipo, por Telegram:" in html and "salió el" in html

    # Unos minutos son la espera normal; después, el panel lo dice.
    panel = reverse("admin_panel")
    assert "Hay avisos sin entregar" not in client.get(panel).content.decode()
    Aviso.objects.filter(estado="pendiente").update(creado=timezone.now() - timedelta(minutes=10))
    html = client.get(panel).content.decode()
    assert "Pendientes: 2" in html and "Causa: El correo rechazó la cuenta o la contraseña." in html


@pytest.mark.django_db
def test_el_registro_en_el_admin_es_solo_de_consulta(admin_client, mascota):
    aviso = correo_suelto(mascota=mascota)
    assert admin_client.get(reverse("admin:empresa_aviso_changelist")).status_code == 200
    assert admin_client.get(reverse("admin:empresa_aviso_change", args=[aviso.pk])).status_code == 200
    assert admin_client.get(reverse("admin:empresa_aviso_add")).status_code == 403
