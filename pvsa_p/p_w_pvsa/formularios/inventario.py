from django import forms
from .cantidades import FormularioCantidadesMixin, validar_relaciones
from django.core import signing
from django.forms import ModelForm
from ..models import ObjetoLugar, HistoricoObjeto


class CrearObjetoLugar(FormularioCantidadesMixin, forms.ModelForm):
    class Meta:
        model = ObjetoLugar
        fields = [
            "tipo_de_objeto",
            "cantidad",
            "detalle",
            "importancia",
            "cantidad_mala",
            "cantidad_pendiente",
            "minimo_operativo",
        ]

        widgets = {
            "tipo_de_objeto": forms.Select(attrs={"class": "form-select"}),
            "cantidad": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
            "detalle": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Detalle u observación opcional",
                }
            ),
            "importancia": forms.Select(attrs={"class": "form-select"}),
            "cantidad_mala": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "cantidad_pendiente": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "minimo_operativo": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
        }

        labels = {
            "tipo_de_objeto": "Tipo de objeto",
            "cantidad": "Cantidad total",
            "detalle": "Detalle",
            "importancia": "Importancia",
            "cantidad_mala": "Unidades malas",
            "cantidad_pendiente": "Unidades pendientes",
            "minimo_operativo": "Mínimo operativo",
        }

        help_texts = {
            "cantidad": "Cantidad total de unidades existentes.",
            "cantidad_mala": "Cantidad de unidades que no están funcionando.",
            "cantidad_pendiente": "Cantidad de unidades pendientes de revisión.",
            "minimo_operativo": "Cantidad mínima que debe estar funcionando para considerar aceptable este objeto.",
            "importancia": "Nivel de peso del objeto dentro del lugar.",
        }

    def clean(self):
        cleaned = super().clean()
        return validar_relaciones(self, cleaned, '')


class CrearHistorico(FormularioCantidadesMixin, forms.ModelForm):
    fecha_anterior = forms.DateField(
        input_formats=["%d/%m/%Y"],
        widget=forms.DateInput(
            format="%d/%m/%Y",
            attrs={
                "class": "form-control",
                "placeholder": "dd/mm/aaaa",
            },
        ),
    )

    importancia_anterior = forms.TypedChoiceField(
        label="Importancia anterior",
        required=True,
        coerce=int,
        choices=(
            (1, "Baja"),
            (2, "Media"),
            (3, "Alta / Crítica"),
        ),
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    class Meta:
        model = HistoricoObjeto
        fields = [
            "objeto_del_lugar",
            "cantidad_anterior",
            "cantidad_mala_anterior",
            "cantidad_pendiente_anterior",
            "minimo_operativo_anterior",
            "importancia_anterior",
            "estado_anterior",
            "detalle_anterior",
            "fecha_anterior",
        ]

        widgets = {
            "objeto_del_lugar": forms.Select(attrs={"class": "form-select"}),
            "cantidad_anterior": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
            "cantidad_mala_anterior": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "cantidad_pendiente_anterior": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "minimo_operativo_anterior": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
            "estado_anterior": forms.Select(attrs={"class": "form-select"}),
            "detalle_anterior": forms.TextInput(attrs={"class": "form-control"}),
        }

        labels = {
            "objeto_del_lugar": "Objeto del lugar",
            "cantidad_anterior": "Cantidad total anterior",
            "cantidad_mala_anterior": "Cantidad mala anterior",
            "cantidad_pendiente_anterior": "Cantidad pendiente anterior",
            "minimo_operativo_anterior": "Mínimo operativo anterior",
            "estado_anterior": "Condición anterior",
            "detalle_anterior": "Detalle anterior",
            "fecha_anterior": "Fecha anterior",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.initial.get("objeto_del_lugar") or getattr(self.instance, "objeto_del_lugar_id", None):
            self.fields["objeto_del_lugar"].disabled = True

    def clean(self):
        cleaned = super().clean()
        return validar_relaciones(self, cleaned, '_anterior')


class EditarObjetoLugar(FormularioCantidadesMixin, forms.ModelForm):
    SAL_VERSION = "pvsa.inventario.edicion"
    version_inventario = forms.CharField(widget=forms.HiddenInput, required=False, max_length=4096)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tipo_de_objeto"].required = True
        self.conflicto_version = False
        self._estado_original = self.instance.estado_edicion()
        if not self.is_bound:
            self.initial["version_inventario"] = signing.dumps(
                self._estado_original, salt=self.SAL_VERSION, compress=True,
            )

    class Meta:
        model = ObjetoLugar
        fields = [
            "tipo_de_objeto",
            "cantidad",
            "detalle",
            "importancia",
            "cantidad_mala",
            "cantidad_pendiente",
            "minimo_operativo",
        ]

        widgets = {
            "tipo_de_objeto": forms.Select(attrs={"class": "form-select"}),
            "cantidad": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
            "detalle": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Detalle u observación opcional",
                }
            ),
            "importancia": forms.Select(attrs={"class": "form-select"}),
            "cantidad_mala": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "cantidad_pendiente": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "minimo_operativo": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
        }

        labels = {
            "tipo_de_objeto": "Tipo de objeto",
            "cantidad": "Cantidad total",
            "detalle": "Detalle",
            "importancia": "Importancia",
            "cantidad_mala": "Unidades malas",
            "cantidad_pendiente": "Unidades pendientes",
            "minimo_operativo": "Mínimo operativo",
        }

        help_texts = {
            "cantidad": "Cantidad total de unidades existentes.",
            "cantidad_mala": "Cantidad de unidades que no están funcionando.",
            "cantidad_pendiente": "Cantidad de unidades pendientes de revisión.",
            "minimo_operativo": "Cantidad mínima que debe estar funcionando para considerar aceptable este objeto.",
            "importancia": "Nivel de peso del objeto dentro del lugar.",
        }

    def clean(self):
        cleaned = super().clean()

        try:
            referencia = signing.loads(
                cleaned.get("version_inventario", ""), salt=self.SAL_VERSION,
            )
        except (signing.BadSignature, ValueError, TypeError):
            referencia = None
        if referencia != self._estado_original:
            self.conflicto_version = True
            raise forms.ValidationError(
                "El formulario está desactualizado o su referencia no es válida. "
                "No se guardaron tus cambios. Recarga los valores actuales y revísalos antes de editar."
            )
        self.instance._estado_original_formulario = referencia

        return validar_relaciones(self, cleaned)


class EditarHistorico(FormularioCantidadesMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["objeto_del_lugar"].disabled = True

    fecha_anterior = forms.DateField(
        input_formats=["%d/%m/%Y"],
        widget=forms.DateInput(
            format="%d/%m/%Y",
            attrs={
                "class": "form-control",
                "placeholder": "dd/mm/aaaa",
            },
        ),
    )

    importancia_anterior = forms.TypedChoiceField(
        label="Importancia anterior",
        required=True,
        coerce=int,
        choices=(
            (1, "Baja"),
            (2, "Media"),
            (3, "Alta / Crítica"),
        ),
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    class Meta:
        model = HistoricoObjeto
        fields = [
            "objeto_del_lugar",
            "cantidad_anterior",
            "cantidad_mala_anterior",
            "cantidad_pendiente_anterior",
            "minimo_operativo_anterior",
            "importancia_anterior",
            "estado_anterior",
            "detalle_anterior",
            "fecha_anterior",
        ]

        widgets = {
            "objeto_del_lugar": forms.Select(attrs={"class": "form-select"}),
            "cantidad_anterior": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
            "cantidad_mala_anterior": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "cantidad_pendiente_anterior": forms.NumberInput(attrs={"class": "form-control", "min": "0"}),
            "minimo_operativo_anterior": forms.NumberInput(attrs={"class": "form-control", "min": "1"}),
            "estado_anterior": forms.Select(attrs={"class": "form-select"}),
            "detalle_anterior": forms.TextInput(attrs={"class": "form-control"}),
        }

        labels = {
            "objeto_del_lugar": "Objeto del lugar",
            "cantidad_anterior": "Cantidad total anterior",
            "cantidad_mala_anterior": "Cantidad mala anterior",
            "cantidad_pendiente_anterior": "Cantidad pendiente anterior",
            "minimo_operativo_anterior": "Mínimo operativo anterior",
            "estado_anterior": "Condición anterior",
            "detalle_anterior": "Detalle anterior",
            "fecha_anterior": "Fecha anterior",
        }

    def clean(self):
        cleaned = super().clean()
        return validar_relaciones(self, cleaned, '_anterior')
