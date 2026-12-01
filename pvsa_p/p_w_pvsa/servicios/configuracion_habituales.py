from django.core import signing
from django.db import transaction
from django.db.models import F

from ..models import TipoLugar, TipoLugarObjetoTipico


SAL_VERSION = "pvsa.habituales.configuracion"


class ConflictoHabituales(ValueError):
    pass


def _estado(tipo_id):
    return list(TipoLugarObjetoTipico.objects.filter(tipo_lugar_id=tipo_id).order_by("pk").values(
        "id", "tipo_objeto_id", "activo", "orden", "importancia",
    ))


@transaction.atomic
def version_configuracion(tipo_id):
    tipo = TipoLugar.objects.get(pk=tipo_id)
    return signing.dumps({
        "tipo": tipo.pk, "revision": tipo.revision_habituales, "estado": _estado(tipo.pk),
    }, salt=SAL_VERSION, compress=True)


@transaction.atomic
def guardar_configuracion(tipo_id, version, nuevos_ids, configuracion):
    mensaje = "La configuración fue modificada por otro usuario o el formulario ya no es válido. Actualiza la página antes de guardar nuevamente."
    try:
        referencia = signing.loads(version, salt=SAL_VERSION)
        if referencia["tipo"] != tipo_id or not isinstance(referencia["revision"], int):
            raise ValueError
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise ConflictoHabituales(mensaje)
    actualizado = TipoLugar.objects.filter(
        pk=tipo_id, revision_habituales=referencia["revision"],
    ).update(revision_habituales=F("revision_habituales") + 1)
    if actualizado != 1 or _estado(tipo_id) != referencia.get("estado"):
        raise ConflictoHabituales(mensaje)
    existentes = {
        relacion.tipo_objeto_id: relacion
        for relacion in TipoLugarObjetoTipico.objects.filter(tipo_lugar_id=tipo_id)
    }
    TipoLugarObjetoTipico.objects.filter(tipo_lugar_id=tipo_id).exclude(tipo_objeto_id__in=nuevos_ids).delete()
    orden = max((configuracion[identificador].get("orden", relacion.orden)
                 for identificador, relacion in existentes.items() if identificador in nuevos_ids), default=-1) + 1
    for tipo_objeto_id in nuevos_ids:
        relacion = existentes.get(tipo_objeto_id)
        if relacion is None:
            TipoLugarObjetoTipico.objects.create(
                tipo_lugar_id=tipo_id, tipo_objeto_id=tipo_objeto_id, activo=True,
                orden=configuracion[tipo_objeto_id].get("orden", min(orden, 32767)),
                importancia=configuracion[tipo_objeto_id].get("importancia", 1),
            )
            orden += 1
        else:
            relacion.activo = True
            for campo, valor in configuracion[tipo_objeto_id].items():
                setattr(relacion, campo, valor)
            relacion.save(update_fields=["activo", *configuracion[tipo_objeto_id]])
