import base64
import json

import qrcode
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.db.models import Q
from io import BytesIO
from django.utils import timezone
from datetime import timedelta

from .avisos import (
    avisar_contacto,
    avisar_escaneo,
    avisar_extravio,
    avisar_reporte,
    contacto_whatsapp,
    coordenadas,
    difusion_disponible,
    enlace_mapa,
    es_visita_automatica,
)
from .forms import (
    ActualizarReporteMascotaForm,
    ContactoForm,
    ExtravioForm,
    FichaMedicaForm,
    GenerarPlacasQRForm,
    MascotaActualizarForm,
    MascotaForm,
    PropietarioForm,
    ReporteMascotaEncontradaForm,
    VacunaFormSet,
)
from .models import (
    Aviso,
    EventoQR,
    Mascota,
    PlacaQR,
    Producto,
    Propietario,
    ReporteMascotaEncontrada,
)

RENGLONES_POR_PAGINA = 50


def _lista(request, consulta, campos, nombre):
    """Contexto de una lista del equipo: búsqueda y páginas."""
    buscar = " ".join(request.GET.get("q", "").split())[:100]
    if buscar:
        filtro = Q()
        for campo in campos:
            filtro |= Q(**{f"{campo}__icontains": buscar})
        consulta = consulta.filter(filtro)
    pagina = Paginator(consulta, RENGLONES_POR_PAGINA).get_page(request.GET.get("pagina"))
    return {nombre: pagina.object_list, "pagina": pagina, "buscar": buscar}


def url_publica(request, ruta):
    """URL absoluta para un QR.

    Si SITE_URL está definido, el QR apunta siempre al dominio público,
    aunque la placa se genere desde una copia local del sistema.
    """
    if settings.SITE_URL:
        return f"{settings.SITE_URL}{ruta}"
    return request.build_absolute_uri(ruta)


def inicio(request):
    return render(request, "empresa/inicio.html")


def servicios(request):
    return render(request, "empresa/servicios.html")


def contacto(request):
    if request.method == "POST":
        form = ContactoForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                avisar_contacto(form.save())
            messages.success(
                request,
                "Recibimos tu mensaje. Te respondemos al correo que escribiste.",
            )
            return redirect("contacto")
    else:
        form = ContactoForm()

    return render(request, "empresa/contacto.html", {"form": form})


def consejos(request):
    return render(request, "empresa/consejos.html")


def manual(request):
    return render(request, "empresa/manual.html")


def privacidad(request):
    return render(request, "empresa/privacidad.html")


def proyecto(request):
    return render(request, "empresa/proyecto.html")


def tienda(request):
    productos = Producto.objects.filter(activo=True)
    datos = [
        {
            "id": producto.id,
            "nombre": producto.nombre,
            "precio": str(producto.precio),
        }
        for producto in productos
    ]
    return render(
        request,
        "empresa/tienda.html",
        {
            "productos": productos,
            "productos_json": datos,
            "whatsapp_equipo": settings.WHATSAPP_EQUIPO,
        },
    )


@login_required
def ficha_medica(request, mascota_id):
    mascota = get_object_or_404(Mascota, id=mascota_id)

    if request.method == "POST":
        form = FichaMedicaForm(request.POST, instance=mascota)
        vacunas = VacunaFormSet(request.POST, instance=mascota, prefix="vacunas")
        if form.is_valid() and vacunas.is_valid():
            form.save()
            vacunas.save()
            messages.success(request, f"Se guardó la ficha médica de {mascota.nombre}.")
            return redirect("ficha_medica", mascota_id=mascota.id)
        messages.error(request, "Revisa los campos marcados en rojo.")
    else:
        form = FichaMedicaForm(instance=mascota)
        vacunas = VacunaFormSet(instance=mascota, prefix="vacunas")

    return render(
        request,
        "empresa/ficha_medica.html",
        {"mascota": mascota, "form": form, "vacunas": vacunas},
    )


@login_required
def estado_extravio(request, mascota_id):
    """Activa o desactiva el modo extraviada de una mascota."""
    mascota = get_object_or_404(Mascota, id=mascota_id)

    if request.method == "POST":
        accion = request.POST.get("accion")
        difundir = request.POST.get("difundir") == "si"
        if accion == "encontrada":
            estaba_extraviada = mascota.extraviada
            mascota.extraviada = False
            mascota.extraviada_desde = None
            mascota.mensaje_extravio = ""
            with transaction.atomic():
                mascota.save(update_fields=["extraviada", "extraviada_desde", "mensaje_extravio"])
                if estaba_extraviada:
                    avisar_extravio(request, mascota, perdida=False, difundir=difundir)
            messages.success(request, f"¡Qué gusto! {mascota.nombre} ya no aparece como extraviada.")
            return redirect("estado_extravio", mascota_id=mascota.id)

        form = ExtravioForm(request.POST, instance=mascota)
        if accion == "perdida" and form.is_valid():
            mascota = form.save(commit=False)
            es_nueva = not mascota.extraviada
            if es_nueva:
                mascota.extraviada_desde = timezone.now()
            mascota.extraviada = True
            with transaction.atomic():
                mascota.save(update_fields=["extraviada", "extraviada_desde", "mensaje_extravio"])
                # Actualizar el mensaje no repite el aviso, salvo que se pida difundir.
                if es_nueva or difundir:
                    avisar_extravio(request, mascota, perdida=True, difundir=difundir)
            messages.success(
                request,
                f"{mascota.nombre} aparece como extraviada. Su perfil público ya muestra el aviso.",
            )
            return redirect("estado_extravio", mascota_id=mascota.id)
    else:
        form = ExtravioForm(instance=mascota)

    return render(
        request,
        "empresa/estado_extravio.html",
        {"mascota": mascota, "form": form, "difusion": difusion_disponible()},
    )


@login_required
def admin_panel(request):
    # Uno pendiente desde hace más de 5 minutos ya no es la espera normal.
    atorados = Aviso.objects.filter(
        estado="pendiente", creado__lt=timezone.now() - timedelta(minutes=5)
    )
    fallidos = Aviso.objects.filter(
        estado="fallido", creado__gte=timezone.now() - timedelta(days=7)
    )
    return render(
        request,
        "empresa/admin_panel.html",
        {
            "avisos_atorados": atorados.count(),
            "avisos_fallidos": fallidos.count(),
            "causas": sorted(
                {a.error for a in (atorados | fallidos).only("error", "estado", "creado")[:200] if a.error}
            ),
        },
    )


@login_required
def listar_propietarios(request):
    return render(
        request,
        "empresa/listar_propietarios.html",
        _lista(
            request,
            Propietario.objects.order_by("nombre", "id"),
            ["nombre", "email", "telefono"],
            "propietarios",
        ),
    )


@login_required
@require_POST
def eliminar_propietario(request, propietario_id):
    propietario = get_object_or_404(Propietario, id=propietario_id)
    propietario.delete()
    messages.success(request, "Propietario eliminado correctamente.")
    return redirect("listar_propietarios")

@login_required
def registrar_mascota(request):
    if request.method == "POST":
        propietario_form = PropietarioForm(request.POST, prefix="propietario")
        mascota_form = MascotaForm(request.POST, request.FILES, prefix="mascota")

        if propietario_form.is_valid() and mascota_form.is_valid():
            telefono = propietario_form.cleaned_data["telefono"]
            email = propietario_form.cleaned_data.get("email", "")

            propietario_por_telefono = Propietario.objects.filter(
                telefono=telefono
            ).first()

            propietario_por_email = None
            if email:
                propietario_por_email = Propietario.objects.filter(
                    email__iexact=email
                ).first()

            if (
                propietario_por_telefono
                and propietario_por_email
                and propietario_por_telefono.id != propietario_por_email.id
            ):
                propietario_form.add_error(
                    "telefono",
                    "El teléfono pertenece a otro propietario registrado."
                )
                propietario_form.add_error(
                    "email",
                    "El correo pertenece a otro propietario registrado."
                )
            else:
                propietario = propietario_por_telefono or propietario_por_email

                if propietario:
                    propietario.nombre = propietario_form.cleaned_data["nombre"]
                    propietario.email = email
                    propietario.telefono = telefono
                    propietario.direccion = propietario_form.cleaned_data["direccion"]

                    if "mostrar_contacto_publico" in propietario_form.cleaned_data:
                        propietario.mostrar_contacto_publico = propietario_form.cleaned_data[
                            "mostrar_contacto_publico"
                        ]
                    if "recibir_avisos" in propietario_form.cleaned_data:
                        propietario.recibir_avisos = propietario_form.cleaned_data["recibir_avisos"]

                    propietario.save()
                else:
                    propietario = propietario_form.save()

                placa_qr = mascota_form.cleaned_data["placa_qr"]

                mascota = Mascota.objects.create(
                    propietario=propietario,
                    placa_qr=placa_qr,
                    nombre=mascota_form.cleaned_data["nombre"],
                    tipo=mascota_form.cleaned_data["tipo"],
                    raza=mascota_form.cleaned_data["raza"],
                    fecha_nacimiento=mascota_form.cleaned_data["fecha_nacimiento"],
                    genero=mascota_form.cleaned_data["genero"],
                    color=mascota_form.cleaned_data["color"],
                    estado_salud=mascota_form.cleaned_data["estado_salud"],
                    senas_particulares=mascota_form.cleaned_data["senas_particulares"],
                    descripcion=mascota_form.cleaned_data["descripcion"],
                    foto=mascota_form.cleaned_data["foto"],
                )

                placa_qr.estado = "Asignada"
                placa_qr.save()

                messages.success(
                    request,
                    f"Mascota {mascota.nombre} registrada correctamente con la placa {placa_qr.codigo}."
                )
                return redirect("detalles_mascota", mascota_id=mascota.id)

    else:
        propietario_form = PropietarioForm(prefix="propietario")
        mascota_form = MascotaForm(prefix="mascota")

    return render(
        request,
        "empresa/registrar_mascota.html",
        {
            "propietario_form": propietario_form,
            "mascota_form": mascota_form,
        },
    )

@login_required
def listar_mascotas(request):
    return render(
        request,
        "empresa/listar_mascotas.html",
        _lista(
            request,
            Mascota.objects.select_related("propietario").order_by("nombre", "id"),
            ["nombre", "raza", "propietario__nombre", "placa_qr__codigo"],
            "mascotas",
        ),
    )


@login_required
@require_POST
def borrar_mascota(request, mascota_id):
    mascota = get_object_or_404(Mascota, id=mascota_id)

    placa = mascota.placa_qr

    if placa:
        placa.estado = "Disponible"
        placa.save()

    nombre_mascota = mascota.nombre
    mascota.delete()

    messages.success(
        request,
        f"La mascota {nombre_mascota} fue eliminada y su placa QR quedó disponible nuevamente."
    )

    return redirect("listar_mascotas")


@csrf_exempt
@require_POST
def guardar_ubicacion(request, mascota_id):
    """Recibe la ubicación de quien escaneó la placa, solo si aceptó compartirla.

    Llega en el cuerpo de la petición y no en la dirección de la página: así no
    queda en la bitácora del servidor ni en el historial del navegador.
    """
    mascota = get_object_or_404(Mascota, id=mascota_id)

    try:
        datos = json.loads(request.body or "{}")
        punto = coordenadas(datos.get("latitud"), datos.get("longitud"))
    except (json.JSONDecodeError, AttributeError, UnicodeDecodeError):
        return JsonResponse({"error": "JSON inválido."}, status=400)
    if not punto:
        return JsonResponse(
            {"error": "Latitud y longitud son obligatorias y deben ser válidas."},
            status=400,
        )
    latitud, longitud = punto

    # El equipo revisando un perfil no cuenta como escaneo. Tocar dos veces el
    # botón tampoco guarda dos eventos.
    es_visitante = not request.user.is_authenticated and not es_visita_automatica(request)
    if es_visitante and mascota.propietario:
        hace_poco = timezone.now() - timedelta(minutes=5)
        ya_registrado = EventoQR.objects.filter(
            mascota=mascota, latitud=latitud, longitud=longitud, fecha_hora__gte=hace_poco
        ).exists()
        if not ya_registrado:
            EventoQR.objects.create(
                mascota=mascota,
                propietario=mascota.propietario,
                latitud=latitud,
                longitud=longitud,
            )
    avisar_escaneo(request, mascota, latitud, longitud)

    return JsonResponse(
        {
            "mensaje": "Ubicación guardada correctamente.",
            "mapa": enlace_mapa(latitud, longitud),
            "whatsapp": contacto_whatsapp(mascota, latitud, longitud)["url"],
        }
    )


def detalles_mascota(request, mascota_id):
    mascota = get_object_or_404(
        Mascota.objects.select_related("propietario", "placa_qr"), id=mascota_id
    )
    avisar_escaneo(request, mascota)

    return render(
        request,
        "empresa/detalles_mascota.html",
        {
            "mascota": mascota,
            "qr_url": generar_qr_mascota(request, mascota),
            "whatsapp": contacto_whatsapp(mascota),
        },
    )


def generar_qr_mascota(request, mascota):
    # El mismo código que lleva su placa; si no tiene, el del perfil.
    if mascota.placa_qr_id:
        ruta = reverse("detalle_placa_qr", args=[mascota.placa_qr_id])
    else:
        ruta = reverse("detalles_mascota", args=[mascota.id])

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(url_publica(request, ruta))
    qr.make(fit=True)

    # Se entrega como imagen incrustada (data URI): no depende de dónde se
    # guarden los archivos ni deja copias en el disco del servidor.
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    contenido = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{contenido}"


@login_required
def placas_disponibles_por_tipo(request):
    tipo = request.GET.get("tipo")

    placas = []

    if tipo in ["Perro", "Gato", "Otro"]:
        placas_qr = PlacaQR.objects.filter(
            tipo_mascota=tipo,
            estado="Disponible",
            activo=True
        ).order_by("codigo")

        placas = [
            {
                "id": str(placa.id),
                "codigo": placa.codigo,
                "tipo_mascota": placa.tipo_mascota,
            }
            for placa in placas_qr
        ]

    return JsonResponse({"placas": placas})

@login_required
def generar_placas_qr(request):
    if request.method == "POST":
        form = GenerarPlacasQRForm(request.POST)

        if form.is_valid():
            tipo_mascota = form.cleaned_data["tipo_mascota"]
            cantidad = form.cleaned_data["cantidad"]

            placas_creadas = []

            for _ in range(cantidad):
                placa = PlacaQR.objects.create(
                    tipo_mascota=tipo_mascota,
                    estado="Disponible",
                    activo=True,
                )
                placas_creadas.append(placa)

            messages.success(
                request,
                f"Se generaron {len(placas_creadas)} placas QR para {tipo_mascota}."
            )
            return redirect("listar_placas_qr")
    else:
        form = GenerarPlacasQRForm()

    return render(
        request,
        "empresa/generar_placas_qr.html",
        {"form": form},
    )


@login_required
def listar_placas_qr(request):
    return render(
        request,
        "empresa/listar_placas_qr.html",
        _lista(
            request,
            PlacaQR.objects.order_by("-fecha_generacion", "id"),
            ["codigo", "tipo_mascota", "estado"],
            "placas",
        ),
    )


def detalle_placa_qr(request, placa_id):
    placa = get_object_or_404(PlacaQR, id=placa_id, activo=True)

    try:
        mascota = placa.mascota
        return redirect("detalles_mascota", mascota_id=mascota.id)
    except Mascota.DoesNotExist:
        return render(
            request,
            "empresa/placa_sin_asignar.html",
            {"placa": placa},
        )


@login_required
def ver_qr_placa(request, placa_id):
    placa = get_object_or_404(PlacaQR, id=placa_id)

    url_placa = url_publica(request, reverse("detalle_placa_qr", args=[placa.id]))

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(url_placa)
    qr.make(fit=True)

    imagen = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    imagen.save(buffer, format="PNG")
    buffer.seek(0)

    return HttpResponse(buffer.getvalue(), content_type="image/png")

@login_required
def descargar_qr_placa(request, placa_id):
    placa = get_object_or_404(PlacaQR, id=placa_id)

    url_placa = url_publica(request, reverse("detalle_placa_qr", args=[placa.id]))

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(url_placa)
    qr.make(fit=True)

    imagen = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    imagen.save(buffer, format="PNG")
    buffer.seek(0)

    response = HttpResponse(buffer.getvalue(), content_type="image/png")
    response["Content-Disposition"] = f'attachment; filename="{placa.codigo}.png"'
    return response

@login_required
def imprimir_placas_qr(request):
    placas = PlacaQR.objects.filter(
        activo=True
    ).order_by("tipo_mascota", "codigo")

    return render(
        request,
        "empresa/imprimir_placas_qr.html",
        {"placas": placas},
    )

@login_required
def editar_mascota(request, mascota_id):
    mascota = get_object_or_404(Mascota, id=mascota_id)
    propietario = mascota.propietario

    # Los dos formularios tienen un campo "nombre": sin prefijo, el nombre de la
    # mascota se guardaba también como nombre del propietario.
    if request.method == "POST":
        propietario_form = PropietarioForm(
            request.POST, instance=propietario, prefix="propietario"
        )
        mascota_form = MascotaActualizarForm(
            request.POST,
            request.FILES,
            instance=mascota,
            prefix="mascota",
        )

        if propietario_form.is_valid() and mascota_form.is_valid():
            email = propietario_form.cleaned_data.get("email", "")
            telefono = propietario_form.cleaned_data["telefono"]

            if email and Propietario.objects.filter(
                email__iexact=email
            ).exclude(id=propietario_form.instance.id).exists():
                propietario_form.add_error(
                    "email",
                    "Este correo pertenece a otro propietario."
                )

            if Propietario.objects.filter(
                telefono=telefono
            ).exclude(id=propietario_form.instance.id).exists():
                propietario_form.add_error(
                    "telefono",
                    "Este teléfono pertenece a otro propietario."
                )

            if not propietario_form.errors:
                mascota.propietario = propietario_form.save()
                mascota_form.save()

                messages.success(request, "Datos actualizados correctamente.")
                return redirect("detalles_mascota", mascota_id=mascota.id)

    else:
        propietario_form = PropietarioForm(instance=propietario, prefix="propietario")
        mascota_form = MascotaActualizarForm(instance=mascota, prefix="mascota")

    return render(
        request,
        "empresa/editar_mascota.html",
        {
            "propietario_form": propietario_form,
            "mascota_form": mascota_form,
            "mascota": mascota,
        },
    )

@login_required
def editar_propietario(request, propietario_id):
    propietario = get_object_or_404(Propietario, id=propietario_id)

    if request.method == "POST":
        form = PropietarioForm(request.POST, instance=propietario)

        if form.is_valid():
            email = form.cleaned_data.get("email", "")
            telefono = form.cleaned_data["telefono"]

            if email and Propietario.objects.filter(
                email__iexact=email
            ).exclude(id=propietario.id).exists():
                form.add_error(
                    "email",
                    "Este correo pertenece a otro propietario."
                )

            if Propietario.objects.filter(
                telefono=telefono
            ).exclude(id=propietario.id).exists():
                form.add_error(
                    "telefono",
                    "Este teléfono pertenece a otro propietario."
                )

            if not form.errors:
                form.save()
                messages.success(request, "Propietario actualizado correctamente.")
                return redirect("listar_propietarios")
    else:
        form = PropietarioForm(instance=propietario)

    return render(
        request,
        "empresa/editar_propietario.html",
        {
            "form": form,
            "propietario": propietario,
        },
    )

def reportar_mascota_encontrada(request, mascota_id):
    mascota = get_object_or_404(Mascota, id=mascota_id)

    if request.method == "POST":
        form = ReporteMascotaEncontradaForm(request.POST)

        if form.is_valid():
            reporte = form.save(commit=False)
            reporte.mascota = mascota
            # Juntos: si se guarda el reporte, sus avisos quedan en la cola.
            with transaction.atomic():
                reporte.save()
                avisar_reporte(request, reporte)

            messages.success(
                request,
                "Gracias. El reporte fue enviado correctamente."
            )

            return render(
                request,
                "empresa/reporte_enviado.html",
                {
                    "mascota": mascota,
                    "reporte": reporte,
                    "whatsapp": contacto_whatsapp(
                        mascota,
                        reporte.latitud if reporte.tiene_ubicacion() else None,
                        reporte.longitud if reporte.tiene_ubicacion() else None,
                    ),
                }
            )
    else:
        form = ReporteMascotaEncontradaForm()

    return render(
        request,
        "empresa/reportar_mascota_encontrada.html",
        {
            "form": form,
            "mascota": mascota,
        }
    )


@login_required
def listar_reportes_mascota(request):
    return render(
        request,
        "empresa/listar_reportes_mascota.html",
        _lista(
            request,
            ReporteMascotaEncontrada.objects.select_related(
                "mascota", "mascota__propietario"
            ).order_by("-fecha_reporte", "-id"),
            ["mascota__nombre", "nombre_reportante", "mensaje", "estado_reporte"],
            "reportes",
        ),
    )

@login_required
def detalle_reporte_mascota(request, reporte_id):
    reporte = get_object_or_404(
        ReporteMascotaEncontrada.objects.select_related(
            "mascota",
            "mascota__propietario",
            "administrador"
        ),
        id=reporte_id
    )

    if request.method == "POST":
        form = ActualizarReporteMascotaForm(request.POST, instance=reporte)

        if form.is_valid():
            reporte_actualizado = form.save(commit=False)
            reporte_actualizado.administrador = request.user

            if reporte_actualizado.estado_reporte == "Resuelto":
                if not reporte_actualizado.fecha_cierre:
                    reporte_actualizado.fecha_cierre = timezone.now()
            else:
                reporte_actualizado.fecha_cierre = None

            reporte_actualizado.save()

            messages.success(request, "Reporte actualizado correctamente.")
            return redirect("detalle_reporte_mascota", reporte_id=reporte.id)

    else:
        form = ActualizarReporteMascotaForm(instance=reporte)

    return render(
        request,
        "empresa/detalle_reporte_mascota.html",
        {
            "reporte": reporte,
            "form": form,
            "avisos": reporte.avisos.all(),
        }
    )