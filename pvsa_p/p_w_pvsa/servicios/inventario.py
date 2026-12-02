from ..normalizacion import ClaveNombre, clave_nombre, nombres_equivalentes
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from ..models import CategoriaObjeto, Objeto, TipoObjeto
from .identificadores import entero_identificador


def resolver_catalogo_inventario(*, modo, objeto_existente_id, objeto_nuevo_nombre, categoria_existente_id, categoria_nueva_nombre):
    objeto = None
    categoria = None
    if modo not in {'nuevo', 'variante'}:
        raise ValidationError('Selecciona un elemento del catálogo o utiliza «Crear objeto o variante».', code='catalogo_seleccion')
    if modo == 'variante':
        try:
            objeto_id = entero_identificador(objeto_existente_id)
            if objeto_id <= 0:
                raise ValueError
        except ValueError:
            raise ValidationError('Selecciona el objeto al que quieres agregar una nueva marca o material.')
        else:
            objeto = Objeto.objects.filter(pk=objeto_id).first()
            if not objeto:
                raise ValidationError('El objeto seleccionado ya no existe.')
    elif not objeto_nuevo_nombre:
        raise ValidationError('Escribe el nombre del nuevo objeto.')
    else:
        objeto = Objeto.objects.alias(_pvsa_nombre=ClaveNombre('nombre_del_objeto')).filter(_pvsa_nombre=clave_nombre(objeto_nuevo_nombre)).first()
        if not objeto:
            if categoria_existente_id:
                try:
                    categoria_id = entero_identificador(categoria_existente_id)
                    if categoria_id <= 0:
                        raise ValueError
                except ValueError:
                    raise ValidationError('Selecciona una categoría válida.')
                categoria = CategoriaObjeto.objects.filter(pk=categoria_id).first()
                if not categoria:
                    raise ValidationError('La categoría seleccionada ya no existe.')
            elif categoria_nueva_nombre:
                categoria = CategoriaObjeto.objects.alias(_pvsa_nombre=ClaveNombre('nombre_de_categoria')).filter(_pvsa_nombre=clave_nombre(categoria_nueva_nombre)).first()
            else:
                raise ValidationError('Selecciona una categoría o escribe una nueva.')
    return (objeto, categoria)

@transaction.atomic
def obtener_o_crear_variante(*, objeto, categoria, objeto_nuevo_nombre, categoria_nueva_nombre, marca, material):
    campos = [(TipoObjeto, 'marca', marca), (TipoObjeto, 'material', material)]
    if not objeto:
        campos.append((Objeto, 'nombre_del_objeto', objeto_nuevo_nombre))
        if not categoria:
            campos.append((CategoriaObjeto, 'nombre_de_categoria', categoria_nueva_nombre))
    errores = []
    for modelo, nombre, valor in campos:
        campo = modelo._meta.get_field(nombre)
        try:
            campo.clean(valor, None)
        except ValidationError as error:
            errores.extend(f'{campo.verbose_name}: {mensaje}' for mensaje in error.messages)
    if errores:
        raise ValidationError(errores)
    if not objeto:
        if not categoria:
            categoria = CategoriaObjeto.objects.create(nombre_de_categoria=categoria_nueva_nombre)
        objeto = Objeto.objects.create(nombre_del_objeto=objeto_nuevo_nombre, objeto_categoria=categoria)
    tipos_qs = TipoObjeto.objects.annotate(
        _marca=ClaveNombre('marca'), _material=ClaveNombre('material'),
    ).filter(objeto=objeto, _marca=clave_nombre(marca), _material=clave_nombre(material))
    candidatas = list(tipos_qs[:2])
    if len(candidatas) > 1:
        raise ValidationError('Hay varias variantes equivalentes. Revisa los duplicados antes de guardar.')
    tipo_objeto = candidatas[0] if candidatas else None
    if tipo_objeto is None:
        try:
            with transaction.atomic():
                tipo_objeto = TipoObjeto.objects.create(objeto=objeto, marca=marca, material=material)
        except IntegrityError:
            tipo_objeto = tipos_qs.first()
            if tipo_objeto is None:
                raise
    return tipo_objeto
