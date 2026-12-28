"""Avisos cuando alguien escanea una placa o reporta una mascota.

- Enlaces de WhatsApp (wa.me) con el mensaje ya escrito: no cuestan nada
  y los abre la persona que encontró a la mascota.
- Correo al dueño (si aceptó recibirlos) y a los correos del equipo.
- Mensaje de Telegram al grupo del equipo, si hay bot configurado.

Aquí se decide qué dice cada aviso y a quién va. El envío y los reintentos
están en cola.py.
"""

from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib import parse

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .cola import encolar
from .models import Aviso, Mascota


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
# A quién se avisa
# --------------------------------------------------------------------------
def _url_absoluta(request, ruta):
    if settings.SITE_URL:
        return f"{settings.SITE_URL}{ruta}"
    return request.build_absolute_uri(ruta)


def _momento(fecha):
    # Un aviso puede salir tarde si falló el proveedor: siempre dice la hora.
    return timezone.localtime(fecha).strftime("%d/%m/%Y a las %H:%M")


def _a_la_familia(mascota, asunto, cuerpo, reporte=None):
    propietario = mascota.propietario
    if not (propietario and propietario.recibir_avisos and propietario.email):
        return []
    return [
        Aviso(
            canal="correo",
            destino="familia",
            direccion=propietario.email,
            asunto=asunto,
            cuerpo=cuerpo,
            mascota=mascota,
            reporte=reporte,
        )
    ]


def _al_equipo(asunto, cuerpo, mascota=None, reporte=None, excepto=""):
    comunes = {
        "destino": "equipo",
        "asunto": asunto,
        "cuerpo": cuerpo,
        "mascota": mascota,
        "reporte": reporte,
    }
    # Un correo por destinatario: nadie ve la dirección de los demás.
    avisos = [
        Aviso(canal="correo", direccion=direccion, **comunes)
        for direccion in dict.fromkeys(settings.ALERTAS_EMAIL)
        if direccion != excepto
    ]
    if settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHAT_ID:
        avisos.append(Aviso(canal="telegram", **comunes))
    return avisos


def difusion_disponible():
    return bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHAT_DIFUSION)


# --------------------------------------------------------------------------
# Escaneos
# --------------------------------------------------------------------------
# Vistas previas de enlaces y buscadores: abren el perfil, pero no son
# alguien escaneando la placa.
_AGENTES_AUTOMATICOS = (
    "bot", "crawl", "spider", "preview", "whatsapp", "facebookexternalhit",
    "telegram", "slack", "discord", "curl", "python-requests", "wget",
)


def es_visita_automatica(request):
    agente = request.META.get("HTTP_USER_AGENT", "").lower()
    return not agente or any(marca in agente for marca in _AGENTES_AUTOMATICOS)


def _toca_avisar(mascota, tipo, minutos):
    """True si ya pasó el intervalo desde el último aviso de este tipo.

    La cuenta se lleva con un solo UPDATE condicionado: si llegan dos visitas
    a la vez, aunque las atiendan procesos distintos, solo una cambia el renglón.
    """
    if minutos <= 0:
        return True
    campo = f"ultimo_aviso_{tipo}"
    ahora = timezone.now()
    limite = ahora - timedelta(minutes=minutos)
    ultimo = getattr(mascota, campo)
    if ultimo and ultimo > limite:
        return False
    cambiadas = (
        Mascota.objects.filter(pk=mascota.pk)
        .filter(Q(**{f"{campo}__isnull": True}) | Q(**{f"{campo}__lte": limite}))
        .update(**{campo: ahora})
    )
    return cambiadas == 1


def avisar_escaneo(request, mascota, latitud=None, longitud=None):
    """Avisa que alguien abrió el perfil, o compartió su ubicación."""
    if request.user.is_authenticated or es_visita_automatica(request):
        return False

    con_ubicacion = latitud is not None and longitud is not None
    # Si está extraviada, cada escaneo importa: el intervalo baja a 5 minutos.
    minutos = 5 if mascota.extraviada else settings.AVISOS_MINUTOS_ENTRE_ESCANEOS

    nombre = mascota.nombre or "tu mascota"
    perfil = _url_absoluta(request, reverse("detalles_mascota", args=[mascota.id]))
    momento = _momento(timezone.now())
    if con_ubicacion:
        asunto = f"Mascota Contigo: compartieron la ubicación de {nombre}"
        cuerpo = (
            f"Alguien escaneó la placa de {nombre} y aceptó compartir dónde está.\n\n"
            f"Cuándo: {momento}\n"
            f"Ubicación: {enlace_mapa(latitud, longitud)}\n"
            f"Perfil: {perfil}\n"
        )
    else:
        asunto = f"Mascota Contigo: escanearon la placa de {nombre}"
        cuerpo = (
            f"Alguien abrió el perfil de {nombre} desde su placa.\n"
            "Si tu mascota no está contigo, revisa tu WhatsApp: quien la encontró "
            "puede escribirte desde el perfil.\n\n"
            f"Cuándo: {momento}\n"
            f"Perfil: {perfil}\n"
        )
    if mascota.extraviada:
        asunto = f"URGENTE: {asunto} (reportada como extraviada)"

    with transaction.atomic():
        if not _toca_avisar(mascota, "ubicacion" if con_ubicacion else "visita", minutos):
            return False
        familia = _a_la_familia(mascota, asunto, cuerpo)
        # Mismo texto para todos: si alguien es familia y equipo, le llega uno.
        repetida = familia[0].direccion if familia else ""
        encolar(familia + _al_equipo(asunto, cuerpo, mascota, excepto=repetida))
    return True


# --------------------------------------------------------------------------
# Reportes, extravíos y mensajes de contacto
# --------------------------------------------------------------------------
def avisar_reporte(request, reporte):
    """Avisa de un reporte de "Encontré esta mascota".

    Se llama en la misma transacción que guarda el reporte: quedan los dos o
    no queda ninguno.
    """
    mascota = reporte.mascota
    nombre = mascota.nombre or "una mascota"
    lineas = [
        f"Llegó un reporte de que encontraron a {nombre}.",
        "",
        f"Cuándo: {_momento(reporte.fecha_reporte)}",
    ]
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
    cuerpo_familia = "\n".join(lineas) + "\n"
    cuerpo_equipo = cuerpo_familia + f"\nReporte en el sistema: {detalle}\n"
    asunto = f"Mascota Contigo: reportaron a {nombre} como encontrada"
    if mascota.extraviada:
        asunto = f"URGENTE: {asunto}"

    encolar(
        _a_la_familia(mascota, asunto, cuerpo_familia, reporte)
        + _al_equipo(asunto, cuerpo_equipo, mascota, reporte)
    )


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
    encolar(_al_equipo(asunto, "\n".join(lineas) + "\n"))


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

    avisos = _al_equipo(asunto, cuerpo, mascota)
    if difundir and difusion_disponible():
        avisos.append(
            Aviso(
                canal="telegram",
                destino="comunidad",
                asunto=asunto,
                cuerpo=cuerpo,
                mascota=mascota,
            )
        )
    encolar(avisos)
