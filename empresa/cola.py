"""Cola de avisos: envía lo que está guardado en la base y reintenta lo que falla.

Cada aviso se guarda en la tabla Aviso junto con el reporte o el escaneo que
le da origen (ver avisos.py). Aquí se toma, se envía y se anota el resultado:

- Si el proveedor no responde, ese canal descansa unos segundos y se vuelve a
  intentar. La pausa crece hasta 5 minutos y los avisos esperan en la base.
- Si el proveedor rechaza un aviso en particular (una dirección que no
  existe, por ejemplo), solo ese se reintenta más tarde, hasta ocho veces.
- Si el servidor se reinicia, los pendientes siguen en la base y salen al volver.

Hay un hilo por canal en cada proceso del servidor (los inicia
gunicorn.conf.py). Dos procesos nunca toman el mismo aviso: la base se lo da
a uno solo. Si el servidor se apaga de golpe a media entrega, ese aviso se
repite: es preferible que llegue dos veces a que no llegue.
"""

import json
import logging
import smtplib
import threading
import time
from datetime import timedelta
from http.client import HTTPException
from urllib import request as urlrequest

from django.conf import settings
from django.core.mail import send_mail
from django.db import close_old_connections, connection, transaction
from django.utils import timezone

from .models import Aviso

logger = logging.getLogger(__name__)

CANALES = ("correo", "telegram")

# Segundos.
REVISION = 5  # cada cuánto se revisa la cola si nadie avisa que hay algo nuevo
RESERVA = 120  # cuánto queda apartado un aviso mientras se envía
PAUSA_INICIAL = 5
PAUSA_MAXIMA = 300
ESPERAS = (60, 300, 900, 3600, 10800, 21600, 43200)  # entre intentos de un mismo aviso

VIGENCIA = timedelta(hours=48)  # después ya no sirve entregarlo
CONSERVAR = timedelta(days=90)  # registro de los que ya terminaron


def encolar(avisos):
    """Guarda los avisos y despierta a quien los envía cuando la base confirma."""
    if avisos:
        for aviso in avisos:
            aviso.asunto = aviso.asunto[:300]
        Aviso.objects.bulk_create(avisos)
        transaction.on_commit(despertar)


def despertar():
    if settings.AVISOS_EN_SEGUNDO_PLANO:
        for mensajero in mensajeros:
            mensajero.despertar()
    else:
        for canal in CANALES:
            enviar_pendientes(canal)


# --------------------------------------------------------------------------
# Proveedores
# --------------------------------------------------------------------------
class SinConfigurar(Exception):
    """Al servidor le falta la cuenta de correo."""


def _enviar_correo(asunto, cuerpo, direccion):
    # Sin cuenta, Django escribiría el correo en el registro del servidor y lo
    # daría por enviado. Mejor que espere en la cola y el panel lo diga.
    if not settings.DEBUG and settings.EMAIL_BACKEND.endswith("console.EmailBackend"):
        raise SinConfigurar
    send_mail(asunto, cuerpo, settings.DEFAULT_FROM_EMAIL, [direccion])


def _enviar_telegram(texto, chat_id):
    datos = json.dumps(
        {"chat_id": chat_id, "text": texto, "disable_web_page_preview": True}
    ).encode()
    peticion = urlrequest.Request(
        f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage",
        data=datos,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlrequest.urlopen(peticion, timeout=8) as respuesta:
        respuesta.read()


def _entregar(aviso):
    if aviso.canal == "correo":
        _enviar_correo(aviso.asunto, aviso.cuerpo, aviso.direccion)
        return
    chat = (
        settings.TELEGRAM_CHAT_DIFUSION
        if aviso.destino == "comunidad"
        else settings.TELEGRAM_CHAT_ID
    )
    _enviar_telegram(f"{aviso.asunto}\n\n{aviso.cuerpo}", chat)


def _clasificar(canal, error):
    """Devuelve (¿falla todo el canal?, explicación, pausa mínima).

    La explicación se escribe aquí y no se copia del error: algunos traen
    dentro el token del bot o la dirección de una persona.
    """
    codigo = getattr(error, "smtp_code", None) or getattr(error, "code", None) or 0

    if canal == "correo":
        if isinstance(error, SinConfigurar):
            return True, "Falta configurar la cuenta de correo en el servidor.", 300
        if isinstance(error, smtplib.SMTPAuthenticationError):
            return True, "El correo rechazó la cuenta o la contraseña.", 300
        if isinstance(error, smtplib.SMTPRecipientsRefused):
            return False, "El correo rechazó la dirección.", 0
        if isinstance(error, smtplib.SMTPDataError) and codigo >= 500:
            return False, f"El correo no aceptó el mensaje ({codigo}).", 0
        if isinstance(error, (OSError, smtplib.SMTPException)):
            return True, "El servidor de correo no está respondiendo.", 0
        return False, f"No se pudo armar el correo ({type(error).__name__}).", 0

    if codigo in (401, 404):
        return True, "Telegram no reconoce el token del bot.", 300
    if codigo == 429:
        return True, "Telegram pidió esperar.", _espera_de_telegram(error)
    if 400 <= codigo < 500:
        return False, f"Telegram no dejó escribir en ese grupo ({codigo}).", 0
    if isinstance(error, (OSError, HTTPException)):
        return True, "Telegram no está respondiendo.", 0
    return False, f"No se pudo armar el mensaje ({type(error).__name__}).", 0


def _espera_de_telegram(error):
    try:
        return int(json.loads(error.read())["parameters"]["retry_after"])
    except Exception:
        return 30


# --------------------------------------------------------------------------
# Pausas por canal (en memoria: cada proceso lleva la suya)
# --------------------------------------------------------------------------
_pausas = {}


def _en_pausa(canal):
    hasta, _ = _pausas.get(canal, (0, 0))
    return time.monotonic() < hasta


def _pausar(canal, minimo=0):
    _, anterior = _pausas.get(canal, (0, 0))
    espera = max(min(anterior * 2, PAUSA_MAXIMA) or PAUSA_INICIAL, minimo)
    _pausas[canal] = (time.monotonic() + espera, espera)


def quitar_pausas():
    _pausas.clear()


# --------------------------------------------------------------------------
# Envío
# --------------------------------------------------------------------------
def _tomar(canal):
    """Aparta el siguiente aviso. skip_locked evita que dos procesos lo tomen."""
    with transaction.atomic():
        ahora = timezone.now()
        aviso = (
            Aviso.objects.select_for_update(skip_locked=True)
            .filter(canal=canal, estado="pendiente", proximo_intento__lte=ahora)
            .order_by("id")
            .first()
        )
        if aviso:
            aviso.proximo_intento = ahora + timedelta(seconds=RESERVA)
            aviso.save(update_fields=["proximo_intento"])
        return aviso


def _anotar_envio(aviso):
    aviso.estado = "enviado"
    aviso.enviado = timezone.now()
    aviso.intentos += 1
    aviso.cuerpo = ""
    aviso.error = ""
    aviso.save(update_fields=["estado", "enviado", "intentos", "cuerpo", "error"])


def _anotar_falla(aviso, error):
    todo_el_canal, explicacion, minimo = _clasificar(aviso.canal, error)
    ahora = timezone.now()
    aviso.error = explicacion
    if todo_el_canal:
        # El aviso no tiene la culpa: no gasta intentos y sale en cuanto se pueda.
        _pausar(aviso.canal, minimo)
        aviso.proximo_intento = ahora
    else:
        aviso.intentos += 1
        if aviso.intentos > len(ESPERAS):
            aviso.estado, aviso.cuerpo = "fallido", ""
        else:
            aviso.proximo_intento = ahora + timedelta(seconds=ESPERAS[aviso.intentos - 1])
    aviso.save(update_fields=["error", "intentos", "estado", "cuerpo", "proximo_intento"])
    logger.warning("Aviso %s sin entregar. %s", aviso.pk, explicacion)


def _vencer(canal):
    Aviso.objects.filter(
        canal=canal, estado="pendiente", creado__lt=timezone.now() - VIGENCIA
    ).update(estado="fallido", cuerpo="", error="Pasaron 48 horas sin poder entregarlo.")


def enviar_pendientes(canal, seguir=lambda: True):
    """Envía lo que haya en la cola de un canal. Devuelve cuántos salieron."""
    salieron = 0
    if _en_pausa(canal):
        return salieron
    _vencer(canal)
    while seguir() and not _en_pausa(canal):
        aviso = _tomar(canal)
        if aviso is None:
            break
        try:
            _entregar(aviso)
        except Exception as error:
            _anotar_falla(aviso, error)
        else:
            _pausas.pop(canal, None)
            _anotar_envio(aviso)
            salieron += 1
    return salieron


def limpiar_registro():
    """Borra el registro de los avisos que terminaron hace más de 90 días."""
    Aviso.objects.exclude(estado="pendiente").filter(
        creado__lt=timezone.now() - CONSERVAR
    ).delete()


# --------------------------------------------------------------------------
# Hilos
# --------------------------------------------------------------------------
class Mensajero:
    """Hilo que atiende la cola de un canal mientras viva el proceso."""

    def __init__(self, canal):
        self.canal = canal
        self._hilo = None
        self._senal = threading.Event()
        self._alto = threading.Event()
        self._candado = threading.Lock()

    def iniciar(self):
        with self._candado:
            if self._hilo and self._hilo.is_alive():
                return
            self._alto.clear()
            self._hilo = threading.Thread(
                target=self._trabajar, name=f"avisos-{self.canal}", daemon=True
            )
            self._hilo.start()

    def despertar(self):
        self._senal.set()
        self.iniciar()

    def pedir_alto(self):
        self._alto.set()
        self._senal.set()

    def esperar(self, segundos):
        if self._hilo:
            self._hilo.join(segundos)

    def _trabajar(self):
        limpieza = 0
        try:
            while not self._alto.is_set():
                self._senal.clear()
                try:
                    close_old_connections()
                    enviar_pendientes(self.canal, seguir=lambda: not self._alto.is_set())
                    if time.monotonic() >= limpieza:
                        limpiar_registro()
                        limpieza = time.monotonic() + 86400
                except Exception:
                    # Por ejemplo, la base no responde: se intenta en la siguiente vuelta.
                    logger.exception("Falló la revisión de la cola de avisos.")
                    connection.close()
                self._senal.wait(REVISION)
        finally:
            connection.close()


mensajeros = [Mensajero(canal) for canal in CANALES]


def iniciar():
    for mensajero in mensajeros:
        mensajero.iniciar()


def detener(segundos=12):
    """Deja terminar el envío en curso. Lo demás queda en la base."""
    for mensajero in mensajeros:
        mensajero.pedir_alto()
    limite = time.monotonic() + segundos
    for mensajero in mensajeros:
        mensajero.esperar(max(0, limite - time.monotonic()))
