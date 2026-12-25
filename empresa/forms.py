from decimal import Decimal, InvalidOperation

from django import forms
from django.forms import inlineformset_factory

from . import validacion as v
from .imagenes import procesar_foto
from .models import (
    TIPO_MASCOTA_CHOICES,
    EventoQR,
    Mascota,
    MensajeContacto,
    PlacaQR,
    Propietario,
    ReporteMascotaEncontrada,
    Vacuna,
)


def limpiar_foto(formulario):
    """Procesa solo fotos nuevas; una foto ya guardada se deja como está."""
    foto = formulario.cleaned_data.get("foto")
    if foto and hasattr(foto, "content_type"):
        return procesar_foto(foto)
    return foto


def _coordenada(valor, minimo, maximo, nombre):
    if valor in (None, ""):
        return None
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        raise forms.ValidationError(f"La {nombre} no es un número válido.")
    if not numero.is_finite() or not (minimo <= numero <= maximo):
        raise forms.ValidationError(f"La {nombre} debe estar entre {minimo} y {maximo}.")
    return numero


class EventoQRForm(forms.ModelForm):
    class Meta:
        model = EventoQR
        fields = ["mascota", "propietario", "latitud", "longitud", "notas"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        v.atributos(self.fields["latitud"], min=-90, max=90, step="any")
        v.atributos(self.fields["longitud"], min=-180, max=180, step="any")
        v.estilos_bootstrap(self)

    def clean_latitud(self):
        valor = _coordenada(self.cleaned_data.get("latitud"), -90, 90, "latitud")
        return float(valor) if valor is not None else None

    def clean_longitud(self):
        valor = _coordenada(self.cleaned_data.get("longitud"), -180, 180, "longitud")
        return float(valor) if valor is not None else None

    def clean_notas(self):
        return v.texto_largo(self.cleaned_data.get("notas"), "las notas", maximo=1000)


class PropietarioForm(forms.ModelForm):
    class Meta:
        model = Propietario
        fields = ["nombre", "email", "telefono", "direccion", "mostrar_contacto_publico", "recibir_avisos"]
        labels = {
            "nombre": "Nombre del propietario",
            "email": "Correo electrónico",
            "telefono": "Teléfono",
            "direccion": "Dirección",
        }
        widgets = {
            "direccion": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        v.atributos_nombre_persona(self.fields["nombre"])
        v.atributos(self.fields["email"], autocomplete="email", maxlength=254)
        v.atributos_telefono(self.fields["telefono"])
        v.atributos(self.fields["direccion"], maxlength=300, autocomplete="street-address")
        v.estilos_bootstrap(self)

    def clean_nombre(self):
        return v.nombre_persona(self.cleaned_data.get("nombre"))

    def clean_email(self):
        # Un correo ya registrado se acepta: la vista de registro reutiliza
        # al propietario existente en lugar de duplicarlo.
        return (self.cleaned_data.get("email") or "").strip().lower()

    def clean_telefono(self):
        return v.telefono(self.cleaned_data.get("telefono"))

    def clean_direccion(self):
        return v.texto_largo(self.cleaned_data.get("direccion"), "la dirección", maximo=300)

    def validate_unique(self):
        # La unicidad del correo la resuelve la vista (reutiliza o avisa).
        pass


CAMPOS_MASCOTA = [
    "nombre",
    "tipo",
    "raza",
    "fecha_nacimiento",
    "genero",
    "color",
    "estado_salud",
    "senas_particulares",
    "descripcion",
    "foto",
]

ETIQUETAS_MASCOTA = {
    "placa_qr": "Placa QR disponible",
    "nombre": "Nombre de la mascota",
    "tipo": "Tipo de mascota",
    "raza": "Raza o especie",
    "fecha_nacimiento": "Fecha de nacimiento",
    "genero": "Género",
    "color": "Color",
    "estado_salud": "Condiciones de salud",
    "senas_particulares": "Señas particulares",
    "descripcion": "Descripción",
    "foto": "Foto",
}


class DatosMascotaMixin:
    """Validaciones comunes al registrar y al editar una mascota."""

    def preparar_campos_mascota(self):
        self.fields["nombre"].required = True
        self.fields["tipo"].required = True
        v.atributos(
            self.fields["nombre"],
            minlength=2,
            maxlength=50,
            pattern=v.PATRON_NOMBRE_MASCOTA,
            data_patron_mensaje="Usa letras, números, espacios o guiones.",
        )
        for nombre in ("raza", "color"):
            v.atributos(
                self.fields[nombre],
                minlength=2,
                maxlength=100,
                pattern=v.PATRON_TEXTO_CORTO,
                data_patron_mensaje="Tiene símbolos que no se permiten.",
            )
        v.atributos_fecha_pasada(self.fields["fecha_nacimiento"])
        v.atributos(self.fields["estado_salud"], maxlength=500, rows=2)
        v.atributos(self.fields["senas_particulares"], maxlength=500, rows=2)
        v.atributos(self.fields["descripcion"], maxlength=1000, rows=3)
        v.atributos(self.fields["foto"], accept="image/jpeg,image/png,image/webp")

    def clean_nombre(self):
        return v.nombre_mascota(self.cleaned_data.get("nombre"))

    def clean_raza(self):
        return v.texto_corto(self.cleaned_data.get("raza"), "la raza")

    def clean_color(self):
        return v.texto_corto(self.cleaned_data.get("color"), "el color", minimo=3)

    def clean_fecha_nacimiento(self):
        return v.fecha_pasada(
            self.cleaned_data.get("fecha_nacimiento"), "La fecha de nacimiento", max_anios=40
        )

    def clean_estado_salud(self):
        return v.texto_largo(self.cleaned_data.get("estado_salud"), "las condiciones de salud", maximo=500)

    def clean_senas_particulares(self):
        return v.texto_largo(self.cleaned_data.get("senas_particulares"), "las señas particulares", maximo=500)

    def clean_descripcion(self):
        return v.texto_largo(self.cleaned_data.get("descripcion"), "la descripción", maximo=1000)

    def clean_foto(self):
        return limpiar_foto(self)


class MascotaForm(DatosMascotaMixin, forms.ModelForm):
    placa_qr = forms.ModelChoiceField(
        queryset=PlacaQR.objects.none(),
        label="Placa QR disponible",
        required=True,
        empty_label="Primero selecciona el tipo de mascota",
    )

    class Meta:
        model = Mascota
        fields = ["placa_qr"] + CAMPOS_MASCOTA
        labels = ETIQUETAS_MASCOTA
        widgets = {
            "fecha_nacimiento": forms.DateInput(attrs={"type": "date"}),
            "estado_salud": forms.Textarea(),
            "senas_particulares": forms.Textarea(),
            "descripcion": forms.Textarea(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Con prefix="mascota" el campo llega como "mascota-tipo";
        # add_prefix arma el nombre correcto.
        tipo = None
        if self.is_bound:
            tipo = self.data.get(self.add_prefix("tipo"))
        elif self.instance and self.instance.pk:
            tipo = self.instance.tipo

        if tipo:
            placas = PlacaQR.objects.filter(
                tipo_mascota=tipo, estado="Disponible", activo=True
            ).order_by("codigo")
            if self.instance and self.instance.pk and self.instance.placa_qr:
                placas = (
                    placas | PlacaQR.objects.filter(id=self.instance.placa_qr.id)
                ).distinct().order_by("codigo")
            self.fields["placa_qr"].queryset = placas
        else:
            self.fields["placa_qr"].queryset = PlacaQR.objects.none()

        self.preparar_campos_mascota()
        v.estilos_bootstrap(self)
        # Los campos se muestran con form-control en esta plantilla.
        for campo in ("placa_qr", "tipo", "genero"):
            self.fields[campo].widget.attrs["class"] = "form-control"

    def clean(self):
        cleaned_data = super().clean()
        tipo = cleaned_data.get("tipo")
        placa_qr = cleaned_data.get("placa_qr")

        if tipo and placa_qr:
            if placa_qr.tipo_mascota != tipo:
                raise forms.ValidationError(
                    "La placa QR seleccionada no corresponde al tipo de mascota."
                )
            es_placa_actual = (
                self.instance
                and self.instance.pk
                and self.instance.placa_qr
                and self.instance.placa_qr.id == placa_qr.id
            )
            if not es_placa_actual and (placa_qr.estado != "Disponible" or not placa_qr.activo):
                raise forms.ValidationError("La placa QR seleccionada ya no está disponible.")

        return cleaned_data


class MascotaActualizarForm(DatosMascotaMixin, forms.ModelForm):
    class Meta:
        model = Mascota
        fields = CAMPOS_MASCOTA
        labels = ETIQUETAS_MASCOTA
        widgets = {
            "fecha_nacimiento": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "estado_salud": forms.Textarea(),
            "senas_particulares": forms.Textarea(),
            "descripcion": forms.Textarea(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.preparar_campos_mascota()
        v.estilos_bootstrap(self)
        for campo in ("tipo", "genero"):
            self.fields[campo].widget.attrs["class"] = "form-control"


class GenerarPlacasQRForm(forms.Form):
    tipo_mascota = forms.ChoiceField(choices=TIPO_MASCOTA_CHOICES, label="Tipo de mascota")
    cantidad = forms.IntegerField(
        min_value=1,
        max_value=300,
        label="Cantidad de placas a generar",
        help_text="Puedes generar de 1 a 300 placas por vez.",
        error_messages={
            "min_value": "Genera al menos 1 placa.",
            "max_value": "Puedes generar hasta 300 placas por vez.",
        },
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({"class": "form-control"})


# --------------------------------------------------------------------------
# Ficha médica y modo extraviada (los usa el equipo)
# --------------------------------------------------------------------------
class FichaMedicaForm(forms.ModelForm):
    class Meta:
        model = Mascota
        fields = [
            "esterilizada",
            "alergias",
            "medicamentos",
            "estado_salud",
            "veterinario_nombre",
            "veterinario_telefono",
        ]
        labels = {
            "esterilizada": "¿Está esterilizada?",
            "estado_salud": "Otras condiciones de salud",
        }
        widgets = {
            "alergias": forms.Textarea(attrs={"rows": 2}),
            "medicamentos": forms.Textarea(attrs={"rows": 2}),
            "estado_salud": forms.Textarea(attrs={"rows": 2}),
        }
        help_texts = {
            "alergias": "Alimentos o medicamentos a los que es alérgica.",
            "medicamentos": "Nombre y cada cuándo, para que quien la cuide no la deje sin su dosis.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre in ("alergias", "medicamentos", "estado_salud"):
            v.atributos(self.fields[nombre], maxlength=500)
        v.atributos(
            self.fields["veterinario_nombre"],
            minlength=3,
            maxlength=150,
            pattern=v.PATRON_TEXTO_CORTO,
            data_patron_mensaje="Tiene símbolos que no se permiten.",
        )
        v.atributos_telefono(self.fields["veterinario_telefono"])
        v.estilos_bootstrap(self)

    def clean_alergias(self):
        return v.texto_largo(self.cleaned_data.get("alergias"), "las alergias", maximo=500)

    def clean_medicamentos(self):
        return v.texto_largo(self.cleaned_data.get("medicamentos"), "los medicamentos", maximo=500)

    def clean_estado_salud(self):
        return v.texto_largo(self.cleaned_data.get("estado_salud"), "las condiciones de salud", maximo=500)

    def clean_veterinario_nombre(self):
        return v.texto_corto(
            self.cleaned_data.get("veterinario_nombre"), "el veterinario o clínica", minimo=3, maximo=150
        )

    def clean_veterinario_telefono(self):
        return v.telefono(self.cleaned_data.get("veterinario_telefono"), obligatorio=False)

    def clean(self):
        datos = super().clean()
        if datos.get("veterinario_telefono") and not datos.get("veterinario_nombre"):
            self.add_error("veterinario_nombre", "Escribe el nombre del veterinario o la clínica de ese teléfono.")
        return datos


class VacunaForm(forms.ModelForm):
    class Meta:
        model = Vacuna
        fields = ["nombre", "fecha_aplicacion", "proxima_dosis"]
        widgets = {
            "fecha_aplicacion": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "proxima_dosis": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        v.atributos(
            self.fields["nombre"],
            minlength=2,
            maxlength=100,
            pattern=v.PATRON_TEXTO_CORTO,
            placeholder="Antirrábica, múltiple…",
            data_patron_mensaje="Tiene símbolos que no se permiten.",
        )
        v.atributos_fecha_pasada(self.fields["fecha_aplicacion"])
        v.estilos_bootstrap(self)

    def clean_nombre(self):
        return v.texto_corto(self.cleaned_data.get("nombre"), "el nombre de la vacuna", obligatorio=True)

    def clean_fecha_aplicacion(self):
        return v.fecha_pasada(self.cleaned_data.get("fecha_aplicacion"), "La fecha de aplicación", max_anios=40)

    def clean(self):
        datos = super().clean()
        aplicada = datos.get("fecha_aplicacion")
        proxima = datos.get("proxima_dosis")
        if aplicada and proxima and proxima <= aplicada:
            self.add_error("proxima_dosis", "La próxima dosis debe ser después de la fecha de aplicación.")
        return datos


VacunaFormSet = inlineformset_factory(
    Mascota, Vacuna, form=VacunaForm, extra=1, can_delete=True, max_num=30, validate_max=True
)


class ExtravioForm(forms.ModelForm):
    class Meta:
        model = Mascota
        fields = ["mensaje_extravio"]
        widgets = {"mensaje_extravio": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        v.atributos(
            self.fields["mensaje_extravio"],
            maxlength=500,
            placeholder="Se perdió el 24 de diciembre cerca del mercado de la colonia Centro. Es miedosa: no la persigas.",
        )
        v.estilos_bootstrap(self)

    def clean_mensaje_extravio(self):
        return v.texto_largo(self.cleaned_data.get("mensaje_extravio"), "el mensaje", maximo=500)


# --------------------------------------------------------------------------
# Formularios públicos
# --------------------------------------------------------------------------
class ReporteMascotaEncontradaForm(forms.ModelForm):
    class Meta:
        model = ReporteMascotaEncontrada
        fields = [
            "nombre_reportante",
            "telefono_reportante",
            "mensaje",
            "referencia_ubicacion",
            "latitud",
            "longitud",
        ]
        labels = {
            "nombre_reportante": "Tu nombre",
            "telefono_reportante": "Teléfono de contacto",
            "mensaje": "Mensaje",
            "referencia_ubicacion": "Referencia del lugar",
        }
        widgets = {
            "mensaje": forms.Textarea(attrs={"rows": 4}),
            "referencia_ubicacion": forms.Textarea(attrs={"rows": 3}),
            "latitud": forms.HiddenInput(),
            "longitud": forms.HiddenInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["nombre_reportante"].required = False
        self.fields["telefono_reportante"].required = False
        self.fields["mensaje"].required = True
        self.fields["referencia_ubicacion"].required = False
        self.fields["latitud"].required = False
        self.fields["longitud"].required = False

        v.atributos(
            self.fields["nombre_reportante"],
            minlength=2,
            maxlength=100,
            pattern=v.PATRON_NOMBRE_PERSONA,
            autocomplete="name",
            data_patron_mensaje="Usa solo letras, espacios, puntos y guiones.",
        )
        v.atributos_telefono(self.fields["telefono_reportante"])
        v.atributos(
            self.fields["mensaje"],
            minlength=10,
            maxlength=1000,
            placeholder="Dónde la viste, cómo está, si la tienes contigo…",
        )
        v.atributos(self.fields["referencia_ubicacion"], maxlength=500)
        for nombre, campo in self.fields.items():
            if nombre not in ("latitud", "longitud"):
                campo.widget.attrs["class"] = "form-control"

    def clean_nombre_reportante(self):
        return v.nombre_persona(
            self.cleaned_data.get("nombre_reportante"), obligatorio=False, minimo=2
        )

    def clean_telefono_reportante(self):
        return v.telefono(self.cleaned_data.get("telefono_reportante"), obligatorio=False)

    def clean_mensaje(self):
        return v.texto_largo(self.cleaned_data.get("mensaje"), "el mensaje", minimo=10, maximo=1000, obligatorio=True)

    def clean_referencia_ubicacion(self):
        return v.texto_largo(self.cleaned_data.get("referencia_ubicacion"), "la referencia", maximo=500)

    def clean_latitud(self):
        return _coordenada(self.cleaned_data.get("latitud"), -90, 90, "latitud")

    def clean_longitud(self):
        return _coordenada(self.cleaned_data.get("longitud"), -180, 180, "longitud")

    def clean(self):
        datos = super().clean()
        tiene_lat = datos.get("latitud") is not None
        tiene_lon = datos.get("longitud") is not None
        if tiene_lat != tiene_lon:
            datos["latitud"] = None
            datos["longitud"] = None
        return datos


class ActualizarReporteMascotaForm(forms.ModelForm):
    class Meta:
        model = ReporteMascotaEncontrada
        fields = ["estado_reporte", "resultado_reporte", "observaciones_cierre"]
        labels = {
            "estado_reporte": "Estado del reporte",
            "resultado_reporte": "Resultado del reporte",
            "observaciones_cierre": "¿Qué pasó con el reporte?",
        }
        widgets = {"observaciones_cierre": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        v.atributos(self.fields["observaciones_cierre"], maxlength=1000)
        for field in self.fields.values():
            field.widget.attrs.update({"class": "form-control"})

    def clean_observaciones_cierre(self):
        return v.texto_largo(self.cleaned_data.get("observaciones_cierre"), "las observaciones", maximo=1000)

    def clean(self):
        datos = super().clean()
        if datos.get("estado_reporte") == "Resuelto":
            if datos.get("resultado_reporte") in (None, "", "Sin definir"):
                self.add_error("resultado_reporte", "Para cerrar el reporte, elige cómo se resolvió.")
            if len(datos.get("observaciones_cierre") or "") < 10:
                self.add_error("observaciones_cierre", "Para cerrar el reporte, explica en al menos 10 caracteres qué pasó.")
        return datos


class ContactoForm(forms.ModelForm):
    # Campo trampa: invisible para las personas; los bots lo llenan.
    sitio_web = forms.CharField(required=False, label="Deja este campo vacío")

    class Meta:
        model = MensajeContacto
        fields = ["nombre", "correo", "telefono", "mensaje"]
        labels = {
            "nombre": "Tu nombre",
            "correo": "Tu correo",
            "telefono": "Teléfono (opcional)",
            "mensaje": "Mensaje",
        }
        widgets = {"mensaje": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        v.atributos_nombre_persona(self.fields["nombre"])
        v.atributos(self.fields["correo"], autocomplete="email", maxlength=254)
        v.atributos_telefono(self.fields["telefono"])
        v.atributos(self.fields["mensaje"], minlength=10, maxlength=2000)
        v.atributos(self.fields["sitio_web"], tabindex="-1", autocomplete="off")
        v.estilos_bootstrap(self)

    def clean_nombre(self):
        return v.nombre_persona(self.cleaned_data.get("nombre"))

    def clean_correo(self):
        return (self.cleaned_data.get("correo") or "").strip().lower()

    def clean_telefono(self):
        return v.telefono(self.cleaned_data.get("telefono"), obligatorio=False)

    def clean_mensaje(self):
        return v.texto_largo(self.cleaned_data.get("mensaje"), "el mensaje", minimo=10, maximo=2000, obligatorio=True)

    def clean_sitio_web(self):
        if self.cleaned_data.get("sitio_web"):
            raise forms.ValidationError("No se pudo enviar el mensaje.")
        return ""
