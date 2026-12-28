from django.db import models
from django.utils.timezone import now
import uuid


TIPO_MASCOTA_CHOICES = [
    ("Perro", "Perro"),
    ("Gato", "Gato"),
    ("Otro", "Otro"),
]

GENERO_CHOICES = [
    ("Macho", "Macho"),
    ("Hembra", "Hembra"),
]

ESTADO_PLACA_CHOICES = [
    ("Disponible", "Disponible"),
    ("Asignada", "Asignada"),
]

class Propietario(models.Model):
    nombre = models.CharField(max_length=255)
    email = models.EmailField(unique=True)
    telefono = models.CharField(max_length=20)
    direccion = models.TextField(blank=True, null=True)

    # Oculto mientras la familia no pida lo contrario.
    mostrar_contacto_publico = models.BooleanField(
        default=False,
        verbose_name="Mostrar su nombre, correo y teléfono en el perfil público"
    )

    recibir_avisos = models.BooleanField(
        default=True,
        verbose_name="Recibir un correo cuando alguien escanee la placa o reporte a la mascota"
    )

    fecha_registro = models.DateTimeField(default=now)

    estado = models.CharField(
        max_length=20,
        choices=[
            ("Activo", "Activo"),
            ("Inactivo", "Inactivo"),
        ],
        default="Activo"
    )

    def __str__(self):
        return self.nombre

class PlacaQR(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    codigo = models.CharField(max_length=255, unique=True, blank=True)
    tipo_mascota = models.CharField(max_length=20, choices=TIPO_MASCOTA_CHOICES)
    estado = models.CharField(
        max_length=20,
        choices=ESTADO_PLACA_CHOICES,
        default="Disponible"
    )
    fecha_generacion = models.DateTimeField(default=now)
    activo = models.BooleanField(default=True)

    def save(self, *args, **kwargs):
        if not self.codigo:
            prefijo = self.tipo_mascota.upper()
            self.codigo = f"QR-{prefijo}-{str(self.id)[:8]}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.codigo} - {self.tipo_mascota} - {self.estado}"


class Mascota(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    propietario = models.ForeignKey(
        Propietario,
        on_delete=models.CASCADE,
        related_name="mascotas",
        null=True,
        blank=True
    )

    placa_qr = models.OneToOneField(
        PlacaQR,
        on_delete=models.PROTECT,
        related_name="mascota",
        null=True,
        blank=True
    )

    nombre = models.CharField(max_length=255, null=True, blank=True)
    tipo = models.CharField(max_length=20, choices=TIPO_MASCOTA_CHOICES, null=True, blank=True)
    raza = models.CharField("Raza o especie", max_length=100, blank=True, null=True)
    fecha_nacimiento = models.DateField(blank=True, null=True)
    genero = models.CharField(max_length=10, choices=GENERO_CHOICES, blank=True, null=True)
    color = models.CharField(max_length=100, blank=True, null=True)
    estado_salud = models.TextField(blank=True, null=True)
    senas_particulares = models.TextField(blank=True, null=True)
    descripcion = models.TextField(blank=True, null=True)
    foto = models.ImageField(upload_to="mascotas/", blank=True, null=True)
    fecha_registro = models.DateTimeField(default=now)
    estado = models.CharField(max_length=20, default="Activo")

    # Modo extraviada: el perfil público muestra un aviso en rojo y los
    # avisos de escaneo se marcan como urgentes.
    extraviada = models.BooleanField(default=False)
    extraviada_desde = models.DateTimeField(blank=True, null=True)
    mensaje_extravio = models.TextField(
        "Mensaje para quien la encuentre",
        blank=True,
        default="",
        help_text="Dónde y cuándo se perdió, si necesita un cuidado especial, etc. Lo ve cualquiera: no pongas teléfonos ni correos.",
    )

    # Ficha médica. Se muestra en el perfil público porque quien encuentra
    # a la mascota necesita saber de alergias o medicamentos.
    ESTERILIZADA_CHOICES = [("", "Sin dato"), ("Sí", "Sí"), ("No", "No")]
    esterilizada = models.CharField(
        max_length=2, choices=ESTERILIZADA_CHOICES, blank=True, default=""
    )
    alergias = models.TextField(blank=True, default="")
    medicamentos = models.TextField("Medicamentos que toma", blank=True, default="")
    veterinario_nombre = models.CharField("Veterinario o clínica", max_length=150, blank=True, default="")
    veterinario_telefono = models.CharField("Teléfono del veterinario", max_length=20, blank=True, default="")

    # Último aviso de cada tipo por un escaneo. Vive en la base para que la
    # cuenta sea una sola, aunque el servidor tenga varios procesos.
    ultimo_aviso_visita = models.DateTimeField(blank=True, null=True, editable=False)
    ultimo_aviso_ubicacion = models.DateTimeField(blank=True, null=True, editable=False)

    @property
    def tiene_ficha_medica(self):
        return bool(
            self.estado_salud
            or self.alergias
            or self.medicamentos
            or self.esterilizada
            or self.veterinario_nombre
            or self.veterinario_telefono
            or self.vacunas.exists()
        )

    @property
    def codigo_qr(self):
        if self.placa_qr:
            return self.placa_qr.codigo
        return "Sin placa asignada"

    def __str__(self):
        return f"{self.nombre} - {self.tipo}"


class EventoQR(models.Model):
    id = models.AutoField(primary_key=True)
    mascota = models.ForeignKey(Mascota, on_delete=models.CASCADE, related_name="eventos")
    propietario = models.ForeignKey(Propietario, on_delete=models.CASCADE, related_name="eventos")
    fecha_hora = models.DateTimeField(default=now)
    latitud = models.FloatField(blank=True, null=True)
    longitud = models.FloatField(blank=True, null=True)
    notas = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Evento {self.id} - Mascota: {self.mascota.nombre}"

class ReporteMascotaEncontrada(models.Model):
    ESTADO_REPORTE_CHOICES = [
        ("Pendiente", "Pendiente"),
        ("En seguimiento", "En seguimiento"),
        ("Resuelto", "Resuelto"),
    ]

    RESULTADO_REPORTE_CHOICES = [
        ("Sin definir", "Sin definir"),
        ("Mascota encontrada", "Mascota encontrada"),
        ("Falsa alarma", "Falsa alarma"),
        ("Reporte duplicado", "Reporte duplicado"),
        ("No localizada", "No localizada"),
        ("Otro", "Otro"),
    ]

    id = models.AutoField(primary_key=True)

    evento = models.ForeignKey(
        "EventoQR",
        on_delete=models.CASCADE,
        related_name="reportes",
        null=True,
        blank=True
    )

    mascota = models.ForeignKey(
        "Mascota",
        on_delete=models.CASCADE,
        related_name="reportes_encontrada",
        null=True,
        blank=True
    )

    administrador = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    nombre_reportante = models.CharField(
        max_length=150,
        blank=True,
        null=True
    )

    telefono_reportante = models.CharField(
        max_length=20,
        blank=True,
        null=True
    )

    medio_contacto = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    mensaje = models.TextField(
        blank=True,
        null=True
    )

    referencia_ubicacion = models.TextField(
        blank=True,
        null=True,
        help_text="Referencia manual del lugar donde se encontró la mascota."
    )

    latitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        blank=True,
        null=True
    )

    longitud = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        blank=True,
        null=True
    )

    fecha_reporte = models.DateTimeField(default=now)

    estado_reporte = models.CharField(
        max_length=30,
        choices=ESTADO_REPORTE_CHOICES,
        default="Pendiente"
    )

    resultado_reporte = models.CharField(
        max_length=40,
        choices=RESULTADO_REPORTE_CHOICES,
        default="Sin definir"
    )

    observaciones_cierre = models.TextField(
        blank=True,
        null=True,
        help_text="Notas del administrador sobre lo ocurrido con el reporte."
    )

    fecha_cierre = models.DateTimeField(
        blank=True,
        null=True
    )

    def tiene_ubicacion(self):
        return self.latitud is not None and self.longitud is not None

    def __str__(self):
        if self.mascota:
            return f"Reporte de {self.mascota.nombre} - {self.estado_reporte}"
        return f"Reporte {self.id} - {self.estado_reporte}"


class Vacuna(models.Model):
    mascota = models.ForeignKey(Mascota, on_delete=models.CASCADE, related_name="vacunas")
    nombre = models.CharField("Vacuna", max_length=100)
    fecha_aplicacion = models.DateField("Fecha de aplicación")
    proxima_dosis = models.DateField("Próxima dosis", blank=True, null=True)

    class Meta:
        ordering = ["-fecha_aplicacion"]

    def __str__(self):
        return f"{self.nombre} ({self.fecha_aplicacion:%d/%m/%Y})"


class Producto(models.Model):
    ESPECIE_CHOICES = [("Todas", "Todas"), ("Perro", "Perro"), ("Gato", "Gato")]
    FORMA_CHOICES = [
        ("redonda", "Placa redonda"),
        ("hueso", "Placa de hueso"),
        ("mini", "Placa mini"),
        ("collar", "Collar con placa"),
        ("repuesto", "Placa de repuesto"),
    ]

    nombre = models.CharField(max_length=120)
    descripcion = models.TextField()
    precio = models.DecimalField(max_digits=8, decimal_places=2)
    especie = models.CharField(max_length=10, choices=ESPECIE_CHOICES, default="Todas")
    forma = models.CharField(
        max_length=10,
        choices=FORMA_CHOICES,
        default="redonda",
        help_text="Define el dibujo que se muestra en la tienda.",
    )
    activo = models.BooleanField("Visible en la tienda", default=True)
    orden = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["orden", "nombre"]

    def __str__(self):
        return self.nombre


class MensajeContacto(models.Model):
    nombre = models.CharField(max_length=100)
    correo = models.EmailField()
    telefono = models.CharField(max_length=20, blank=True, default="")
    mensaje = models.TextField()
    fecha = models.DateTimeField(default=now)
    atendido = models.BooleanField(default=False)

    class Meta:
        ordering = ["-fecha"]
        verbose_name = "mensaje de contacto"
        verbose_name_plural = "mensajes de contacto"

    def __str__(self):
        return f"{self.nombre} ({self.fecha:%d/%m/%Y})"


class Aviso(models.Model):
    """Cola de avisos: un renglón por destinatario.

    Se guarda junto con lo que le da origen (un reporte, un escaneo), así que
    no se pierde si falla el correo o Telegram, o si el servidor se reinicia.
    Lo envía y lo reintenta empresa/cola.py.
    """

    CANAL_CHOICES = [("correo", "Correo"), ("telegram", "Telegram")]
    DESTINO_CHOICES = [
        ("familia", "Familia"),
        ("equipo", "Equipo"),
        ("comunidad", "Grupo de la comunidad"),
    ]
    ESTADO_CHOICES = [
        ("pendiente", "Pendiente"),
        ("enviado", "Enviado"),
        ("fallido", "Sin entregar"),
    ]

    canal = models.CharField(max_length=10, choices=CANAL_CHOICES)
    destino = models.CharField(max_length=10, choices=DESTINO_CHOICES)
    # Solo para correo. En Telegram el grupo se toma de la configuración.
    direccion = models.EmailField("correo", blank=True, default="")
    asunto = models.CharField(max_length=300)
    # Se borra al enviarlo: queda el registro de que salió, no los datos.
    cuerpo = models.TextField(blank=True, default="")

    mascota = models.ForeignKey(
        Mascota, on_delete=models.CASCADE, related_name="avisos", null=True, blank=True
    )
    reporte = models.ForeignKey(
        ReporteMascotaEncontrada,
        on_delete=models.CASCADE,
        related_name="avisos",
        null=True,
        blank=True,
    )

    estado = models.CharField(max_length=10, choices=ESTADO_CHOICES, default="pendiente")
    intentos = models.PositiveSmallIntegerField(default=0)
    creado = models.DateTimeField(default=now)
    proximo_intento = models.DateTimeField(default=now)
    enviado = models.DateTimeField(blank=True, null=True)
    error = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(
                fields=["canal", "proximo_intento"],
                condition=models.Q(estado="pendiente"),
                name="avisos_por_enviar",
            )
        ]

    def __str__(self):
        return f"{self.get_canal_display()} a {self.get_destino_display()}: {self.asunto}"
