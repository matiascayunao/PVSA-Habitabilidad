"""Identidad de nombres de catálogo, sin eliminar acentos ni aplicar NFKC.

PVSA_CLAVE conserva su política anterior para lugares y variantes (0017).
Los índices nuevos de catálogos usan una función SQLite independiente.
"""
import unicodedata

from django.core.exceptions import ValidationError
from django.db import models
from django.db.utils import NotSupportedError


def clave_nombre(valor):
    texto = unicodedata.normalize('NFC', valor or '')
    return unicodedata.normalize('NFC', ' '.join(texto.split()).casefold())


class ClaveNombre(models.Func):
    function = 'PVSA_NOMBRE'
    arity = 1
    output_field = models.CharField()

    def as_sql(self, compiler, connection, **extra_context):
        if connection.vendor != 'sqlite':
            raise NotSupportedError('La unicidad de nombres de PVSA requiere SQLite.')
        return super().as_sql(compiler, connection, **extra_context)


def nombres_equivalentes(queryset, campo, valor):
    return queryset.alias(_pvsa_nombre=ClaveNombre(campo)).filter(_pvsa_nombre=clave_nombre(valor))


class NombreUnicoMixin:
    def clean(self):
        super().clean()
        campo = self.campo_nombre
        valor = getattr(self, campo)
        if valor and nombres_equivalentes(type(self).objects.all(), campo, valor).exclude(pk=self.pk).exists():
            raise ValidationError({campo: 'Ya existe un registro con este nombre.'})
