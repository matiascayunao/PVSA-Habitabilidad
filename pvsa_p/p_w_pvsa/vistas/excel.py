import json
import logging
from datetime import date
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from ..excel_utils import build_excel_plantilla_carga_masiva, build_excel_sectores
from ..models import Ubicacion
from ..servicios.previsualizacion_excel import (
    ConflictoPrevisualizacion, confirmar_previsualizacion, preparar_previsualizacion,
)

from ..servicios.excel import (
    _norm_header,
    _clean_text,
    _to_int,
    _importancia_to_int,
    _entero_importacion,
    _importancia_importacion,
    _normalizar_fila_importacion,
    HEADER_ALIASES,
    REQUIRED_HEADERS_NORMALIZADO,
    RE_SECTOR_UBI,
    RE_PISO,
    RE_TIPO_LUGAR,
    _row_first_text,
    _find_sector_ubicacion,
    _parse_normalizado,
    _parse_exportado,
    parse_excel,
    _split_tipo,
    import_from_rows,
)

logger = logging.getLogger(__name__)


@login_required
def descargar_excel_sectores(request):
    ubicaciones = Ubicacion.objects.select_related('sector').order_by('sector__sector', 'ubicacion')
    xlsx_bytes = build_excel_sectores(ubicaciones)
    hoy = date.today().strftime('%d-%m-%Y')
    filename = f'PUERTO_{hoy}.xlsx'
    response = HttpResponse(xlsx_bytes, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename= "{filename}"'
    return response


@login_required
@require_http_methods(['GET', 'POST'])
def carga_masiva(request):
    if request.method == 'GET':
        return render(request, 'excel/carga_masiva.html', {'step': 'upload'})
    if request.POST.get('payload_json'):
        raw = {}
        try:
            raw = json.loads(request.POST['payload_json'], parse_float=Decimal)
            if not isinstance(raw, dict):
                raise ValueError('El contenido de la importación no es válido.')
            rows = raw.get('objetos_lugar', [])
            if request.POST.get('accion') == 'previsualizar':
                normalized_rows, token = preparar_previsualizacion(rows, request.user.pk)
                return render(request, 'excel/carga_masiva.html', {
                    'step': 'preview', 'payload': {'objetos_lugar': normalized_rows},
                    'detected': 'manual', 'version_importacion': token,
                })
            result = confirmar_previsualizacion(rows, request.POST.get('version_importacion', ''), request.user.pk)
            messages.success(request, f"Importación OK. Creados: {result['created']} | Actualizados: {result['updated']} | Sin cambios: {result['unchanged']}")
            return redirect('carga_masiva')
        except ConflictoPrevisualizacion as error:
            return render(request, 'excel/carga_masiva.html', {
                'step': 'preview', 'error': str(error), 'payload': raw,
                'detected': 'manual', 'version_importacion': '',
            }, status=409)
        except (IntegrityError, OperationalError) as error:
            if isinstance(error, OperationalError) and not any(causa in str(error).lower() for causa in ("locked", "deadlock", "serialize")):
                raise
            return render(request, 'excel/carga_masiva.html', {
                'step': 'preview', 'error': 'No se guardaron cambios: hay un registro equivalente o un guardado concurrente. Revisa los datos y vuelve a intentarlo.',
                'payload': raw, 'detected': 'manual',
                'version_importacion': request.POST.get('version_importacion', ''),
            }, status=409)
        except (ValueError, ValidationError) as e:
            return render(request, 'excel/carga_masiva.html', {'step': 'preview', 'error': str(e), 'payload': raw if isinstance(raw, dict) else {'objetos_lugar': []}, 'detected': 'manual', 'version_importacion': request.POST.get('version_importacion', '')})
        except Exception:
            logger.exception('Error inesperado al confirmar la carga Excel.')
            return render(request, 'excel/carga_masiva.html', {'step': 'preview', 'error': 'No se pudo procesar la carga. Revisa los datos y vuelve a intentarlo.', 'payload': raw if isinstance(raw, dict) else {'objetos_lugar': []}, 'detected': 'manual', 'version_importacion': request.POST.get('version_importacion', '')})
    file_obj = request.FILES.get('archivo')
    if not file_obj:
        return render(request, 'excel/carga_masiva.html', {'step': 'upload', 'error': 'Selecciona un archivo Excel (.xlsx).'})
    try:
        rows, detected = parse_excel(file_obj)
        normalized_rows = [
            _normalizar_fila_importacion(r, indice, permitir_estado_legado=True)
            for indice, r in enumerate(rows, start=1)
        ]
        normalized_rows, token = preparar_previsualizacion(normalized_rows, request.user.pk)
        payload = {'objetos_lugar': normalized_rows}
        return render(request, 'excel/carga_masiva.html', {'step': 'preview', 'payload': payload, 'detected': detected, 'version_importacion': token})
    except (ValueError, ValidationError) as e:
        return render(request, 'excel/carga_masiva.html', {'step': 'upload', 'error': str(e)})
    except Exception:
        logger.exception('Error inesperado al procesar el archivo Excel.')
        return render(request, 'excel/carga_masiva.html', {'step': 'upload', 'error': 'No se pudo procesar el archivo Excel. Revisa su contenido y vuelve a intentarlo.'})


@login_required
def descargar_plantilla_carga_masiva(request):
    xlsx_bytes = build_excel_plantilla_carga_masiva()
    response = HttpResponse(xlsx_bytes, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename= "PLANTILLA_CARGA_MASIVA.xlsx"'
    return response
