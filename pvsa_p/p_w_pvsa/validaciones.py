"""Reglas de cantidades compartidas por modelos, formularios y Excel."""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

MAX_CANTIDAD = 32767


def entero_cantidad(valor):
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        raise ValidationError("Este campo es obligatorio.", code="required")
    if isinstance(valor, bool):
        raise ValidationError("Introduce un número entero válido.", code="invalid")
    try:
        numero = Decimal(str(valor).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError("Introduce un número entero válido.", code="invalid")
    if not numero.is_finite():
        raise ValidationError("Introduce un número entero válido.", code="invalid")
    if numero != numero.to_integral_value():
        raise ValidationError("Introduce un número entero, sin decimales.", code="decimal")
    # Bound before int(): even a manipulated exponent must stay inexpensive.
    if numero > MAX_CANTIDAD:
        raise ValidationError("El valor no puede superar 32767.", code="max_value")
    if numero < 0:
        raise ValidationError("El valor no puede ser negativo.", code="min_value")
    return int(numero)


def validar_cantidad(valor, minimo=0):
    numero = entero_cantidad(valor)
    if numero < minimo:
        raise ValidationError("El valor debe ser mayor que cero.", code="min_value")
    return numero


class CantidadesModeloMixin:
    """Valida antes del int() permisivo de SmallIntegerField (que trunca 1.5)."""
    campos_cantidades = {}

    def clean_fields(self, exclude=None):
        exclude = set(exclude or ())
        errores = {}
        for campo, minimo in self.campos_cantidades.items():
            if campo in exclude:
                continue
            try:
                setattr(self, campo, validar_cantidad(getattr(self, campo), minimo))
            except ValidationError as error:
                errores[campo] = error.error_list
        try:
            super().clean_fields(exclude=exclude | errores.keys())
        except ValidationError as error:
            errores.update(error.error_dict)
        if errores:
            raise ValidationError(errores)

    def cantidades_en_rango(self):
        return all(
            type(getattr(self, campo)) is int and minimo <= getattr(self, campo) <= MAX_CANTIDAD
            for campo, minimo in self.campos_cantidades.items()
        )

    def clean(self):
        super().clean()
        if not self.cantidades_en_rango():
            return
        total, malas, pendientes, minimo = self.campos_cantidades
        errores = {}
        if getattr(self, malas) + getattr(self, pendientes) > getattr(self, total):
            errores[malas] = ValidationError('La suma de unidades malas y pendientes no puede superar la cantidad total.', code='cantidad_suma')
        if getattr(self, minimo) > getattr(self, total):
            errores[minimo] = ValidationError('El mínimo operativo no puede ser mayor que la cantidad total.', code='cantidad_minimo')
        if errores:
            raise ValidationError(errores)
