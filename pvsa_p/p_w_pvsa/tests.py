import copy
import io
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.contrib.sessions.models import Session
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection, connections, transaction
from django.db.models.deletion import ProtectedError
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from .models import (
    AsignacionLugarJefe, CategoriaObjeto, HistoricoObjeto, Lugar, Objeto,
    ObjetoLugar, Piso, Sector, TipoLugar, TipoLugarObjetoTipico, TipoObjeto, Ubicacion,
)
from .servicios.excel import import_from_rows
from .servicios.previsualizacion_excel import (
    confirmar_previsualizacion,
)


class DatosPrioritarios:
    @classmethod
    def crear_datos(cls):
        grupos = {n: Group.objects.create(name=n) for n in ('Administrador', 'Operador', 'Jefe de departamento')}
        cls.encargado = User.objects.create_user('qa_encargado')
        cls.encargado.groups.add(grupos['Administrador'])
        cls.tecnico = User.objects.create_superuser('qa_tecnico', 'qa@example.invalid', None)
        cls.jefe = User.objects.create_user('qa_jefe_a')
        cls.otro_jefe = User.objects.create_user('qa_jefe_b')
        for usuario in (cls.jefe, cls.otro_jefe):
            usuario.groups.add(grupos['Jefe de departamento'])
        cls.operador = User.objects.create_user('qa_heredado')
        cls.operador.groups.add(grupos['Operador'])
        cls.sector = Sector.objects.create(sector='Sector QA')
        cls.sector_b = Sector.objects.create(sector='Sector B')
        cls.ubicacion = Ubicacion.objects.create(ubicacion='Edificio QA', sector=cls.sector)
        cls.ubicacion_b = Ubicacion.objects.create(ubicacion='Edificio B', sector=cls.sector_b)
        cls.piso = Piso.objects.create(piso=1, ubicacion=cls.ubicacion)
        cls.piso_b = Piso.objects.create(piso=-1, ubicacion=cls.ubicacion_b)
        cls.tipo_lugar = TipoLugar.objects.create(tipo_de_lugar='Oficina QA')
        cls.origen = Lugar.objects.create(nombre_del_lugar='Oficina Ñ', piso=cls.piso, lugar_tipo_lugar=cls.tipo_lugar)
        cls.destino = Lugar.objects.create(nombre_del_lugar='Destino QA', piso=cls.piso_b, lugar_tipo_lugar=cls.tipo_lugar)
        cls.comun = Lugar.objects.create(nombre_del_lugar='Común QA', piso=cls.piso, lugar_tipo_lugar=cls.tipo_lugar, es_area_comun=True)
        cls.vacio = Lugar.objects.create(nombre_del_lugar='Vacío QA', piso=cls.piso, lugar_tipo_lugar=cls.tipo_lugar)
        cls.categoria = CategoriaObjeto.objects.create(nombre_de_categoria='Mobiliario QA')
        cls.objeto = Objeto.objects.create(nombre_del_objeto='Silla QA', objeto_categoria=cls.categoria)
        cls.variante = TipoObjeto.objects.create(objeto=cls.objeto, marca='Marca A', material='Acero')
        cls.variante_b = TipoObjeto.objects.create(objeto=cls.objeto, marca='Marca B', material='Madera')
        cls.inventario = ObjetoLugar.objects.create(lugar=cls.origen, tipo_de_objeto=cls.variante, cantidad=10,
                                                  cantidad_mala=2, cantidad_pendiente=1, minimo_operativo=3, importancia=3)
        cls.inventario_b = ObjetoLugar.objects.create(lugar=cls.destino, tipo_de_objeto=cls.variante, cantidad=5)
        AsignacionLugarJefe.objects.create(usuario=cls.jefe, lugar=cls.origen)
        AsignacionLugarJefe.objects.create(usuario=cls.otro_jefe, lugar=cls.destino)

    def fila(self, **cambios):
        datos = {'sector': self.sector.sector, 'ubicacion': self.ubicacion.ubicacion, 'piso': 1,
                 'tipo_de_lugar': self.tipo_lugar.tipo_de_lugar, 'lugar': self.origen.nombre_del_lugar,
                 'categoria': self.categoria.nombre_de_categoria, 'objeto': self.objeto.nombre_del_objeto,
                 'marca': 'Marca A', 'material': 'Acero', 'cantidad': 12, 'cantidad_mala': 2,
                 'cantidad_pendiente': 1, 'minimo_operativo': 3, 'importancia': 3, 'detalle': ''}
        datos.update(cambios)
        return datos

    def version_habituales(self, cliente=None, tipo=None):
        respuesta = (cliente or self.client).get(reverse('detalle_tipo_lugar', args=[(tipo or self.tipo_lugar).pk]))
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.context['version_habituales']

    def guardar_habituales(self, ids, version=None, cliente=None, tipo=None, **configuracion):
        cliente = cliente or self.client
        return cliente.post(reverse('detalle_tipo_lugar', args=[(tipo or self.tipo_lugar).pk]), {
            'tipicos': ids, 'version_habituales': version if version is not None else self.version_habituales(cliente, tipo),
            **configuracion,
        })

    def previsualizar(self, filas, cliente=None):
        respuesta = (cliente or self.client).post(reverse('carga_masiva'), {
            'accion': 'previsualizar', 'payload_json': json.dumps({'objetos_lugar': filas}),
        })
        self.assertEqual(respuesta.status_code, 200)
        self.assertFalse(respuesta.context.get('error'))
        return respuesta.context['payload']['objetos_lugar'], respuesta.context['version_importacion']

    def confirmar(self, filas, token, cliente=None):
        return (cliente or self.client).post(reverse('carga_masiva'), {
            'payload_json': json.dumps({'objetos_lugar': filas}), 'version_importacion': token,
        })

    def cantidades(self):
        return list(ObjetoLugar.objects.order_by('pk').values('pk', 'cantidad', 'cantidad_mala', 'cantidad_pendiente'))

    def historial_legado(self, datos=None):
        if datos is None:
            datos = HistoricoObjeto.capturar_variante(self.inventario)
            datos.pop('lugar', None)
        return HistoricoObjeto.objects.create(
            objeto_del_lugar=self.inventario, variante_anterior=datos,
            cantidad_anterior=8, estado_anterior='B', fecha_anterior=self.inventario.fecha,
        )


class HabitualesTests(DatosPrioritarios, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.crear_datos()

    def setUp(self):
        self.client.force_login(self.encargado)

    def test_dos_pestanas_rechazan_segunda_seleccion(self):
        version_a = self.version_habituales()
        version_b = self.version_habituales()
        self.assertEqual(self.guardar_habituales([self.variante.pk], version_a).status_code, 302)
        respuesta = self.guardar_habituales([self.variante_b.pk], version_b)
        self.assertEqual(respuesta.status_code, 409)
        self.assertContains(respuesta, 'Actualiza la página', status_code=409)
        self.assertEqual(list(self.tipo_lugar.tipicos.values_list('tipo_objeto_id', flat=True)), [self.variante.pk])

    def test_dos_guardados_validos_preservan_ids_orden_importancia(self):
        relacion = TipoLugarObjetoTipico.objects.create(tipo_lugar=self.tipo_lugar, tipo_objeto=self.variante, orden=12, importancia=3)
        identificador = relacion.pk
        for ids in ([self.variante.pk, self.variante_b.pk], [self.variante.pk]):
            self.assertEqual(self.guardar_habituales(ids).status_code, 302)
            relacion.refresh_from_db()
            self.assertEqual((relacion.pk, relacion.orden, relacion.importancia), (identificador, 12, 3))
        self.tipo_lugar.refresh_from_db()
        self.assertEqual(self.tipo_lugar.revision_habituales, 2)

    def test_version_detecta_vuelta_al_estado_inicial(self):
        antigua = self.version_habituales()
        self.guardar_habituales([self.variante.pk])
        self.guardar_habituales([])
        self.assertEqual(self.guardar_habituales([self.variante_b.pk], antigua).status_code, 409)
        self.assertFalse(self.tipo_lugar.tipicos.exists())

    def test_configuracion_externa_invalida_huella(self):
        relacion = TipoLugarObjetoTipico.objects.create(tipo_lugar=self.tipo_lugar, tipo_objeto=self.variante, orden=2)
        antigua = self.version_habituales()
        relacion.orden = 10
        relacion.save(update_fields=['orden'])
        self.assertEqual(self.guardar_habituales([self.variante.pk], antigua).status_code, 409)
        relacion.refresh_from_db()
        self.assertEqual(relacion.orden, 10)

    def test_version_ausente_manipulada_o_de_otro_tipo(self):
        otro = TipoLugar.objects.create(tipo_de_lugar='Otro QA')
        for version in ('', 'manipulada', self.version_habituales(tipo=otro)):
            self.assertEqual(self.guardar_habituales([self.variante.pk], version).status_code, 409)
        self.assertFalse(self.tipo_lugar.tipicos.exists())
        self.tipo_lugar.refresh_from_db()
        self.assertEqual(self.tipo_lugar.revision_habituales, 0)

    def test_validaciones_no_cambian_revision_ni_asociaciones(self):
        version = self.version_habituales()
        for ids, valores in [([999999], {}), ([self.variante.pk], {f'orden_{self.variante.pk}': -1}),
                             ([self.variante.pk], {f'importancia_{self.variante.pk}': 9})]:
            self.assertEqual(self.guardar_habituales(ids, version, **valores).status_code, 200)
        self.tipo_lugar.refresh_from_db()
        self.assertEqual(self.tipo_lugar.revision_habituales, 0)
        self.assertFalse(self.tipo_lugar.tipicos.exists())

    def test_actualiza_orden_importancia_sin_recrear_asociacion(self):
        relacion = TipoLugarObjetoTipico.objects.create(tipo_lugar=self.tipo_lugar, tipo_objeto=self.variante)
        identificador = relacion.pk
        self.guardar_habituales([self.variante.pk, self.variante.pk], **{f'orden_{self.variante.pk}': 10, f'importancia_{self.variante.pk}': 3})
        relacion.refresh_from_db()
        self.assertEqual((relacion.pk, relacion.orden, relacion.importancia), (identificador, 10, 3))
        self.assertEqual(self.tipo_lugar.tipicos.count(), 1)

    def test_permisos_encargado_tecnico_operador_jefe_y_anonimo(self):
        for usuario in (self.operador, self.jefe):
            self.client.force_login(usuario)
            respuesta = self.client.post(reverse('detalle_tipo_lugar', args=[self.tipo_lugar.pk]), {'tipicos': [self.variante.pk]})
            self.assertEqual(respuesta.status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('detalle_tipo_lugar', args=[self.tipo_lugar.pk])).status_code, 302)
        for usuario in (self.encargado, self.tecnico):
            self.client.force_login(usuario)
            self.assertEqual(self.guardar_habituales([self.variante.pk]).status_code, 302)

    def test_fallo_al_guardar_revierte_revision_y_relaciones(self):
        version = self.version_habituales()
        with patch.object(TipoLugarObjetoTipico, 'save', side_effect=RuntimeError('Fallo sintético')):
            with self.assertRaises(RuntimeError):
                self.guardar_habituales([self.variante.pk], version)
        self.tipo_lugar.refresh_from_db()
        self.assertEqual(self.tipo_lugar.revision_habituales, 0)
        self.assertFalse(self.tipo_lugar.tipicos.exists())

    def test_csrf_habituales_sigue_obligatorio(self):
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.encargado)
        self.assertEqual(self.guardar_habituales([self.variante.pk], cliente=cliente).status_code, 403)
        self.assertFalse(self.tipo_lugar.tipicos.exists())


class ExcelPrioritarioTests(DatosPrioritarios, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.crear_datos()

    def setUp(self):
        self.client.force_login(self.encargado)

    def test_filas_contradictorias_rechazadas_antes_de_guardar(self):
        antes = self.cantidades()
        with patch.object(ObjetoLugar, 'save', wraps=ObjetoLugar.save) as guardar:
            with self.assertRaisesRegex(ValueError, '1 y 2'):
                import_from_rows([self.fila(cantidad=12), self.fila(cantidad=99)])
            guardar.assert_not_called()
        self.assertEqual(self.cantidades(), antes)
        self.assertFalse(HistoricoObjeto.objects.exists())

    def test_duplicados_identicos_no_generan_historicos_adicionales(self):
        import_from_rows([self.fila(), self.fila()])
        self.inventario.refresh_from_db()
        self.assertEqual((self.inventario.cantidad, self.inventario.historicoobjeto.count()), (12, 1))

    def test_identidad_normalizada_detecta_conflicto(self):
        filas = [self.fila(), self.fila(sector='SECTOR QA', ubicacion='EDIFICIO QA', piso='Piso +1',
                                     lugar='  OFICINA   Ñ ', objeto='SILLA QA', marca=' marca  a ', material='ACERO', cantidad=99)]
        with self.assertRaisesRegex(ValueError, '1 y 2'):
            import_from_rows(filas)
        self.inventario.refresh_from_db()
        self.assertEqual(self.inventario.cantidad, 10)

    def test_identidad_unicode_coincide_con_resolucion_del_importador(self):
        objeto = Objeto.objects.create(nombre_del_objeto='Útil Ñandú', objeto_categoria=self.categoria)
        TipoObjeto.objects.create(objeto=objeto, marca='Marca A', material='Acero')
        for nombres in (('Útil Ñandú', 'ÚTIL ÑANDÚ'), ('ÚTIL ÑANDÚ', 'Útil Ñandú')):
            with self.assertRaisesRegex(ValueError, '1 y 2'):
                import_from_rows([self.fila(objeto=nombres[0]), self.fila(objeto=nombres[1], cantidad=99)])
        self.assertFalse(ObjetoLugar.objects.filter(tipo_de_objeto__objeto=objeto).exists())

    def test_lugares_variantes_y_objetos_distintos_son_validos(self):
        objeto = Objeto.objects.create(nombre_del_objeto='Mesa QA', objeto_categoria=self.categoria)
        TipoObjeto.objects.create(objeto=objeto, marca='Marca A', material='Acero')
        filas = [self.fila(), self.fila(marca='Marca B', material='Madera'),
                 self.fila(lugar=self.vacio.nombre_del_lugar), self.fila(objeto='Mesa QA')]
        resultado = import_from_rows(filas)
        self.assertEqual(resultado, {'created': 3, 'updated': 1, 'unchanged': 0})
        self.assertEqual(ObjetoLugar.objects.count(), 5)
        connection.check_constraints()

    def test_misma_variante_sin_atributos_no_se_duplica(self):
        variante = TipoObjeto.objects.create(objeto=self.objeto)
        fila = self.fila(marca='', material='')
        import_from_rows([fila])
        identificador = ObjetoLugar.objects.get(lugar=self.origen, tipo_de_objeto=variante).pk
        import_from_rows([self.fila(marca='Sin marca', material='Sin material', cantidad=14)])
        self.assertEqual(ObjetoLugar.objects.get(pk=identificador).cantidad, 14)

    def test_resolucion_prioriza_atributos_exactos_sobre_etiquetas(self):
        from .servicios.excel import planificar_importacion
        vacia = TipoObjeto.objects.create(objeto=self.objeto, marca=None, material=None)
        literal = TipoObjeto.objects.create(objeto=self.objeto, marca='Sin marca', material='Sin material')
        filas, estados = planificar_importacion([
            self.fila(marca='', material=''), self.fila(marca='Sin marca', material='Sin material'),
        ])
        self.assertEqual([fila['_variante'].pk for fila in filas], [vacia.pk, literal.pk])
        self.assertNotEqual(estados[0]['destino'], estados[1]['destino'])

    def test_resolucion_rechaza_varias_coincidencias_unicode(self):
        from .servicios.excel import planificar_importacion
        TipoObjeto.objects.create(objeto=self.objeto, marca='Café', material='Acero')
        TipoObjeto.objects.create(objeto=self.objeto, marca='Cafe\u0301', material='Acero')
        with self.assertRaisesRegex(ValueError, 'varias variantes equivalentes'):
            planificar_importacion([self.fila(marca='CAFÉ', material='Acero')])

    def test_resolucion_rechaza_sustituciones_ambiguas(self):
        from .servicios.excel import planificar_importacion
        TipoObjeto.objects.create(objeto=self.objeto, marca='Sin marca', material=None)
        TipoObjeto.objects.create(objeto=self.objeto, marca=None, material='Sin material')
        with self.assertRaisesRegex(ValueError, 'varias variantes equivalentes'):
            planificar_importacion([self.fila(marca='', material='')])

    def test_carga_parcialmente_invalida_no_modifica_nada(self):
        antes = self.cantidades()
        with self.assertRaises(ValueError):
            import_from_rows([self.fila(), self.fila(lugar='Nuevo QA', cantidad=-1)])
        self.assertEqual(self.cantidades(), antes)
        self.assertFalse(Lugar.objects.filter(nombre_del_lugar='Nuevo QA').exists())

    def test_conflicto_semantico_no_deja_catalogos_ni_historicos(self):
        antes = self.cantidades()
        with self.assertRaises(ValueError):
            import_from_rows([self.fila(), self.fila(tipo_de_lugar='Tipo incorrecto')])
        self.assertEqual(self.cantidades(), antes)
        self.assertFalse(TipoLugar.objects.filter(tipo_de_lugar='Tipo incorrecto').exists())
        self.assertFalse(HistoricoObjeto.objects.exists())

    def test_importacion_sin_cambios_no_guarda_ni_actualiza(self):
        fecha = self.inventario.fecha
        with patch.object(ObjetoLugar, 'save', autospec=True) as guardar:
            resultado = import_from_rows([self.fila(cantidad=10), self.fila(cantidad=10)])
            guardar.assert_not_called()
        self.inventario.refresh_from_db()
        self.assertEqual(resultado, {'created': 0, 'updated': 0, 'unchanged': 1})
        self.assertEqual(self.inventario.fecha, fecha)
        self.assertFalse(HistoricoObjeto.objects.exists())

    def test_ubicacion_equivalente_y_unicode_reutiliza_destino(self):
        self.ubicacion.ubicacion = 'Edificio Café'
        self.ubicacion.save()
        resultado = import_from_rows([self.fila(ubicacion='  EDIFICIO  CAFE\u0301  ', cantidad=12)])
        self.inventario.refresh_from_db()
        self.assertEqual(resultado, {'created': 0, 'updated': 1, 'unchanged': 0})
        self.assertEqual(self.inventario.cantidad, 12)
        self.assertEqual(Ubicacion.objects.filter(sector=self.sector).count(), 1)

    def test_ubicacion_ambigua_rechaza_toda_la_importacion(self):
        Ubicacion.objects.bulk_create([Ubicacion(sector=self.sector, ubicacion=' EDIFICIO QA ')])
        with self.assertRaisesRegex(ValueError, 'más de un destino equivalente'):
            import_from_rows([self.fila(), self.fila(lugar='Nuevo QA')])
        self.inventario.refresh_from_db()
        self.assertEqual(self.inventario.cantidad, 10)
        self.assertFalse(Lugar.objects.filter(nombre_del_lugar='Nuevo QA').exists())
        self.assertFalse(HistoricoObjeto.objects.exists())

    def test_misma_ubicacion_en_otro_sector_se_rechaza_con_mensaje(self):
        with self.assertRaisesRegex(ValueError, 'otro sector'):
            import_from_rows([self.fila(sector=self.sector_b.sector)])
        self.assertEqual(Ubicacion.objects.filter(ubicacion=self.ubicacion.ubicacion).count(), 1)

    def test_nombres_equivalentes_de_lugar_y_variante_se_reutilizan(self):
        self.origen.nombre_del_lugar = 'Sala Café'
        self.origen.save()
        self.variante.marca = 'Marca Café'
        self.variante.save()
        resultado = import_from_rows([self.fila(lugar=' SALA CAFE\u0301 ', marca=' MARCA CAFE\u0301 ')])
        self.inventario.refresh_from_db()
        self.assertEqual(resultado, {'created': 0, 'updated': 1, 'unchanged': 0})
        self.assertEqual((self.inventario.lugar_id, self.inventario.tipo_de_objeto_id), (self.origen.pk, self.variante.pk))

    def test_carga_mixta_y_duplicados_identicos_cuentan_destinos(self):
        resultado = import_from_rows([
            self.fila(cantidad=10), self.fila(cantidad=12, marca='Marca B', material='Madera'),
            self.fila(cantidad=12, marca='Marca B', material='Madera'), self.fila(cantidad=8, lugar=self.vacio.nombre_del_lugar),
        ])
        self.assertEqual(resultado, {'created': 2, 'updated': 0, 'unchanged': 1})

    def test_categorias_o_tipos_contradictorios_no_crean_estructura(self):
        with self.assertRaisesRegex(ValueError, 'tipos de lugar contradictorios'):
            import_from_rows([self.fila(lugar='Nuevo QA', tipo_de_lugar='Tipo A'),
                              self.fila(lugar='Nuevo QA', tipo_de_lugar='Tipo B')])
        self.assertFalse(Lugar.objects.filter(nombre_del_lugar='Nuevo QA').exists())

    def test_vista_previa_antigua_no_sobrescribe_veinte(self):
        filas, token = self.previsualizar([self.fila()])
        self.inventario.cantidad = 20
        self.inventario.save()
        respuesta = self.confirmar(filas, token)
        self.assertEqual(respuesta.status_code, 409)
        self.assertContains(respuesta, 'filas de datos 1', status_code=409)
        self.inventario.refresh_from_db()
        self.assertEqual(self.inventario.cantidad, 20)
        self.assertEqual(self.inventario.historicoobjeto.count(), 1)

    def test_modificacion_revertida_tambien_invalida_version(self):
        filas, token = self.previsualizar([self.fila()])
        self.inventario.cantidad = 20
        self.inventario.save()
        self.inventario.cantidad = 10
        self.inventario.save()
        self.assertEqual(self.confirmar(filas, token).status_code, 409)

    def test_creacion_concurrente_mismo_inventario_se_rechaza(self):
        filas, token = self.previsualizar([self.fila(marca='Marca B', material='Madera')])
        nuevo = ObjetoLugar.objects.create(lugar=self.origen, tipo_de_objeto=self.variante_b, cantidad=8)
        self.assertEqual(self.confirmar(filas, token).status_code, 409)
        nuevo.refresh_from_db()
        self.assertEqual(nuevo.cantidad, 8)

    def test_creacion_concurrente_del_lugar_se_rechaza(self):
        filas, token = self.previsualizar([self.fila(lugar='Nuevo destino QA')])
        Lugar.objects.create(nombre_del_lugar='Nuevo destino QA', piso=self.piso, lugar_tipo_lugar=self.tipo_lugar)
        self.assertEqual(self.confirmar(filas, token).status_code, 409)
        self.assertEqual(ObjetoLugar.objects.count(), 2)

    def test_creacion_concurrente_de_variante_se_rechaza(self):
        filas, token = self.previsualizar([self.fila(marca='Marca C')])
        TipoObjeto.objects.create(objeto=self.objeto, marca='Marca C', material='Acero')
        self.assertEqual(self.confirmar(filas, token).status_code, 409)

    def test_eliminacion_concurrente_se_rechaza_sin_recrear(self):
        filas, token = self.previsualizar([self.fila()])
        pk = self.inventario.pk
        self.inventario.delete()
        self.assertEqual(self.confirmar(filas, token).status_code, 409)
        self.assertFalse(ObjetoLugar.objects.filter(pk=pk).exists())

    def test_conflicto_en_segunda_fila_revierte_carga_completa(self):
        filas, token = self.previsualizar([self.fila(), self.fila(lugar=self.vacio.nombre_del_lugar)])
        nuevo = ObjetoLugar.objects.create(lugar=self.vacio, tipo_de_objeto=self.variante, cantidad=7)
        self.assertEqual(self.confirmar(filas, token).status_code, 409)
        self.inventario.refresh_from_db()
        nuevo.refresh_from_db()
        self.assertEqual((self.inventario.cantidad, nuevo.cantidad), (10, 7))
        self.assertFalse(HistoricoObjeto.objects.exists())

    def test_confirmacion_duplicada_rechazada_incluso_si_no_hay_cambios(self):
        filas, token = self.previsualizar([self.fila(cantidad=10)])
        self.assertEqual(self.confirmar(filas, token).status_code, 302)
        self.assertEqual(self.confirmar(filas, token).status_code, 409)
        self.assertFalse(HistoricoObjeto.objects.exists())

    def test_cantidades_editables_y_id_se_conservan(self):
        filas, token = self.previsualizar([self.fila()])
        pk = self.inventario.pk
        filas[0]['cantidad'] = 14
        self.assertEqual(self.confirmar(filas, token).status_code, 302)
        self.inventario.refresh_from_db()
        self.assertEqual((self.inventario.pk, self.inventario.cantidad), (pk, 14))

    def test_edicion_destino_requiere_nueva_previsualizacion(self):
        filas, token = self.previsualizar([self.fila()])
        filas[0]['lugar'] = self.vacio.nombre_del_lugar
        self.assertEqual(self.confirmar(filas, token).status_code, 409)
        filas, nuevo_token = self.previsualizar(filas)
        self.assertNotEqual(token, nuevo_token)
        self.assertEqual(self.confirmar(filas, nuevo_token).status_code, 302)
        self.assertTrue(ObjetoLugar.objects.filter(lugar=self.vacio, cantidad=12).exists())

    def test_recuperacion_tras_conflicto_mediante_reprevisualizar(self):
        filas, token = self.previsualizar([self.fila()])
        self.inventario.cantidad = 20
        self.inventario.save()
        respuesta = self.confirmar(filas, token)
        self.assertContains(respuesta, 'Volver a previsualizar', status_code=409)
        filas, token = self.previsualizar(filas)
        self.assertEqual(self.confirmar(filas, token).status_code, 302)

    def test_otro_inventario_no_invalida_vista_previa(self):
        filas, token = self.previsualizar([self.fila()])
        self.inventario_b.cantidad = 7
        self.inventario_b.save()
        self.assertEqual(self.confirmar(filas, token).status_code, 302)

    def test_destino_modificado_en_catalogo_invalida_vista_previa(self):
        filas, token = self.previsualizar([self.fila()])
        self.origen.es_area_comun = True
        self.origen.save(update_fields=['es_area_comun'])
        self.assertEqual(self.confirmar(filas, token).status_code, 409)

    def test_token_ausente_manipulado_y_de_otro_usuario(self):
        filas, token = self.previsualizar([self.fila()])
        for invalido in ('', 'manipulado', token + 'alterado'):
            self.assertEqual(self.confirmar(filas, invalido).status_code, 409)
        self.client.force_login(self.tecnico)
        self.assertEqual(self.confirmar(filas, token).status_code, 409)
        self.inventario.refresh_from_db()
        self.assertEqual(self.inventario.cantidad, 10)

    def test_previsualizacion_caducada_no_importa(self):
        filas, token = self.previsualizar([self.fila()])
        clave = signing.loads(token, salt='pvsa.excel.previsualizacion')['clave']
        Session.objects.filter(session_key=clave).update(expire_date=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.confirmar(filas, token).status_code, 409)

    def test_rollback_ante_fallo_de_guardado_conserva_token(self):
        filas, token = self.previsualizar([self.fila(), self.fila(lugar=self.vacio.nombre_del_lugar)])
        original = ObjetoLugar.save
        def guardar(instancia, *args, **kwargs):
            original(instancia, *args, **kwargs)
            if instancia.lugar_id == self.vacio.pk:
                raise RuntimeError('Fallo sintético al guardar segunda fila')
        with patch.object(ObjetoLugar, 'save', guardar):
            with self.assertRaises(RuntimeError):
                confirmar_previsualizacion(filas, token, self.encargado.pk)
        self.inventario.refresh_from_db()
        self.assertEqual(self.inventario.cantidad, 10)
        self.assertEqual(ObjetoLugar.objects.count(), 2)
        self.assertFalse(HistoricoObjeto.objects.exists())
        self.assertEqual(self.confirmar(filas, token).status_code, 302)
        connection.check_constraints()

    def test_subir_excel_cancelar_y_confirmar_con_token(self):
        fila = self.fila()
        libro = Workbook()
        libro.active.title = 'ObjetosLugar'
        libro.active.append(list(fila))
        libro.active.append(list(fila.values()))
        archivo = io.BytesIO()
        libro.save(archivo)
        respuesta = self.client.post(reverse('carga_masiva'), {'archivo': SimpleUploadedFile('qa.xlsx', archivo.getvalue())})
        self.assertEqual(respuesta.status_code, 200)
        token = respuesta.context['version_importacion']
        filas = respuesta.context['payload']['objetos_lugar']
        self.client.get(reverse('carga_masiva'))
        self.inventario.refresh_from_db()
        self.assertEqual(self.inventario.cantidad, 10)
        self.assertEqual(self.confirmar(filas, token).status_code, 302)

    def test_permisos_y_csrf_de_excel_se_mantienen(self):
        filas, token = self.previsualizar([self.fila()])
        for usuario in (self.jefe, self.operador):
            self.client.force_login(usuario)
            self.assertEqual(self.confirmar(filas, token).status_code, 403)
            self.assertEqual(self.client.get(reverse('carga_masiva')).status_code, 403)
        self.client.logout()
        self.assertEqual(self.confirmar(filas, token).status_code, 302)
        cliente = Client(enforce_csrf_checks=True)
        cliente.force_login(self.encargado)
        self.assertEqual(self.confirmar(filas, token, cliente).status_code, 403)


class HistoricosOrigenTests(DatosPrioritarios, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.crear_datos()

    def setUp(self):
        self.client.force_login(self.encargado)

    def ids_por_lugar(self, lugar_id):
        respuesta = self.client.get(reverse('lista_historicos'), {'lugar': lugar_id})
        self.assertEqual(respuesta.status_code, 200)
        return [h.pk for h in respuesta.context['historicos']]

    def trasladar(self):
        self.inventario.lugar = self.vacio
        self.inventario.save()
        return self.inventario.historicoobjeto.latest('pk')

    def test_modificacion_sin_traslado_conserva_origen_completo(self):
        self.inventario.cantidad = 12
        self.inventario.save()
        h = self.inventario.historicoobjeto.get()
        lugar = h.variante_anterior['lugar']
        self.assertEqual((lugar['id'], lugar['nombre'], lugar['piso'], lugar['ubicacion'], lugar['sector']),
                         (self.origen.pk, self.origen.nombre_del_lugar, 1, self.ubicacion.ubicacion, self.sector.sector))
        self.assertEqual(self.ids_por_lugar(self.origen.pk), [h.pk])

    def test_seis_antecedentes_y_traslado_se_filtran_por_origen(self):
        for cantidad in range(11, 17):
            self.inventario.cantidad = cantidad
            self.inventario.save()
        previos = set(self.inventario.historicoobjeto.values_list('pk', flat=True))
        traslado = self.trasladar()
        self.assertEqual(set(self.ids_por_lugar(self.origen.pk)), previos | {traslado.pk})
        self.assertEqual(self.ids_por_lugar(self.vacio.pk), [])
        self.inventario.cantidad = 17
        self.inventario.save()
        nuevo = self.inventario.historicoobjeto.latest('pk')
        self.assertEqual(self.ids_por_lugar(self.vacio.pk), [nuevo.pk])

    def test_detalle_y_listado_muestran_origen_y_actual(self):
        h = self.trasladar()
        respuesta = self.client.get(reverse('detalle_historico', args=[h.pk]))
        self.assertContains(respuesta, 'Origen al registrar el cambio')
        self.assertContains(respuesta, self.origen.nombre_del_lugar)
        self.assertContains(respuesta, self.vacio.nombre_del_lugar)
        respuesta = self.client.get(reverse('lista_historicos'))
        self.assertContains(respuesta, 'Origen:')
        self.assertContains(respuesta, 'Lugar actual:')

    def test_baja_origen_conserva_identificacion_y_selector(self):
        h = self.trasladar()
        pk = self.origen.pk
        nombre = self.origen.nombre_del_lugar
        datos = copy.deepcopy(h.variante_anterior)
        self.assertEqual(self.client.post(reverse('borrar_lugar', args=[pk])).status_code, 302)
        h.refresh_from_db()
        self.assertEqual(h.variante_anterior, datos)
        self.assertIn(nombre, h.identidad_lugar_origen)
        self.assertEqual(self.ids_por_lugar(pk), [h.pk])
        respuesta = self.client.get(reverse('lista_historicos'), {'lugar': pk})
        self.assertTrue(any(opcion['id'] == pk for opcion in respuesta.context['lugares']))
        self.assertContains(respuesta, nombre)
        self.assertTrue(ObjetoLugar.objects.filter(pk=self.inventario.pk).exists())
        connection.check_constraints()

    def test_renombrar_estructura_no_reescribe_instantanea(self):
        h = self.trasladar()
        antes = copy.deepcopy(h.variante_anterior)
        self.origen.nombre_del_lugar = 'Nombre posterior'
        self.origen.save()
        self.ubicacion.ubicacion = 'Ubicación posterior'
        self.ubicacion.save()
        self.sector.sector = 'Sector posterior'
        self.sector.save()
        h.refresh_from_db()
        self.assertEqual(h.variante_anterior, antes)
        self.assertNotIn('posterior', h.identidad_lugar_origen)

    def test_busqueda_y_orden_consideran_origen_eliminado(self):
        h = self.trasladar()
        nombre = self.origen.nombre_del_lugar
        self.origen.delete()
        respuesta = self.client.get(reverse('lista_historicos'), {'q': nombre, 'orden': 'lugar'})
        self.assertEqual([x.pk for x in respuesta.context['historicos']], [h.pk])

    def test_legado_con_id_se_conserva_y_no_inventa_nombres(self):
        h = self.historial_legado()
        antes = copy.deepcopy(h.variante_anterior)
        self.trasladar()
        self.assertIn(h.pk, self.ids_por_lugar(self.origen.pk))
        self.assertIn(f'ID {self.origen.pk}', h.identidad_lugar_origen)
        self.assertNotIn(self.origen.nombre_del_lugar, h.identidad_lugar_origen)
        h.refresh_from_db()
        self.assertEqual(h.variante_anterior, antes)

    def test_legado_sin_origen_permanece_desconocido_y_no_atribuido(self):
        h = self.historial_legado({})
        self.assertEqual(h.identidad_lugar_origen, 'Origen histórico no registrado')
        self.assertNotIn(h.pk, self.ids_por_lugar(self.origen.pk))
        self.assertNotIn(h.pk, self.ids_por_lugar(self.vacio.pk))
        self.client.force_login(self.jefe)
        self.assertEqual(self.client.get(reverse('jefe_detalle_historico', args=[h.pk])).status_code, 404)

    def test_legado_json_nulo_se_muestra_sin_transformarlo(self):
        h = HistoricoObjeto(objeto_del_lugar=self.inventario, cantidad_anterior=8,
                            estado_anterior='B', fecha_anterior=self.inventario.fecha, variante_anterior=None)
        HistoricoObjeto.objects.bulk_create([h])
        respuesta = self.client.get(reverse('detalle_historico', args=[h.pk]))
        self.assertContains(respuesta, 'Origen histórico no registrado')
        h.refresh_from_db()
        self.assertIsNone(h.variante_anterior)

    def test_instantanea_parcial_no_produce_error_ni_inventa_ruta(self):
        datos = HistoricoObjeto.capturar_variante(self.inventario)
        datos['lugar'] = {'id': self.origen.pk, 'nombre': self.origen.nombre_del_lugar}
        h = self.historial_legado(datos)
        self.assertIn('nombre y ubicación no registrados', h.identidad_lugar_origen)
        self.assertEqual(self.client.get(reverse('detalle_historico', args=[h.pk])).status_code, 200)

    def test_instantanea_inmutable_y_borrado_inventario_protegido(self):
        h = self.trasladar()
        h.variante_anterior['lugar']['nombre'] = 'Manipulado'
        with self.assertRaises(ValidationError):
            h.save()
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.inventario.delete()
        self.assertTrue(HistoricoObjeto.objects.filter(pk=h.pk).exists())

    def test_jefe_no_accede_origen_ajeno_ni_historico_trasladado(self):
        self.inventario.cantidad = 11
        self.inventario.save()
        antiguo = self.inventario.historicoobjeto.get()
        self.client.force_login(self.jefe)
        self.assertEqual(self.client.get(reverse('jefe_detalle_historico', args=[antiguo.pk])).status_code, 200)
        self.inventario.lugar = self.destino
        self.inventario.tipo_de_objeto = self.variante_b
        self.inventario.save()
        for usuario in (self.jefe, self.otro_jefe):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse('jefe_detalle_historico', args=[antiguo.pk])).status_code, 404)
            self.assertEqual(self.client.get(reverse('lista_historicos')).status_code, 403)
        self.inventario.cantidad = 12
        self.inventario.save()
        nuevo = self.inventario.historicoobjeto.latest('pk')
        self.assertEqual(self.client.get(reverse('jefe_detalle_historico', args=[nuevo.pk])).status_code, 200)

    def test_revocacion_inmediata_retirar_acceso_a_historico(self):
        self.inventario.cantidad = 11
        self.inventario.save()
        h = self.inventario.historicoobjeto.get()
        self.client.force_login(self.jefe)
        self.assertEqual(self.client.get(reverse('jefe_detalle_historico', args=[h.pk])).status_code, 200)
        AsignacionLugarJefe.objects.filter(usuario=self.jefe).delete()
        self.assertEqual(self.client.get(reverse('jefe_detalle_historico', args=[h.pk])).status_code, 404)

    def test_operador_y_tecnico_mantienen_consulta_global(self):
        h = self.trasladar()
        for usuario in (self.operador, self.tecnico, self.encargado):
            self.client.force_login(usuario)
            self.assertEqual(self.ids_por_lugar(self.origen.pk), [h.pk])
        self.client.logout()
        self.assertEqual(self.client.get(reverse('detalle_historico', args=[h.pk])).status_code, 302)


class ConcurrenciaPrioritariaTests(DatosPrioritarios, TransactionTestCase):
    def setUp(self):
        self.crear_datos()
        self.client.force_login(self.encargado)

    def enviar_simultaneos(self, url, datos):
        clientes = [Client(raise_request_exception=False) for _ in datos]
        for cliente in clientes:
            cliente.force_login(self.encargado)
        barrera = Barrier(len(datos))
        def enviar(indice):
            close_old_connections()
            barrera.wait(timeout=10)
            try:
                respuesta = clientes[indice].post(url, datos[indice])
                return respuesta.status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=len(datos)) as ejecutor:
            estados = list(ejecutor.map(enviar, range(len(datos))))
        self.assertEqual(sorted(estados), [302, 409], estados)
        connection.check_constraints()

    def test_habituales_dos_solicitudes_cercanas_conservan_un_ganador(self):
        version = self.version_habituales()
        datos = [{'tipicos': [v.pk], 'version_habituales': version} for v in (self.variante, self.variante_b)]
        self.enviar_simultaneos(reverse('detalle_tipo_lugar', args=[self.tipo_lugar.pk]), datos)
        self.assertEqual(self.tipo_lugar.tipicos.count(), 1)
        self.tipo_lugar.refresh_from_db()
        self.assertEqual(self.tipo_lugar.revision_habituales, 1)

    def test_excel_dos_previsualizaciones_no_se_sobrescriben(self):
        a, token_a = self.previsualizar([self.fila(cantidad=12)])
        b, token_b = self.previsualizar([self.fila(cantidad=13)])
        datos = [{'payload_json': json.dumps({'objetos_lugar': filas}), 'version_importacion': token}
                 for filas, token in ((a, token_a), (b, token_b))]
        self.enviar_simultaneos(reverse('carga_masiva'), datos)
        self.inventario.refresh_from_db()
        self.assertIn(self.inventario.cantidad, (12, 13))
        self.assertEqual(self.inventario.historicoobjeto.count(), 1)

    def test_excel_confirmacion_simultanea_una_sola_vez_sin_cambios(self):
        filas, token = self.previsualizar([self.fila(cantidad=10)])
        datos = {'payload_json': json.dumps({'objetos_lugar': filas}), 'version_importacion': token}
        self.enviar_simultaneos(reverse('carga_masiva'), [datos, datos])
        self.assertFalse(HistoricoObjeto.objects.exists())

    def test_sqlite_ocupada_informa_conflicto_sin_error_500(self):
        if connection.vendor != 'sqlite' or connection.is_in_memory_db():
            self.skipTest('Requiere SQLite aislada en archivo para verificar bloqueo entre conexiones.')
        version = self.version_habituales()
        filas, token = self.previsualizar([self.fila()])
        connection.cursor().execute('PRAGMA busy_timeout=20')
        otra = sqlite3.connect(connection.settings_dict['NAME'])
        try:
            otra.execute('BEGIN IMMEDIATE')
            self.assertEqual(self.guardar_habituales([self.variante.pk], version).status_code, 409)
            self.assertEqual(self.confirmar(filas, token).status_code, 409)
        finally:
            otra.rollback()
            otra.close()
        self.inventario.refresh_from_db()
        self.assertEqual(self.inventario.cantidad, 10)
        self.assertFalse(self.tipo_lugar.tipicos.exists())


class MigracionHabitualesTests(TransactionTestCase):
    def test_revision_se_agrega_sin_alterar_datos_ni_instantaneas_previas(self):
        anterior = [('p_w_pvsa', '0018_historico_identidad_variante')]
        actual = [('p_w_pvsa', '0019_tipolugar_revision_habituales')]
        ejecutor = MigrationExecutor(connection)
        ejecutor.migrate(anterior)
        try:
            apps = ejecutor.loader.project_state(anterior).apps
            modelos = {nombre: apps.get_model('p_w_pvsa', nombre) for nombre in (
                'Sector', 'Ubicacion', 'Piso', 'TipoLugar', 'Lugar', 'CategoriaObjeto',
                'Objeto', 'TipoObjeto', 'ObjetoLugar', 'HistoricoObjeto', 'TipoLugarObjetoTipico',
            )}
            sector = modelos['Sector'].objects.create(sector='Sector conservado')
            ubicacion = modelos['Ubicacion'].objects.create(ubicacion='Ubicación conservada', sector=sector)
            piso = modelos['Piso'].objects.create(piso=1, ubicacion=ubicacion)
            tipo = modelos['TipoLugar'].objects.create(tipo_de_lugar='Tipo conservado')
            lugar = modelos['Lugar'].objects.create(nombre_del_lugar='Origen conservado', piso=piso, lugar_tipo_lugar=tipo)
            categoria = modelos['CategoriaObjeto'].objects.create(nombre_de_categoria='Categoría conservada')
            objeto = modelos['Objeto'].objects.create(nombre_del_objeto='Objeto conservado', objeto_categoria=categoria)
            variante = modelos['TipoObjeto'].objects.create(objeto=objeto)
            inventario = modelos['ObjetoLugar'].objects.create(lugar=lugar, tipo_de_objeto=variante, cantidad=10)
            modelos['TipoLugarObjetoTipico'].objects.create(tipo_lugar=tipo, tipo_objeto=variante, orden=12, importancia=3)
            datos = {'version': 1, 'lugar_id': lugar.pk, 'variante_id': variante.pk,
                     'objeto_id': objeto.pk, 'objeto': objeto.nombre_del_objeto,
                     'categoria_id': categoria.pk, 'categoria': categoria.nombre_de_categoria}
            historico = modelos['HistoricoObjeto'].objects.create(
                objeto_del_lugar=inventario, cantidad_anterior=8, estado_anterior='B',
                fecha_anterior=timezone.localdate(), variante_anterior=datos,
            )
            antes = {nombre: list(modelo.objects.order_by('pk').values()) for nombre, modelo in modelos.items()}
            MigrationExecutor(connection).migrate(actual)
            despues = {nombre: list(modelo.objects.order_by('pk').values()) for nombre, modelo in modelos.items()}
            self.assertEqual(antes, despues)
            self.assertEqual(TipoLugar.objects.get(pk=tipo.pk).revision_habituales, 0)
            self.assertEqual(HistoricoObjeto.objects.get(pk=historico.pk).variante_anterior, datos)
            connection.check_constraints()
        finally:
            ejecutor_final = MigrationExecutor(connection)
            ejecutor_final.migrate(ejecutor_final.loader.graph.leaf_nodes())
