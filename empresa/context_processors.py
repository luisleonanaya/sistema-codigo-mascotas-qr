from django.conf import settings

from .avisos import enlace_whatsapp


def sitio(request):
    """Datos del servicio que usan las plantillas públicas."""
    numero = settings.WHATSAPP_EQUIPO
    return {
        "PRECIO_PLACA": settings.PRECIO_PLACA,
        "WHATSAPP_PEDIR_PLACA": enlace_whatsapp(
            numero, "Hola, quiero una placa QR de Mascota Contigo para mi mascota."
        ),
        "WHATSAPP_AVISAR_PERDIDA": enlace_whatsapp(
            numero, "Hola, se perdió mi mascota y tiene placa de Mascota Contigo."
        ),
        "WHATSAPP_NO_PUEDO_ESCANEAR": enlace_whatsapp(
            numero,
            "Hola, encontré una mascota con placa de Mascota Contigo y no puedo escanearla.",
        ),
    }
