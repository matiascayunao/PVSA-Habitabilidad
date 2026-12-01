from django.shortcuts import render
from django.urls import reverse
from django.views.defaults import permission_denied
from django.views.csrf import csrf_failure as django_csrf_failure

from ..pvsa_permisos import es_jefe_departamento


def _respuesta_html(request, *, csrf=False, no_encontrado=False):
    usuario = getattr(request, 'user', None)
    destino = 'signin'
    etiqueta = 'Iniciar sesión'
    if usuario and usuario.is_authenticated:
        if es_jefe_departamento(usuario):
            destino, etiqueta = 'panel_jefe', 'Mis lugares'
        elif usuario.is_superuser or (usuario.groups.filter(name='Administrador').exists() and not usuario.groups.filter(name='Jefe de departamento').exists()):
            destino, etiqueta = 'home', 'Ir al inicio'
    return render(request, 'errores/no_encontrado.html' if no_encontrado else 'errores/acceso_denegado.html', {
        'es_csrf': csrf,
        'destino_seguro': reverse(destino),
        'etiqueta_destino': etiqueta,
    }, status=404 if no_encontrado else 403)


def no_encontrado(request, exception):
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
        from django.views.defaults import page_not_found
        return page_not_found(request, exception)
    return _respuesta_html(request, no_encontrado=True)


def acceso_denegado(request, exception):
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
        return permission_denied(request, exception)
    return _respuesta_html(request)


def csrf_failure(request, reason=''):
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
        return django_csrf_failure(request, reason=reason)
    return _respuesta_html(request, csrf=True)
