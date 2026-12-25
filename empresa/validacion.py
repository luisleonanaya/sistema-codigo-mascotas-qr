"""Reglas de validación compartidas por los formularios.

Cada regla se aplica en el servidor (siempre) y, cuando se puede, también
se copia al HTML (required, minlength, pattern, max...) para que el
navegador avise antes de enviar. El script static/empresa/js/validacion.js
muestra esos avisos en español.
"""

import re
from datetime import date

from django import forms
from django.utils import timezone

LETRAS = "A-Za-zÁÉÍÓÚÜáéíóúüÑñ"

# Los patrones también van al atributo pattern del HTML, que los navegadores
# leen con la bandera "v": dentro de [] hay que escapar ( ) / y -.

# Nombres de personas: letras, espacios, punto, apóstrofo y guion.
PATRON_NOMBRE_PERSONA = rf"[{LETRAS}][{LETRAS} .'\-]*"
# Nombres de mascotas: también números (p. ej. "R2", "Firulais 2").
PATRON_NOMBRE_MASCOTA = rf"[{LETRAS}0-9][{LETRAS}0-9 .'\-]*"
# Teléfono escrito con espacios, guiones, paréntesis o +.
PATRON_TELEFONO = r"[0-9+\(\) \-]{10,20}"
# Textos cortos descriptivos (raza, color, vacuna, clínica).
PATRON_TEXTO_CORTO = rf"[{LETRAS}0-9][{LETRAS}0-9 .,'\(\)\/#&\-]*"


def _cumple(patron, valor):
    return re.fullmatch(patron, valor) is not None


def nombre_persona(valor, obligatorio=True, minimo=3, maximo=100):
    valor = " ".join((valor or "").split())
    if not valor:
        if obligatorio:
            raise forms.ValidationError("Escribe el nombre.")
        return valor
    if len(valor) < minimo:
        raise forms.ValidationError(f"El nombre debe tener al menos {minimo} letras.")
    if len(valor) > maximo:
        raise forms.ValidationError(f"El nombre no puede pasar de {maximo} caracteres.")
    if not _cumple(PATRON_NOMBRE_PERSONA, valor):
        raise forms.ValidationError("El nombre solo puede tener letras, espacios, puntos y guiones.")
    return valor


def nombre_mascota(valor):
    valor = " ".join((valor or "").split())
    if len(valor) < 2:
        raise forms.ValidationError("El nombre de la mascota debe tener al menos 2 caracteres.")
    if len(valor) > 50:
        raise forms.ValidationError("El nombre de la mascota no puede pasar de 50 caracteres.")
    if not _cumple(PATRON_NOMBRE_MASCOTA, valor):
        raise forms.ValidationError("El nombre solo puede tener letras, números, espacios y guiones.")
    return valor


def texto_corto(valor, campo, minimo=2, maximo=100, obligatorio=False):
    valor = " ".join((valor or "").split())
    if not valor:
        if obligatorio:
            raise forms.ValidationError(f"Escribe {campo}.")
        return valor
    if len(valor) < minimo:
        raise forms.ValidationError(f"Escribe al menos {minimo} caracteres en {campo}.")
    if len(valor) > maximo:
        raise forms.ValidationError(f"{campo.capitalize()} no puede pasar de {maximo} caracteres.")
    if not _cumple(PATRON_TEXTO_CORTO, valor):
        raise forms.ValidationError(f"Revisa {campo}: tiene símbolos que no se permiten.")
    return valor


def texto_largo(valor, campo, minimo=0, maximo=1000, obligatorio=False):
    valor = (valor or "").strip()
    if not valor:
        if obligatorio:
            raise forms.ValidationError(f"Escribe {campo}.")
        return valor
    if len(valor) < minimo:
        raise forms.ValidationError(f"Escribe al menos {minimo} caracteres en {campo}.")
    if len(valor) > maximo:
        raise forms.ValidationError(f"{campo.capitalize()} no puede pasar de {maximo} caracteres.")
    return valor


def telefono(valor, obligatorio=True):
    """Devuelve el teléfono solo con dígitos; los de México quedan a 10 dígitos."""
    valor = (valor or "").strip()
    if not valor:
        if obligatorio:
            raise forms.ValidationError("Escribe un teléfono.")
        return ""
    if not _cumple(r"[0-9+() \-]+", valor):
        raise forms.ValidationError("El teléfono solo puede tener números, espacios, guiones, paréntesis y +.")
    digitos = re.sub(r"\D", "", valor)
    if len(digitos) == 12 and digitos.startswith("52"):
        digitos = digitos[2:]
    elif len(digitos) == 13 and digitos.startswith("521"):
        digitos = digitos[3:]
    if len(digitos) < 10:
        raise forms.ValidationError("El teléfono debe tener 10 dígitos, por ejemplo 55 1234 5678.")
    if len(digitos) > 15:
        raise forms.ValidationError("El teléfono no puede tener más de 15 dígitos.")
    if len(set(digitos)) == 1:
        raise forms.ValidationError("Ese teléfono no parece real. Revísalo.")
    return digitos


def fecha_pasada(valor, campo="La fecha", max_anios=None):
    if not valor:
        return valor
    hoy = timezone.localdate()
    if valor > hoy:
        raise forms.ValidationError(f"{campo} no puede ser posterior a hoy.")
    if max_anios and valor < date(hoy.year - max_anios, 1, 1):
        raise forms.ValidationError(f"{campo} es de hace más de {max_anios} años. Revísala.")
    return valor


# --------------------------------------------------------------------------
# Atributos HTML para que el navegador valide antes de enviar
# --------------------------------------------------------------------------
def atributos(campo, **attrs):
    campo.widget.attrs.update({k.replace("_", "-"): v for k, v in attrs.items()})


def atributos_telefono(campo):
    # El tipo se cambia en el widget: como atributo saldría repetido.
    campo.widget.input_type = "tel"
    atributos(
        campo,
        inputmode="tel",
        autocomplete="tel",
        pattern=PATRON_TELEFONO,
        maxlength=20,
        data_patron_mensaje="Escribe 10 dígitos; puedes usar espacios o guiones.",
    )


def atributos_nombre_persona(campo, autocomplete="name"):
    atributos(
        campo,
        minlength=3,
        maxlength=100,
        pattern=PATRON_NOMBRE_PERSONA,
        autocomplete=autocomplete,
        data_patron_mensaje="Usa solo letras, espacios, puntos y guiones.",
    )


def atributos_fecha_pasada(campo):
    campo.widget.input_type = "date"
    campo.widget.format = "%Y-%m-%d"
    atributos(campo, max=timezone.localdate().isoformat())


def estilos_bootstrap(formulario):
    """Clase de Bootstrap según el tipo de campo."""
    for campo in formulario.fields.values():
        widget = campo.widget
        if isinstance(widget, forms.CheckboxInput):
            clase = "form-check-input"
        elif isinstance(widget, forms.Select):
            clase = "form-select"
        else:
            clase = "form-control"
        actual = widget.attrs.get("class", "")
        if clase not in actual.split():
            widget.attrs["class"] = f"{actual} {clase}".strip()
