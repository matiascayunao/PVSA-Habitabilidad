import secrets
from datetime import timedelta

from django.contrib.sessions.models import Session
from django.core import signing
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .excel import import_from_rows, planificar_importacion


SAL_PREVISUALIZACION = "pvsa.excel.previsualizacion"
VIGENCIA_SEGUNDOS = 1800


class ConflictoPrevisualizacion(ValueError):
    pass


@transaction.atomic
def preparar_previsualizacion(rows, usuario_id):
    registro = Session.objects.create(
        session_key=secrets.token_hex(16), session_data="",
        expire_date=timezone.now() + timedelta(seconds=VIGENCIA_SEGUNDOS),
    )
    filas, estados = planificar_importacion(rows)
    registro.session_data = Session.get_session_store_class()().encode({
        "pvsa_importacion": {"usuario": usuario_id, "estados": estados},
    })
    registro.save(update_fields=["session_data"])
    token = signing.dumps({"clave": registro.session_key, "usuario": usuario_id}, salt=SAL_PREVISUALIZACION)
    payload = [{k: v for k, v in fila.items() if not k.startswith('_')} for fila in filas]
    return payload, token


@transaction.atomic
def confirmar_previsualizacion(rows, token, usuario_id):
    mensaje = "La vista previa ya no es válida, caducó o ya fue confirmada. Vuelve a previsualizar los datos antes de importar."
    try:
        referencia = signing.loads(token, salt=SAL_PREVISUALIZACION, max_age=VIGENCIA_SEGUNDOS)
        clave = referencia["clave"]
        if referencia["usuario"] != usuario_id or not isinstance(clave, str) or len(clave) != 32:
            raise ValueError
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise ConflictoPrevisualizacion(mensaje)
    # La primera sentencia de la transacción adquiere escritura también en SQLite.
    Session.objects.filter(session_key=clave).update(session_data=F("session_data"))
    registro = Session.objects.select_for_update().filter(session_key=clave, expire_date__gt=timezone.now()).first()
    if registro is None:
        raise ConflictoPrevisualizacion(mensaje)
    datos = registro.get_decoded().get("pvsa_importacion", {})
    if datos.get("usuario") != usuario_id:
        raise ConflictoPrevisualizacion(mensaje)
    try:
        _, estados = planificar_importacion(rows)
    except ValueError as error:
        raise ConflictoPrevisualizacion(f"No se guardaron cambios. Revisa los datos y vuelve a previsualizar: {error}") from error
    anteriores = datos.get("estados", [])
    conflictos = [str(indice + 1) for indice in range(max(len(estados), len(anteriores)))
                  if indice >= len(estados) or indice >= len(anteriores) or estados[indice] != anteriores[indice]]
    if conflictos:
        raise ConflictoPrevisualizacion(
            "No se guardaron cambios. Los inventarios o destinos de las filas de datos "
            + ", ".join(conflictos) + " cambiaron desde la vista previa. Vuelve a previsualizar esas filas antes de confirmar."
        )
    resultado = import_from_rows(rows)
    registro.delete()
    return resultado
