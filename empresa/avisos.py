"""Avisos cuando alguien escanea una placa o reporta una mascota.

- Enlaces de WhatsApp (wa.me) con el mensaje ya escrito: no cuestan nada
  y los abre la persona que encontró a la mascota.
- Correo al dueño (si aceptó recibirlos) y a los correos del equipo.
- Mensaje de Telegram al grupo del equipo, si hay bot configurado.

Ningún fallo al avisar debe romper la página de quien escanea: los
errores se registran en el log y se sigue adelante.
"""

import json
import logging
import threading
from decimal import Decimal, InvalidOperation
from urllib import parse, request as urlrequest

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.urls import reverse

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# WhatsApp
# --------------------------------------------------------------------------
def numero_whatsapp(telefono):
    """Convierte un teléfono escrito a mano al formato de wa.me.

    Acepta "55 1234 5678", "(55) 1234-5678", "+52 55 1234 5678" o
    "5215512345678". Devuelve solo dígitos con lada de país, o "" si el
    número no parece válido.
    """
    digitos = "".join(c for c in (telefono or "") if c.isdigit())
    if len(digitos) == 10:
        return f"52{digitos}"
    if len(digitos) == 12 and digitos.startswith("52"):
        return digitos
    if len(digitos) == 13 and digitos.startswith("521"):
        # Formato anterior de celulares en México: se quita el 1.
        return f"52{digitos[3:]}"
    return ""


def enlace_whatsapp(numero, texto):
    numero = "".join(c for c in (numero or "") if c.isdigit())
    if not numero:
        return ""
    return f"https://wa.me/{numero}?text={parse.quote(texto)}"


def coordenadas(latitud, longitud):
    """Devuelve (lat, lon) como Decimal si son coordenadas válidas, si no None."""
    try:
        lat = Decimal(str(latitud))
        lon = Decimal(str(longitud))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not (lat.is_finite() and lon.is_finite()):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat.quantize(Decimal("0.0000001")), lon.quantize(Decimal("0.0000001"))


def enlace_mapa(latitud, longitud):
    return f"https://www.google.com/maps?q={latitud},{longitud}"


def texto_para_dueno(mascota, latitud=None, longitud=None):
    nombre = mascota.nombre or "tu mascota"
    texto = f"Hola, encontré a {nombre}. Escaneé su placa de Mascota Contigo."
    if latitud is not None and longitud is not None:
        texto += f" Estoy aquí: {enlace_mapa(latitud, longitud)}"
    return texto


def texto_para_equipo(mascota, latitud=None, longitud=None):
    nombre = mascota.nombre or "una mascota"
    codigo = mascota.placa_qr.codigo if mascota.placa_qr else str(mascota.id)
    texto = f"Hola, encontré a {nombre} (placa {codigo}) y quiero avisar a su familia."
    if latitud is not None and longitud is not None:
        texto += f" Estoy aquí: {enlace_mapa(latitud, longitud)}"
    return texto


def contacto_whatsapp(mascota, latitud=None, longitud=None):
    """Enlace de WhatsApp para quien encontró a la mascota.

    Si el dueño muestra su contacto, el mensaje va a su número; si no,
    al número del equipo, que no revela datos personales.
    """
    propietario = mascota.propietario
    if propietario and propietario.mostrar_contacto_publico:
        numero = numero_whatsapp(propietario.telefono)
        if numero:
            return {
                "url": enlace_whatsapp(numero, texto_para_dueno(mascota, latitud, longitud)),
                "destino": "dueno",
            }
    return {
        "url": enlace_whatsapp(
            settings.WHATSAPP_EQUIPO, texto_para_equipo(mascota, latitud, longitud)
        ),
        "destino": "equipo",
    }


# --------------------------------------------------------------------------
# Envío de avisos
# --------------------------------------------------------------------------
def _url_absoluta(request, ruta):
    if settings.SITE_URL:
        return f"{settings.SITE_URL}{ruta}"
    return request.build_absolute_uri(ruta)


def _enviar_correo(asunto, cuerpo, destinatarios):
    destinatarios = [d for d in destinatarios if d]
    if not destinatarios:
        return
    try:
        # Un correo por destinatario: el dueño no ve los correos del equipo.
        for destinatario in dict.fromkeys(destinatarios):
            send_mail(asunto, cuerpo, settings.DEFAULT_FROM_EMAIL, [destinatario])
    except Exception:
        logger.exception("No se pudo enviar el correo de aviso.")


def _enviar_telegram(texto, chat_id=None):
    chat_id = chat_id or settings.TELEGRAM_CHAT_ID
    if not (settings.TELEGRAM_BOT_TOKEN and chat_id):
        return
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage"
    datos = json.dumps(
        {
            "chat_id": chat_id,
            "text": texto,
            "disable_web_page_preview": True,
        }
    ).encode()
    peticion = urlrequest.Request(
        url, data=datos, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urlrequest.urlopen(peticion, timeout=8) as respuesta:
            respuesta.read()
    except Exception:
        # No se registra la URL: contiene el token del bot.
        logger.error("No se pudo enviar el aviso por Telegram.")


def _despachar(asunto, cuerpo, correos):
    def trabajo():
        _enviar_correo(asunto, cuerpo, correos)
        _enviar_telegram(f"{asunto}\n\n{cuerpo}")

    if settings.AVISOS_EN_SEGUNDO_PLANO:
        threading.Thread(target=trabajo, daemon=True).start()
    else:
        trabajo()


def _correos_para(mascota):
    correos = list(settings.ALERTAS_EMAIL)
    propietario = mascota.propietario
    if propietario and propietario.recibir_avisos and propietario.email:
        correos.insert(0, propietario.email)
    return correos


def _primera_vez(clave, minutos=None):
    """True si no hubo un aviso con esta clave en el intervalo configurado."""
    if minutos is None:
        minutos = settings.AVISOS_MINUTOS_ENTRE_ESCANEOS
    if minutos <= 0:
        return True
    return cache.add(clave, True, timeout=minutos * 60)


# Vistas previas de enlaces y buscadores: abren el perfil, pero no son
# alguien escaneando la placa.
_AGENTES_AUTOMATICOS = (
    "bot", "crawl", "spider", "preview", "whatsapp", "facebookexternalhit",
    "telegram", "slack", "discord", "curl", "python-requests", "wget",
)


def es_visita_automatica(request):
    agente = request.META.get("HTTP_USER_AGENT", "").lower()
    return not agente or any(marca in agente for marca in _AGENTES_AUTOMATICOS)


def avisar_escaneo(request, mascota, latitud=None, longitud=None):
    """Avisa que alguien abrió el perfil, o compartió su ubicación."""
    if request.user.is_authenticated or es_visita_automatica(request):
        return False

    con_ubicacion = latitud is not None and longitud is not None
    tipo = "ubicacion" if con_ubicacion else "visita"
    # Si está extraviada, cada escaneo importa: el intervalo baja a 5 minutos.
    minutos = 5 if mascota.extraviada else None
    if not _primera_vez(f"aviso:{tipo}:{mascota.id}", minutos):
        return False

    nombre = mascota.nombre or "tu mascota"
    perfil = _url_absoluta(request, reverse("detalles_mascota", args=[mascota.id]))
    if con_ubicacion:
        asunto = f"Mascota Contigo: compartieron la ubicación de {nombre}"
        cuerpo = (
            f"Alguien escaneó la placa de {nombre} y aceptó compartir dónde está.\n\n"
            f"Ubicación: {enlace_mapa(latitud, longitud)}\n"
            f"Perfil: {perfil}\n"
        )
    else:
        asunto = f"Mascota Contigo: escanearon la placa de {nombre}"
        cuerpo = (
            f"Alguien abrió el perfil de {nombre} desde su placa.\n"
            "Si tu mascota no está contigo, revisa tu WhatsApp: quien la encontró "
            "puede escribirte desde el perfil.\n\n"
            f"Perfil: {perfil}\n"
        )
    if mascota.extraviada:
        asunto = f"URGENTE: {asunto} (reportada como extraviada)"
    _despachar(asunto, cuerpo, _correos_para(mascota))
    return True


def avisar_reporte(request, reporte):
    """Avisa de un reporte de "Encontré esta mascota"."""
    mascota = reporte.mascota
    nombre = mascota.nombre or "una mascota"
    lineas = [f"Llegó un reporte de que encontraron a {nombre}.", ""]
    if reporte.nombre_reportante:
        lineas.append(f"Quién reporta: {reporte.nombre_reportante}")
    if reporte.telefono_reportante:
        lineas.append(f"Teléfono: {reporte.telefono_reportante}")
        numero = numero_whatsapp(reporte.telefono_reportante)
        if numero:
            lineas.append(f"WhatsApp: https://wa.me/{numero}")
    if reporte.mensaje:
        lineas.append(f"Mensaje: {reporte.mensaje}")
    if reporte.referencia_ubicacion:
        lineas.append(f"Referencia: {reporte.referencia_ubicacion}")
    if reporte.tiene_ubicacion():
        lineas.append(f"Ubicación: {enlace_mapa(reporte.latitud, reporte.longitud)}")

    # El dueño recibe el aviso; el enlace al reporte es para el equipo.
    detalle = _url_absoluta(request, reverse("detalle_reporte_mascota", args=[reporte.id]))
    cuerpo_dueno = "\n".join(lineas) + "\n"
    cuerpo_equipo = cuerpo_dueno + f"\nReporte en el sistema: {detalle}\n"
    asunto = f"Mascota Contigo: reportaron a {nombre} como encontrada"
    if mascota.extraviada:
        asunto = f"URGENTE: {asunto}"

    propietario = mascota.propietario
    dueno = (
        propietario.email
        if propietario and propietario.recibir_avisos and propietario.email
        else ""
    )

    def trabajo():
        _enviar_correo(asunto, cuerpo_dueno, [dueno])
        _enviar_correo(asunto, cuerpo_equipo, settings.ALERTAS_EMAIL)
        _enviar_telegram(f"{asunto}\n\n{cuerpo_equipo}")

    if settings.AVISOS_EN_SEGUNDO_PLANO:
        threading.Thread(target=trabajo, daemon=True).start()
    else:
        trabajo()
    return True


def avisar_contacto(mensaje):
    """Avisa al equipo de un mensaje nuevo del formulario de contacto."""
    asunto = f"Mascota Contigo: mensaje de contacto de {mensaje.nombre}"
    lineas = [
        f"Nombre: {mensaje.nombre}",
        f"Correo: {mensaje.correo}",
    ]
    if mensaje.telefono:
        lineas.append(f"Teléfono: {mensaje.telefono}")
    lineas += ["", mensaje.mensaje]
    _despachar(asunto, "\n".join(lineas) + "\n", settings.ALERTAS_EMAIL)


def difusion_disponible():
    return bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHAT_DIFUSION)


def avisar_extravio(request, mascota, perdida, difundir=False):
    """Avisa que una mascota se perdió (perdida=True) o que ya apareció.

    El equipo siempre recibe el aviso. El grupo de difusión solo si la
    familia lo autorizó, y nunca con datos del dueño.
    """
    nombre = mascota.nombre or "una mascota"
    perfil = _url_absoluta(request, reverse("detalles_mascota", args=[mascota.id]))
    if perdida:
        asunto = f"Se busca a {nombre}"
        datos = [mascota.tipo, mascota.raza, mascota.color]
        lineas = [", ".join(d for d in datos if d)]
        if mascota.senas_particulares:
            lineas.append(f"Señas: {mascota.senas_particulares}")
        if mascota.mensaje_extravio:
            lineas.append(mascota.mensaje_extravio)
        lineas += ["", f"Si la ves, avisa desde su perfil: {perfil}"]
    else:
        asunto = f"{nombre} ya está con su familia"
        lineas = ["Gracias a quienes ayudaron a buscar."]
    cuerpo = "\n".join(lineas).strip() + "\n"
    asunto = f"Mascota Contigo: {asunto}"
    enviar_difusion = difundir and difusion_disponible()

    def trabajo():
        _enviar_correo(asunto, cuerpo, settings.ALERTAS_EMAIL)
        _enviar_telegram(f"{asunto}\n\n{cuerpo}")
        if enviar_difusion:
            _enviar_telegram(f"{asunto}\n\n{cuerpo}", settings.TELEGRAM_CHAT_DIFUSION)

    if settings.AVISOS_EN_SEGUNDO_PLANO:
        threading.Thread(target=trabajo, daemon=True).start()
    else:
        trabajo()
