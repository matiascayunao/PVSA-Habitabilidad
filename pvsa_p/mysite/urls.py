"""
URL configuration for mysite project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from p_w_pvsa.vistas.autenticacion import signin
from django.conf import settings
from django.urls import re_path
from django.contrib.staticfiles.views import serve as serve_static

handler403 = 'p_w_pvsa.vistas.errores.acceso_denegado'
handler404 = 'p_w_pvsa.vistas.errores.no_encontrado'

urlpatterns = [
    path('admin/', admin.site.urls),
    path('_nested_admin/', include('nested_admin.urls')),
    path("", include("p_w_pvsa.urls")),
    path("accounts/login/", signin, name="login"),
    path("accounts/", include("django.contrib.auth.urls")),
]

if settings.PVSA_ENV == 'development' and not settings.DEBUG:
    def static_local(request, path):
        response = serve_static(request, path, insecure=True)
        if path.lower().endswith('.js'):
            response['Content-Type'] = 'text/javascript'
        elif path.lower().endswith('.css'):
            response['Content-Type'] = 'text/css'
        return response

    urlpatterns.insert(0, re_path(r'^static/(?P<path>.*)$', static_local))
