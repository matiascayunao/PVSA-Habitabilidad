from django import forms
from django.core.exceptions import ValidationError

from ..validaciones import MAX_CANTIDAD, validar_cantidad


class CantidadField(forms.IntegerField):
    def __init__(self, *args, min_value=0, **kwargs):
        kwargs['max_value'] = MAX_CANTIDAD
        super().__init__(*args, min_value=min_value, **kwargs)

    def to_python(self, value):
        if value in self.empty_values:
            return None
        return validar_cantidad(value, self.min_value)


class FormularioCantidadesMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre, minimo in self._meta.model.campos_cantidades.items():
            anterior = self.fields[nombre]
            self.fields[nombre] = CantidadField(
                min_value=minimo, required=anterior.required, label=anterior.label,
                help_text=anterior.help_text, initial=anterior.initial,
                widget=anterior.widget, disabled=anterior.disabled,
            )
            self.fields[nombre].widget.attrs.update(min=minimo, max=MAX_CANTIDAD, step=1)

    def _update_errors(self, errors):
        super()._update_errors(errors)
        # ModelForm agrega los errores de full_clean() a los de Form.clean().
        # Conservar ambos validadores, pero presentar una sola vez la misma
        # causa en el mismo campo de cantidades, después del mapeo de Django.
        for nombre in self._meta.model.campos_cantidades:
            if nombre not in self._errors:
                continue
            unicos = []
            for error in self._errors[nombre].as_data():
                if not any(
                    error.message == anterior.message
                    and error.code == anterior.code
                    and error.params == anterior.params
                    for anterior in unicos
                ):
                    unicos.append(error)
            self._errors[nombre].data = unicos


def validar_relaciones(form, cleaned, sufijo=''):
    nombres = [nombre + sufijo for nombre in ('cantidad', 'cantidad_mala', 'cantidad_pendiente', 'minimo_operativo')]
    if any(nombre not in cleaned for nombre in nombres):
        return cleaned  # Preserve the field error; do not invent a zero.
    cantidad, malas, pendientes, minimo = (cleaned[nombre] for nombre in nombres)
    if malas + pendientes > cantidad:
        form.add_error('cantidad_mala' + sufijo, ValidationError('La suma de unidades malas y pendientes no puede superar la cantidad total.', code='cantidad_suma'))
    if minimo > cantidad:
        form.add_error('minimo_operativo' + sufijo, ValidationError('El mínimo operativo no puede ser mayor que la cantidad total.', code='cantidad_minimo'))
    return cleaned
