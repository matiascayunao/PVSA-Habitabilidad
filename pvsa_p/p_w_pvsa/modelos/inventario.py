from copy import copy

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, MaxValueValidator
from ..validaciones import CantidadesModeloMixin, MAX_CANTIDAD
from django.db import models, transaction
from django.db.models.deletion import ProtectedError
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils import timezone

from .estructura import Lugar
from .catalogos import TipoObjeto


class ConflictoInventario(ValidationError):
    pass


@receiver(pre_delete, sender="p_w_pvsa.ObjetoLugar")
def proteger_inventario_con_historicos(sender, instance, using, **kwargs):
    if instance.historicoobjeto.using(using).exists():
        raise ProtectedError("No se puede eliminar un inventario con históricos asociados.", [instance])


class ObjetoLugar(CantidadesModeloMixin, models.Model):
    campos_cantidades = {'cantidad': 1, 'cantidad_mala': 0, 'cantidad_pendiente': 0, 'minimo_operativo': 1}


    ESTADO = (

        ("B", "Todo bueno"),

        ("P", "Con pendientes"),

        ("M", "Con unidades malas"),

    )

    IMPORTANCIA = (

        (1, "Baja"),

        (2, "Media"),

        (3, "Alta / Crítica"),

    )

    cantidad = models.SmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_CANTIDAD)])

    estado = models.CharField(

        max_length=1,

        choices=ESTADO,

        default="B",

    )

    detalle = models.CharField(

        max_length=200,

        blank=True,

    )

    fecha = models.DateField(

        auto_now_add=True,

    )

    importancia = models.PositiveSmallIntegerField(

        default=1,

        choices=IMPORTANCIA,

    )

    cantidad_mala = models.SmallIntegerField(default=0, validators=[MinValueValidator(0), MaxValueValidator(MAX_CANTIDAD)])

    cantidad_pendiente = models.SmallIntegerField(default=0, validators=[MinValueValidator(0), MaxValueValidator(MAX_CANTIDAD)])

    minimo_operativo = models.SmallIntegerField(default=1, help_text="Cantidad mínima que debe estar funcionando para considerar aceptable este objeto.", validators=[MinValueValidator(1), MaxValueValidator(MAX_CANTIDAD)])

    lugar = models.ForeignKey(

        Lugar,

        verbose_name="lugar",

        on_delete=models.RESTRICT,

        related_name="objetos_lugar",

        null=True,

        blank=True,

    )

    tipo_de_objeto = models.ForeignKey(

        TipoObjeto,

        verbose_name="tipo de objeto",

        on_delete=models.RESTRICT,

        related_name="objetos_lugar",

        null=True,

        blank=True,

    )

    def __str__(self):

        if self.lugar:

            lugar_txt = (

                f"{self.lugar.nombre_del_lugar} | "

                f"Piso {self.lugar.piso.piso} | "

                f"{self.lugar.piso.ubicacion.ubicacion}"

            )

        else:

            lugar_txt = "Sin lugar asignado"

        variante_txt = str(self.tipo_de_objeto) if self.tipo_de_objeto else "Sin variante asignada"

        return (
            f"{variante_txt} "

            f"en {lugar_txt} "

            f"(total {self.cantidad}, "

            f"condición {self.get_estado_display()})"

        )

    @property

    def cantidad_buena(self):

        cantidad = self.cantidad or 0

        malas = self.cantidad_mala or 0

        pendientes = self.cantidad_pendiente or 0

        buenas = cantidad - malas - pendientes

        return max(buenas, 0)

    @property

    def unidades_funcionales_equivalentes(self):

        cantidad = self.cantidad or 0

        malas = self.cantidad_mala or 0

        pendientes = self.cantidad_pendiente or 0

        equivalentes = (

            cantidad

            - malas

            - (pendientes * 0.5)

        )

        return max(equivalentes, 0)

    @property

    def operatividad_objeto(self):

        cantidad = self.cantidad or 0

        if cantidad <= 0:

            return 0.0

        minimo = self.minimo_operativo or 1

        if minimo < 1:

            minimo = 1

        if minimo > cantidad:

            minimo = cantidad

        funcionales = (

            self.unidades_funcionales_equivalentes

        )

        if funcionales <= 0:

            return 0.0

        if funcionales < minimo:

            resultado = (

                funcionales / minimo

            ) * 50

            return round(resultado, 1)

        if cantidad == minimo:

            resultado = (

                funcionales / cantidad

            ) * 100

            return round(resultado, 1)

        resultado = 50 + (

            (

                funcionales - minimo

            )

            /

            (

                cantidad - minimo

            )

        ) * 50

        resultado = min(resultado, 100)

        return round(resultado, 1)

    @staticmethod

    def calcular_estado(

        cantidad_mala,

        cantidad_pendiente,

    ):

        cantidad_mala = cantidad_mala or 0

        cantidad_pendiente = cantidad_pendiente or 0

        if cantidad_mala > 0:

            return "M"

        if cantidad_pendiente > 0:

            return "P"

        return "B"

    def actualizar_estado_automatico(self):

        self.estado = self.calcular_estado(

            self.cantidad_mala,

            self.cantidad_pendiente,

        )

    def clean(self):
        super().clean()
        if self.lugar_id and self.tipo_de_objeto_id:
            if type(self).objects.filter(lugar_id=self.lugar_id, tipo_de_objeto_id=self.tipo_de_objeto_id).exclude(pk=self.pk).exists():
                raise ValidationError({"tipo_de_objeto": "Esta variante ya está registrada en este lugar."})

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["lugar", "tipo_de_objeto"],
                name="pvsa_inventario_lugar_variante_unico",
            ),
        ]

    def estado_edicion(self):
        return {
            "campos": {
                campo.attname: campo.value_to_string(self)
                for campo in self._meta.concrete_fields
            },
            "historico": self.historicoobjeto.order_by("-pk").values_list("pk", flat=True).first(),
        }

    @classmethod
    def from_db(cls, db, field_names, values):
        instancia = super().from_db(db, field_names, values)
        instancia._valores_cargados = dict(zip(field_names, values))
        return instancia

    def _recordar_guardado(self, campos=None):
        valores = getattr(self, "_valores_cargados", {}).copy()
        for campo in self._meta.concrete_fields:
            if campos is None or campo.name in campos or campo.attname in campos:
                if campo.attname in self.__dict__:
                    valores[campo.attname] = self.__dict__[campo.attname]
        self._valores_cargados = valores
        self.__dict__.pop("_estado_original_formulario", None)

    def refresh_from_db(self, using=None, fields=None, from_queryset=None):
        super().refresh_from_db(using=using, fields=fields, from_queryset=from_queryset)
        self._recordar_guardado(fields)

    @transaction.atomic
    def save(self, *args, **kwargs):

        anterior = None

        if self.pk:

            anterior = ObjetoLugar.objects.select_for_update().filter(

                pk=self.pk

            ).first()

        campos_actualizados = kwargs.get("update_fields")
        if campos_actualizados is not None:
            campos_actualizados = set(campos_actualizados)
            kwargs["update_fields"] = campos_actualizados
        valores = getattr(self, "_valores_cargados", {})
        referencia = getattr(self, "_estado_original_formulario", None)
        if referencia is not None and (
            anterior is None or anterior.estado_edicion() != referencia
        ):
            raise ConflictoInventario("El formulario corresponde a una versión anterior del inventario.")
        if anterior is not None:
            for campo in self._meta.concrete_fields:
                if campos_actualizados is not None and campo.name not in campos_actualizados and campo.attname not in campos_actualizados:
                    continue
                if campo.attname in valores and valores[campo.attname] != getattr(anterior, campo.attname):
                    raise ConflictoInventario("El inventario cambió mientras se guardaba.")
        if anterior is not None and campos_actualizados is not None:
            self.estado = self.calcular_estado(
                self.cantidad_mala if "cantidad_mala" in campos_actualizados else anterior.cantidad_mala,
                self.cantidad_pendiente if "cantidad_pendiente" in campos_actualizados else anterior.cantidad_pendiente,
            )
            if campos_actualizados & {"cantidad_mala", "cantidad_pendiente", "estado"}:
                campos_actualizados.add("estado")
        else:
            self.actualizar_estado_automatico()

        if anterior is not None and campos_actualizados is not None:
            efectivo = copy(self)
            for campo in self._meta.concrete_fields:
                if campo.name not in campos_actualizados and campo.attname not in campos_actualizados:
                    setattr(efectivo, campo.attname, getattr(anterior, campo.attname))
            efectivo.full_clean()
            for campo in self._meta.concrete_fields:
                if campo.name in campos_actualizados or campo.attname in campos_actualizados:
                    setattr(self, campo.attname, getattr(efectivo, campo.attname))
        else:
            self.full_clean()

        if anterior:

            campos_historicos = (
                "lugar_id", "tipo_de_objeto_id", "cantidad", "detalle", "importancia",
                "cantidad_mala", "cantidad_pendiente", "minimo_operativo",
            )
            campos_actualizados = kwargs.get("update_fields")
            hubo_cambio = any(
                getattr(anterior, campo) != getattr(self, campo)
                for campo in campos_historicos
                if campos_actualizados is None
                or campo in campos_actualizados
                or campo.removesuffix("_id") in campos_actualizados
            )

            if hubo_cambio:

                estado_anterior = (

                    self.calcular_estado(

                        anterior.cantidad_mala,

                        anterior.cantidad_pendiente,

                    )

                )

                with transaction.atomic():

                    super().save(

                        *args,

                        **kwargs,

                    )

                    HistoricoObjeto.objects.create(

                        objeto_del_lugar=self,
                        variante_anterior=HistoricoObjeto.capturar_variante(anterior),

                        cantidad_anterior=(

                            anterior.cantidad

                        ),

                        estado_anterior=(

                            estado_anterior

                        ),

                        detalle_anterior=(

                            anterior.detalle or ""

                        ),

                        fecha_anterior=(

                            anterior.fecha

                        ),

                        importancia_anterior=(

                            anterior.importancia

                        ),

                        cantidad_mala_anterior=(

                            anterior.cantidad_mala

                        ),

                        cantidad_pendiente_anterior=(

                            anterior.cantidad_pendiente

                        ),

                        minimo_operativo_anterior=(

                            anterior.minimo_operativo

                        ),

                    )

                self._recordar_guardado(kwargs.get("update_fields"))
                return

        super().save(

            *args,

            **kwargs,

        )
        self._recordar_guardado(kwargs.get("update_fields"))


class HistoricoObjeto(CantidadesModeloMixin, models.Model):
    campos_cantidades = {'cantidad_anterior': 1, 'cantidad_mala_anterior': 0, 'cantidad_pendiente_anterior': 0, 'minimo_operativo_anterior': 1}


    variante_anterior = models.JSONField(null=True, blank=True, editable=False)

    ESTADO = ObjetoLugar.ESTADO

    importancia_anterior = (

        models.PositiveSmallIntegerField(

            default=1,

            choices=ObjetoLugar.IMPORTANCIA,

        )

    )

    cantidad_mala_anterior = (

        models.SmallIntegerField(default=0, validators=[MinValueValidator(0), MaxValueValidator(MAX_CANTIDAD)])

    )

    cantidad_pendiente_anterior = (

        models.SmallIntegerField(default=0, validators=[MinValueValidator(0), MaxValueValidator(MAX_CANTIDAD)])

    )

    minimo_operativo_anterior = (

        models.SmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(MAX_CANTIDAD)])

    )

    objeto_del_lugar = models.ForeignKey(

        ObjetoLugar,

        verbose_name="objeto del lugar",

        on_delete=models.CASCADE,

        related_name="historicoobjeto",

    )

    cantidad_anterior = (

        models.SmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_CANTIDAD)])

    )

    estado_anterior = models.CharField(

        max_length=1,

        choices=ESTADO,

    )

    detalle_anterior = models.CharField(

        max_length=200,

        blank=True,

    )

    fecha_anterior = models.DateField()

    @staticmethod
    def capturar_variante(inventario):
        datos = {
            "version": 1,
            "lugar_id": inventario.lugar_id,
            "fecha_registro": timezone.now().isoformat(),
        }
        lugar = Lugar.objects.select_related("piso__ubicacion__sector").filter(pk=inventario.lugar_id).first()
        if lugar is not None:
            datos["lugar"] = {
                "id": lugar.pk, "nombre": lugar.nombre_del_lugar,
                "piso_id": lugar.piso_id, "piso": lugar.piso.piso,
                "ubicacion_id": lugar.piso.ubicacion_id, "ubicacion": lugar.piso.ubicacion.ubicacion,
                "sector_id": lugar.piso.ubicacion.sector_id, "sector": lugar.piso.ubicacion.sector.sector,
            }
        variante = TipoObjeto.objects.select_related("objeto__objeto_categoria").filter(
            pk=inventario.tipo_de_objeto_id,
        ).first()
        if variante is None:
            return {**datos, "variante_id": None}
        objeto = variante.objeto
        return {
            **datos,
            "variante_id": variante.pk,
            "objeto_id": objeto.pk,
            "objeto": objeto.nombre_del_objeto,
            "categoria_id": objeto.objeto_categoria_id,
            "categoria": objeto.objeto_categoria.nombre_de_categoria,
            "marca": variante.marca,
            "material": variante.material,
        }

    @property
    def identidad_lugar_origen(self):
        datos = self.variante_anterior or {}
        lugar_id = datos.get("lugar_id")
        lugar = datos.get("lugar") if isinstance(datos.get("lugar"), dict) else {}
        if (lugar_id is not None and lugar.get("id") == lugar_id and lugar.get("nombre")
                and all(campo in lugar for campo in ("piso", "ubicacion", "sector"))):
            return (f"{lugar['nombre']} · Piso {lugar['piso']} · "
                    f"{lugar['ubicacion']} · {lugar['sector']} [lugar {lugar_id}]")
        if lugar_id is not None:
            return f"Lugar histórico ID {lugar_id} (nombre y ubicación no registrados)"
        return "Origen histórico no registrado"

    @property
    def identidad_variante(self):
        if self.variante_anterior is None:
            return "Identidad de variante desconocida"
        if self.variante_anterior.get("variante_id") is None:
            return "Sin variante asignada"
        datos = self.variante_anterior
        return (
            f"{datos['objeto']} ({datos['categoria']}) - "
            f"{datos.get('marca') or 'Sin marca'} · "
            f"{datos.get('material') or 'Sin material'} "
            f"[variante {datos['variante_id']}]"
        )

    @transaction.atomic
    def save(self, *args, **kwargs):
        if self._state.adding:
            if self.variante_anterior is None:
                inventario = ObjetoLugar.objects.select_for_update().get(
                    pk=self.objeto_del_lugar_id,
                )
                self.variante_anterior = self.capturar_variante(inventario)
                self.variante_anterior.pop("lugar_id", None)
                self.variante_anterior.pop("lugar", None)
        else:
            anterior = type(self).objects.get(pk=self.pk)
            if self.variante_anterior != anterior.variante_anterior:
                raise ValidationError("La identidad de la variante histórica es inmutable.")
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        obj = self.objeto_del_lugar
        if obj and obj.lugar:
            lugar_txt = (
                f"{obj.lugar.nombre_del_lugar} | "
                f"Piso {obj.lugar.piso.piso} | "
                f"{obj.lugar.piso.ubicacion.ubicacion}"
            )
        else:
            lugar_txt = "Sin lugar asignado"
        return (

            f"Histórico de {self.identidad_variante} "

            f"en {lugar_txt} "

            f"(total ant. "

            f"{self.cantidad_anterior}, "

            f"condición ant. "

            f"{self.get_estado_anterior_display()}, "

            f"fecha "

            f"{self.fecha_anterior.strftime('%d/%m/%Y')})"

        )
