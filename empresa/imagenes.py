"""Preparación de las fotos de mascotas antes de guardarlas.

Cada foto se vuelve a codificar desde cero: así se eliminan los metadatos
(ubicación GPS, modelo del teléfono, fecha) que muchos celulares guardan
dentro del archivo, se corrige la orientación y se reduce el tamaño.
"""

import uuid
from io import BytesIO

from django import forms
from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

EXTENSIONES_PERMITIDAS = (".jpg", ".jpeg", ".png", ".webp")
LIMITE_MB = 10
LADO_MAXIMO_PX = 1600
CALIDAD_JPEG = 85

# Evita imágenes descomunales que agotan la memoria del servidor.
Image.MAX_IMAGE_PIXELS = 50_000_000


def procesar_foto(archivo):
    """Valida la foto y devuelve una copia limpia en JPEG, lista para guardar."""
    nombre = (archivo.name or "").lower()
    if not nombre.endswith(EXTENSIONES_PERMITIDAS):
        raise forms.ValidationError("La foto debe ser JPG, JPEG, PNG o WEBP.")

    if archivo.size > LIMITE_MB * 1024 * 1024:
        raise forms.ValidationError(f"La foto no debe pesar más de {LIMITE_MB} MB.")

    try:
        archivo.seek(0)
        imagen = Image.open(archivo)
        imagen.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise forms.ValidationError("El archivo no es una imagen válida.")

    imagen = ImageOps.exif_transpose(imagen)

    if imagen.mode in ("RGBA", "LA", "P"):
        imagen = imagen.convert("RGBA")
        fondo = Image.new("RGB", imagen.size, (255, 255, 255))
        fondo.paste(imagen, mask=imagen.getchannel("A"))
        imagen = fondo
    else:
        imagen = imagen.convert("RGB")

    imagen.thumbnail((LADO_MAXIMO_PX, LADO_MAXIMO_PX), Image.Resampling.LANCZOS)

    salida = BytesIO()
    imagen.save(salida, format="JPEG", quality=CALIDAD_JPEG, optimize=True)

    # Nombre aleatorio: el nombre original puede contener datos personales.
    return ContentFile(salida.getvalue(), name=f"{uuid.uuid4().hex}.jpg")
