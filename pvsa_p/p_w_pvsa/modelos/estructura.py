import uuid
from ..normalizacion import ClaveNombre, NombreUnicoMixin, clave_nombre, nombres_equivalentes

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.backends.signals import connection_created
from django.db.utils import NotSupportedError


def clave_normalizada(valor):
    return " ".join((valor or "").split()).casefold()


def registrar_clave_sqlite(sender, connection, **kwargs):
    if connection.vendor == "sqlite":
        connection.connection.create_function("PVSA_CLAVE", 1, clave_normalizada, deterministic=True)
        connection.connection.create_function("PVSA_NOMBRE", 1, clave_nombre, deterministic=True)


connection_created.connect(registrar_clave_sqlite, dispatch_uid="pvsa_clave_sqlite", weak=False)


class ClaveNormalizada(models.Func):
    function = "PVSA_CLAVE"
    arity = 1
    output_field = models.CharField()

    def as_sql(self, compiler, connection, **extra_context):
        if connection.vendor != "sqlite":
            raise NotSupportedError("La unicidad normalizada de PVSA requiere SQLite.")
        return super().as_sql(compiler, connection, **extra_context)


class Sector(NombreUnicoMixin, models.Model):
    campo_nombre = 'sector'

    class Meta:
        constraints = [models.UniqueConstraint(ClaveNombre('sector'), name='pvsa_sector_nombre_unico')]


    sector = models.CharField(max_length=100, unique=True)

    def __str__(self):

        return self.sector


class Ubicacion(models.Model):

    ubicacion = models.CharField(max_length=100, unique=True)

    sector = models.ForeignKey(

        Sector,

        verbose_name="sector",

        on_delete=models.RESTRICT,

    )

    def clean(self):
        super().clean()
        if self.sector_id and self.ubicacion and nombres_equivalentes(
            type(self).objects.filter(sector_id=self.sector_id), 'ubicacion', self.ubicacion,
        ).exclude(pk=self.pk).exists():
            raise ValidationError({'ubicacion': 'Ya existe una ubicación equivalente en este sector.'})
        if self.ubicacion and type(self).objects.filter(ubicacion=self.ubicacion).exclude(pk=self.pk).exists():
            raise ValidationError({'ubicacion': 'Ya existe una ubicación con ese nombre en otro sector; actualmente los nombres exactos deben ser únicos.'})

    @transaction.atomic
    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self):

        return f"{self.ubicacion} | Sector: {self.sector.sector}"


class Piso(models.Model):

    piso = models.SmallIntegerField()

    ubicacion = models.ForeignKey(

        Ubicacion,

        verbose_name="ubicacion",

        on_delete=models.RESTRICT,

    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ubicacion", "piso"], name="pvsa_piso_ubicacion_unico"),
        ]

    def clean(self):
        super().clean()
        if self.ubicacion_id and self.piso is not None and type(self).objects.filter(
            ubicacion_id=self.ubicacion_id, piso=self.piso,
        ).exclude(pk=self.pk).exists():
            raise ValidationError({"piso": "Este piso ya existe en la ubicación seleccionada."})

    def __str__(self):

        return f"Piso {self.piso} | {self.ubicacion.ubicacion}"


class TipoLugar(NombreUnicoMixin, models.Model):
    campo_nombre = 'tipo_de_lugar'

    class Meta:
        constraints = [models.UniqueConstraint(ClaveNombre('tipo_de_lugar'), name='pvsa_tipo_lugar_nombre_unico')]


    revision_habituales = models.PositiveBigIntegerField(default=0, editable=False)

    tipo_de_lugar = models.CharField(

        max_length=100,

        unique=True,

    )

    def __str__(self):

        return self.tipo_de_lugar


class Lugar(models.Model):

    nombre_del_lugar = models.CharField(max_length=100)

    piso = models.ForeignKey(

        Piso,

        verbose_name="piso",

        on_delete=models.RESTRICT,

    )

    lugar_tipo_lugar = models.ForeignKey(

        TipoLugar,

        verbose_name="tipo de lugar",

        on_delete=models.RESTRICT,

    )

    qr_token = models.UUIDField(

        default=uuid.uuid4,

        unique=True,

        editable=False,

        verbose_name="token QR",

    )

    qr_activo = models.BooleanField(

        default=False,

        editable=False,

        verbose_name="QR activo",

    )

    visibilidad_qr = models.CharField(

        max_length=10,

        choices=[

            ("privado", "Privado: requiere iniciar sesión"),

            ("publico", "Público: permite reportar sin cuenta"),

        ],

        default="privado",

        editable=False,

        verbose_name="visibilidad del QR",

    )

    es_area_comun = models.BooleanField(

        default=False,

        verbose_name="¿Es un área común?",

        help_text=(

            "Ejemplo: baños, comedores y vestidores. "

            "Al crear el lugar, el QR será público "

            "automáticamente."

        ),

    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                models.F("piso"), ClaveNormalizada("nombre_del_lugar"),
                name="pvsa_lugar_piso_nombre_unico",
            ),
        ]

    def clean(self):
        super().clean()
        if self.piso_id and nombres_equivalentes(type(self).objects.filter(piso_id=self.piso_id), 'nombre_del_lugar', self.nombre_del_lugar).exclude(pk=self.pk).exists():
            raise ValidationError({"nombre_del_lugar": "Ya existe un lugar con este nombre en el piso seleccionado."})

    def save(self, *args, **kwargs):

        if self._state.adding:

            if self.es_area_comun:

                self.visibilidad_qr = "publico"

            else:

                self.visibilidad_qr = "privado"

            self.qr_activo = True

        super().save(*args, **kwargs)

    def __str__(self):

        return (

            f"{self.nombre_del_lugar} | "

            f"Piso {self.piso.piso} | "

            f"{self.piso.ubicacion.ubicacion}"

        )

    @property

    def operatividad_lugar(self):

        objetos = list(self.objetos_lugar.all())

        if not objetos:

            return 100.0

        suma_ponderada = 0

        suma_importancias = 0

        for obj in objetos:

            importancia = obj.importancia or 1

            suma_ponderada += (

                obj.operatividad_objeto * importancia

            )

            suma_importancias += importancia

        if suma_importancias == 0:

            return 100.0

        return round(

            suma_ponderada / suma_importancias,

            1,

        )
