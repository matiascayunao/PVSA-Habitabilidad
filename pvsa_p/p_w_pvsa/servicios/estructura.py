from ..normalizacion import clave_nombre
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, transaction
from .habituales import materializar_sugerencia, resolver_sugerencia
from ..models import (
    Sector,
    Ubicacion,
    Piso,
    Lugar,
    TipoLugar,
    CategoriaObjeto,
    Objeto,
    TipoObjeto,
    ObjetoLugar,
)


def _clave_estructura(valor):
    return clave_nombre(valor)


def guardar_sin_duplicados(form, guardar=None):
    try:
        with transaction.atomic():
            resultado = guardar() if guardar else form.save()
            return resultado if resultado is not None else form.instance
    except IntegrityError:
        form.add_error(None, "No se guardaron cambios: existe un registro equivalente o se produjo un conflicto de integridad.")
    except ValidationError as error:
        form.add_error(None, 'No se guardaron cambios: ' + '; '.join(error.messages))
    except OperationalError as error:
        if not any(causa in str(error).lower() for causa in ("locked", "deadlock", "serialize")):
            raise
        form.add_error(None, "Otro guardado está en curso. Revisa los datos y vuelve a intentarlo.")
    return None

@transaction.atomic
def crear_estructura_con_inventario(cd, filas):
    filas = list(filas)
    cd = dict(cd)
    if cd.get("tipo_lugar_existente"):
        cd["tipo_lugar_existente"] = TipoLugar.objects.select_for_update().get(pk=cd["tipo_lugar_existente"].pk)
    sector = cd.get('sector_existente')
    if not sector:
        sector = Sector.objects.create(sector=(cd.get('sector_nuevo') or '').strip())
    ubicacion = cd.get('ubicacion_existente')
    if not ubicacion:
        ubicacion = Ubicacion.objects.create(ubicacion=(cd.get('ubicacion_nueva') or '').strip(), sector=sector)
    piso = cd.get('piso_existente')
    if not piso:
        piso = Piso.objects.create(piso=cd.get('piso_nuevo'), ubicacion=ubicacion)
    tipo_lugar = cd.get('tipo_lugar_existente')
    if not tipo_lugar:
        tipo_lugar = TipoLugar.objects.create(tipo_de_lugar=(cd.get('tipo_lugar_nuevo') or '').strip())
    lugar = cd.get('lugar_existente')
    if not lugar:
        lugar = Lugar.objects.create(nombre_del_lugar=(cd.get('lugar_nuevo') or '').strip(), piso=piso, lugar_tipo_lugar=tipo_lugar, es_area_comun=cd.get('lugar_es_area_comun', False))
    categorias_creadas = {}
    objetos_creados = {}
    variantes_creadas = {}
    for row in filas:
        if not row:
            continue
        if row.get('__empty__'):
            continue
        if row.get("_sugerencia"):
            sugerencia = resolver_sugerencia(row["_sugerencia"]["referencia"], tipo_lugar)
            categoria, objeto, tipo_objeto = materializar_sugerencia(sugerencia)
            categorias_creadas[_clave_estructura(categoria.nombre_de_categoria)] = categoria
            objetos_creados[_clave_estructura(objeto.nombre_del_objeto)] = objeto
            variantes_creadas[(objeto.pk, "", "")] = tipo_objeto
        else:
            categoria = row.get('categoria_existente')
            if not categoria:
                nombre_categoria = (row.get('categoria_nueva') or '').strip()
                clave_categoria = clave_nombre(nombre_categoria)
                categoria = categorias_creadas.get(clave_categoria)
                if categoria is None:
                    categoria = CategoriaObjeto.objects.create(nombre_de_categoria=nombre_categoria)
                    categorias_creadas[clave_categoria] = categoria
            objeto = row.get('objeto_existente')
            if not objeto:
                nombre_objeto = (row.get('objeto_nuevo') or '').strip()
                clave_objeto = clave_nombre(nombre_objeto)
                objeto = objetos_creados.get(clave_objeto)
                if objeto is None:
                    objeto = Objeto.objects.create(nombre_del_objeto=nombre_objeto, objeto_categoria=categoria)
                    objetos_creados[clave_objeto] = objeto
            objeto = Objeto.objects.select_for_update().get(pk=objeto.pk)
            tipo_objeto = row.get('tipo_objeto_existente')
            if not tipo_objeto:
                marca = (row.get('marca') or '').strip() or None
                material = (row.get('material') or '').strip() or None
                clave_variante = (objeto.pk, _clave_estructura(marca), _clave_estructura(material))
                tipo_objeto = variantes_creadas.get(clave_variante)
                if tipo_objeto is None:
                    candidatas = [variante for variante in TipoObjeto.objects.filter(objeto=objeto)
                        if _clave_estructura(variante.marca) == _clave_estructura(marca)
                        and _clave_estructura(variante.material) == _clave_estructura(material)]
                    if len(candidatas) > 1:
                        raise ValidationError('Hay varias variantes equivalentes. Revisa los duplicados antes de guardar.')
                    tipo_objeto = candidatas[0] if candidatas else None
                    if tipo_objeto is None:
                        tipo_objeto = TipoObjeto.objects.create(objeto=objeto, marca=marca, material=material)
                    variantes_creadas[clave_variante] = tipo_objeto
        if ObjetoLugar.objects.filter(lugar=lugar, tipo_de_objeto=tipo_objeto).exists():
            raise ValidationError("Esta variante ya está registrada en el lugar seleccionado.")
        ObjetoLugar.objects.create(lugar=lugar, tipo_de_objeto=tipo_objeto, cantidad=row.get('cantidad'), detalle=(row.get('detalle') or '').strip(), importancia=row.get('importancia') or 1, cantidad_mala=row.get('cantidad_mala') or 0, cantidad_pendiente=row.get('cantidad_pendiente') or 0, minimo_operativo=row.get('minimo_operativo') or 1)
    return lugar
