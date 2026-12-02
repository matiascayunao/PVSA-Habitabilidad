"""Regresión de etapa 4. Django crea exclusivamente su SQLite de pruebas."""
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from axes.models import AccessAttempt
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import Workbook

from .formularios.categorias import CrearCategoriaObjeto, CrearObjeto, EditarCategoria, EditarObjeto
from .formularios.estructura import CrearSector, EditarSector, ObjetoLugarFilaForm
from .formularios.inventario import CrearHistorico, CrearObjetoLugar, EditarHistorico, EditarObjetoLugar
from .formularios.lugares import CrearTipoLugar, EditarTipoLugar
from .models import AsignacionLugarJefe, CategoriaObjeto, HistoricoObjeto, Lugar, Objeto, ObjetoLugar, Sector, TipoLugar
from .servicios.excel import MENSAJE_EXCEL_INVALIDO, import_from_rows, parse_excel
from .tests import DatosPrioritarios


class CantidadesSecundariasTests(DatosPrioritarios, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.crear_datos()
        cls.historia = HistoricoObjeto.objects.create(objeto_del_lugar=cls.inventario, cantidad_anterior=10, estado_anterior='B', fecha_anterior=cls.inventario.fecha)

    def datos_form(self, **changes):
        data = dict(tipo_de_objeto=self.variante_b.pk, cantidad=32767, cantidad_mala=0, cantidad_pendiente=0, minimo_operativo=1, importancia=1, detalle='')
        data.update(changes)
        return data

    def formulario(self, nombre, field, value):
        data = self.datos_form(**{field: value})
        if nombre == 'crear':
            return CrearObjetoLugar(data)
        if nombre == 'editar':
            obj = ObjetoLugar.objects.get(pk=self.inventario.pk)
            data['tipo_de_objeto'] = obj.tipo_de_objeto_id
            data['version_inventario'] = EditarObjetoLugar(instance=obj).initial['version_inventario']
            return EditarObjetoLugar(data, instance=obj)
        if nombre == 'fila':
            data.update(categoria_existente=self.categoria.pk, objeto_existente=self.objeto.pk, tipo_objeto_existente=self.variante_b.pk)
            return ObjetoLugarFilaForm(data)
        data = {key + '_anterior': val for key, val in data.items() if key != 'tipo_de_objeto'}
        data.update(objeto_del_lugar=self.inventario.pk, fecha_anterior=self.inventario.fecha.strftime('%d/%m/%Y'), estado_anterior='B')
        if nombre == 'historico_crear':
            return CrearHistorico(data, initial={'objeto_del_lugar': self.inventario.pk})
        return EditarHistorico(data, instance=HistoricoObjeto.objects.get(pk=self.historia.pk))

    def test_limites_en_creacion_edicion_completa_e_historicos(self):
        for form in ('crear', 'editar', 'fila', 'historico_crear', 'historico_editar'):
            for campo, minimo in (('cantidad', 1), ('cantidad_mala', 0), ('cantidad_pendiente', 0), ('minimo_operativo', 1)):
                for valor in (0, 1, 32767, 32768, -1, '1.5', 'abc'):
                    with self.subTest(form=form, campo=campo, valor=valor):
                        f = self.formulario(form, campo, valor)
                        valid = isinstance(valor, int) and minimo <= valor <= 32767
                        self.assertEqual(f.is_valid(), valid, f.errors.as_json())
                        if not valid:
                            target = campo + ('_anterior' if form.startswith('historico') else '')
                            self.assertEqual(set(f.errors), {target})
                            self.assertEqual(len(f.errors[target]), 1)

    def test_mensajes_obligatorio_decimal_formato_negativo_cero_y_maximo(self):
        cases = [('', 'obligatorio'), ('abc', 'entero válido'), ('1.5', 'sin decimales'), (-1, 'negativo'), (0, 'mayor que cero'), (32768, '32767')]
        for value, fragment in cases:
            with self.subTest(value=value):
                form = self.formulario('crear', 'cantidad', value)
                self.assertFalse(form.is_valid())
                self.assertEqual(set(form.errors), {'cantidad'})
                self.assertEqual(len(form.errors['cantidad']), 1)
                self.assertIn(fragment, form.errors['cantidad'][0])

    def test_modelo_no_trunca_decimales_ni_admite_fuera_de_rango(self):
        for field, minimo in ObjetoLugar.campos_cantidades.items():
            for value in (0, 1, 32767, 32768, -1, 1.5, 'abc', True):
                with self.subTest(field=field, value=value):
                    obj = ObjetoLugar(lugar=self.vacio, **self.datos_form(**{field: value, 'tipo_de_objeto': self.variante_b}))
                    valid = type(value) is int and minimo <= value <= 32767
                    if valid:
                        obj.full_clean()
                    else:
                        with self.assertRaises(ValidationError) as raised:
                            obj.full_clean()
                        self.assertIn(field, raised.exception.message_dict)

    def test_guardado_directo_invalido_no_escribe_ni_crea_historico(self):
        before = self.cantidades()
        history = HistoricoObjeto.objects.count()
        for value in (0, 32768, -1, 1.5, 'abc'):
            obj = ObjetoLugar.objects.get(pk=self.inventario.pk)
            obj.cantidad = value
            with self.assertRaises(ValidationError):
                obj.save()
        self.assertEqual(self.cantidades(), before)
        self.assertEqual(HistoricoObjeto.objects.count(), history)

    def test_modelo_historico_aplica_mismos_limites(self):
        before = HistoricoObjeto.objects.count()
        for field, minimo in HistoricoObjeto.campos_cantidades.items():
            for value in (0, 1, 32767, 32768, -1, 1.5, 'abc'):
                with self.subTest(field=field, value=value):
                    values = dict(cantidad_anterior=32767, cantidad_mala_anterior=0, cantidad_pendiente_anterior=0, minimo_operativo_anterior=1)
                    values[field] = value
                    obj = HistoricoObjeto(objeto_del_lugar=self.inventario, estado_anterior='B', fecha_anterior=self.inventario.fecha, **values)
                    if type(value) is int and minimo <= value <= 32767:
                        obj.full_clean()
                    else:
                        with self.assertRaises(ValidationError):
                            obj.save()
        self.assertEqual(HistoricoObjeto.objects.count(), before)

    def test_suma_y_minimo_siguen_validados(self):
        for changes, field in [({'cantidad': 2, 'cantidad_mala': 2, 'cantidad_pendiente': 1}, 'cantidad_mala'), ({'cantidad': 2, 'minimo_operativo': 3}, 'minimo_operativo')]:
            form = CrearObjetoLugar(self.datos_form(**changes))
            self.assertFalse(form.is_valid())
            self.assertEqual(set(form.errors), {field})
            self.assertEqual(len(form.errors[field]), 1)

    def test_excel_y_previsualizacion_aplican_rango_a_cada_campo(self):
        self.client.force_login(self.encargado)
        before = self.cantidades()
        for field, minimo in ObjetoLugar.campos_cantidades.items():
            for value in (0, 1, 32767, 32768, -1, '1.5', 'abc'):
                with self.subTest(field=field, value=value):
                    row = self.fila(cantidad=32767, cantidad_mala=0, cantidad_pendiente=0, minimo_operativo=1)
                    row[field] = value
                    response = self.client.post(reverse('carga_masiva'), {'accion': 'previsualizar', 'payload_json': json.dumps({'objetos_lugar': [row]})})
                    self.assertEqual(response.status_code, 200)
                    valid = type(value) is int and minimo <= value <= 32767
                    self.assertEqual(bool(response.context.get('version_importacion')), valid)
                    self.assertEqual(bool(response.context.get('error')), not valid)
        self.assertEqual(self.cantidades(), before)

    def test_excel_invalido_no_deja_guardados_parciales(self):
        for field in ObjetoLugar.campos_cantidades:
            with self.subTest(field=field):
                row = self.fila(**{field: 32768})
                before = self.cantidades()
                with self.assertRaises(ValueError):
                    import_from_rows([self.fila(cantidad=20), row])
                self.assertEqual(self.cantidades(), before)

    def test_excel_confirma_32767_y_conserva_identificador(self):
        self.client.force_login(self.encargado)
        rows, token = self.previsualizar([self.fila(cantidad=32767, cantidad_mala=32767, cantidad_pendiente=0, minimo_operativo=32767)])
        self.assertEqual(self.confirmar(rows, token).status_code, 302)
        self.inventario.refresh_from_db()
        self.assertEqual((self.inventario.cantidad, self.inventario.cantidad_mala, self.inventario.minimo_operativo), (32767, 32767, 32767))

    def test_xlsx_normalizado_real_respeta_limites_y_campo_vacio(self):
        self.client.force_login(self.encargado)
        before = self.cantidades()
        for field, minimum in ObjetoLugar.campos_cantidades.items():
            for value in (0, 1, 32767, 32768, -1, 1.5, 'abc', None):
                with self.subTest(field=field, value=value):
                    row = self.fila(cantidad=32767, cantidad_mala=0, cantidad_pendiente=0, minimo_operativo=1)
                    row[field] = value
                    workbook = Workbook(); worksheet = workbook.active; worksheet.title = 'ObjetosLugar'
                    worksheet.append(list(row)); worksheet.append(list(row.values()))
                    stream = io.BytesIO(); workbook.save(stream); workbook.close()
                    response = self.client.post(reverse('carga_masiva'), {'archivo': SimpleUploadedFile('limites.xlsx', stream.getvalue())})
                    self.assertEqual(response.status_code, 200)
                    valid = type(value) is int and minimum <= value <= 32767
                    self.assertEqual(bool(response.context.get('version_importacion')), valid)
                    if field == 'cantidad' and value is None:
                        self.assertIn('obligatorio', response.context['error'])
        self.assertEqual(self.cantidades(), before)

    def test_xlsx_exportado_distingue_vacio_cero_decimal_y_maximo(self):
        self.client.force_login(self.encargado)
        for value, message in [(None, 'obligatorio'), (0, 'mayor que cero'), (1.5, 'sin decimales'), (32768, '32767')]:
            with self.subTest(value=value):
                workbook = Workbook(); worksheet = workbook.active
                worksheet.append([f'Sector: {self.sector.sector} | Ubicación: {self.ubicacion.ubicacion}'])
                worksheet.append(['Piso 1'])
                worksheet.append([f'Tipo de lugar: {self.tipo_lugar.tipo_de_lugar}'])
                worksheet.append([self.origen.nombre_del_lugar])
                worksheet.append(['Categoría', 'Objeto', 'Marca', 'Material', 'Cantidad total', 'Con falla', 'Por revisar', 'Mínimo operativo', 'Importancia'])
                worksheet.append([self.categoria.nombre_de_categoria, self.objeto.nombre_del_objeto, 'Marca A', 'Acero', value, 0, 0, 1, 3])
                stream = io.BytesIO(); workbook.save(stream); workbook.close()
                response = self.client.post(reverse('carga_masiva'), {'archivo': SimpleUploadedFile('exportado.xlsx', stream.getvalue())})
                self.assertEqual(response.status_code, 200)
                self.assertIn(message, response.context['error'])

    def test_jefe_no_puede_saltar_rango_mediante_post_directo(self):
        self.client.force_login(self.jefe)
        for value in (32768, '1.5', -1, 0):
            response = self.client.post(reverse('jefe_crear_objeto', args=[self.origen.pk]), self.datos_form(cantidad=value))
            self.assertEqual(response.status_code, 200)
            self.assertIn('cantidad', response.context['form'].errors)
        self.assertEqual(ObjetoLugar.objects.count(), 2)

    def test_html_declara_limites_en_formularios(self):
        for name in ('crear', 'editar', 'historico_crear', 'historico_editar'):
            form = self.formulario(name, 'cantidad', 1)
            suffix = '_anterior' if name.startswith('historico') else ''
            for field, minimum in (('cantidad', 1), ('cantidad_mala', 0), ('cantidad_pendiente', 0), ('minimo_operativo', 1)):
                html = str(form[field + suffix])
                self.assertIn('max="32767"', html)
                self.assertIn(f'min="{minimum}"', html)


class MensajesCantidadesR16Tests(DatosPrioritarios, TestCase):
    SUMA = 'La suma de unidades malas y pendientes no puede superar la cantidad total.'
    SUMA_COMPLETO = 'La suma de unidades con falla y por revisar no puede superar la cantidad total.'
    MINIMO = 'El mínimo operativo no puede ser mayor que la cantidad total.'

    @classmethod
    def setUpTestData(cls):
        cls.crear_datos()
        cls.historia = HistoricoObjeto.objects.create(
            objeto_del_lugar=cls.inventario, cantidad_anterior=10,
            estado_anterior='B', fecha_anterior=cls.inventario.fecha,
        )

    def setUp(self):
        self.client.force_login(self.encargado)

    def estado(self):
        return (
            list(ObjetoLugar.objects.order_by('pk').values()),
            list(HistoricoObjeto.objects.order_by('pk').values()),
        )

    def datos(self, **cambios):
        data = dict(tipo_de_objeto=self.variante_b.pk, cantidad=10,
                    cantidad_mala=0, cantidad_pendiente=0,
                    minimo_operativo=1, importancia=1, detalle='')
        data.update(cambios)
        return data

    def enviar(self, recorrido, **cambios):
        data = self.datos(**cambios)
        if recorrido == 'alta':
            return self.client.post(reverse('crear_objeto_lugar', args=[self.vacio.pk]), data)
        if recorrido == 'edicion':
            url = reverse('editar_objeto_lugar', args=[self.inventario.pk])
            data['tipo_de_objeto'] = self.inventario.tipo_de_objeto_id
            data['version_inventario'] = self.client.get(url).context['form'].initial['version_inventario']
            return self.client.post(url, data)
        payload = {
            'sector_existente': self.sector.pk, 'ubicacion_existente': self.ubicacion.pk,
            'piso_existente': self.piso.pk, 'tipo_lugar_existente': self.tipo_lugar.pk,
            'lugar_existente': self.vacio.pk, 'obj-TOTAL_FORMS': 1,
            'obj-INITIAL_FORMS': 0, 'obj-MIN_NUM_FORMS': 0, 'obj-MAX_NUM_FORMS': 1000,
            'obj-0-categoria_existente': self.categoria.pk,
            'obj-0-objeto_existente': self.objeto.pk,
            'obj-0-tipo_objeto_existente': self.variante_b.pk,
        }
        payload.update({'obj-0-' + k: v for k, v in data.items()})
        return self.client.post(reverse('crear_estructura'), payload)

    def formulario_respuesta(self, response, recorrido):
        if recorrido == 'completo':
            self.assertFalse(response.context['form'].errors)
            return response.context['objetos_formset'].forms[0]
        return response.context['form']

    def comprobar_sumas_invalidas(self, recorrido):
        for malas, pendientes in ((0, 11), (6, 5)):
            with self.subTest(recorrido=recorrido, malas=malas, pendientes=pendientes):
                before = self.estado()
                response = self.enviar(recorrido, cantidad_mala=malas, cantidad_pendiente=pendientes)
                message = self.SUMA_COMPLETO if recorrido == 'completo' else self.SUMA
                self.assertContains(response, message, count=1, status_code=200)
                form = self.formulario_respuesta(response, recorrido)
                self.assertEqual(sum(len(errors) for errors in form.errors.values()), 1)
                self.assertEqual(self.estado(), before)

    def test_alta_post_suma_invalida_muestra_un_solo_error_sin_escrituras(self):
        self.comprobar_sumas_invalidas('alta')

    def test_edicion_post_suma_invalida_muestra_un_solo_error_sin_escrituras(self):
        self.comprobar_sumas_invalidas('edicion')

    def test_completo_post_suma_invalida_muestra_un_solo_error_sin_escrituras(self):
        self.comprobar_sumas_invalidas('completo')

    def test_guardados_validos_en_los_tres_recorridos(self):
        casos = (
            dict(cantidad_mala=0, cantidad_pendiente=10),
            dict(cantidad_mala=10, cantidad_pendiente=0),
            dict(cantidad_mala=2, cantidad_pendiente=3),
            dict(cantidad=32767, minimo_operativo=32767),
            dict(cantidad=1),
        )
        for recorrido in ('alta', 'edicion', 'completo'):
            for changes in casos:
                with self.subTest(recorrido=recorrido, changes=changes), transaction.atomic():
                    response = self.enviar(recorrido, **changes)
                    self.assertEqual(response.status_code, 302)
                    if recorrido == 'edicion':
                        obj = ObjetoLugar.objects.get(pk=self.inventario.pk)
                    else:
                        obj = ObjetoLugar.objects.get(lugar=self.vacio, tipo_de_objeto=self.variante_b)
                    data = self.datos(**changes)
                    for field in ObjetoLugar.campos_cantidades:
                        self.assertEqual(getattr(obj, field), data[field])
                    transaction.set_rollback(True)

    def test_decimal_negativos_cero_y_exceso_tienen_un_solo_error_por_campo(self):
        for recorrido in ('alta', 'edicion', 'completo'):
            for field, minimum in ObjetoLugar.campos_cantidades.items():
                cases = [('1.5', 'Introduce un número entero, sin decimales.'),
                         (-1, 'El valor no puede ser negativo.'),
                         (32768, 'El valor no puede superar 32767.')]
                if minimum == 1:
                    cases.append((0, 'El valor debe ser mayor que cero.'))
                for value, message in cases:
                    with self.subTest(recorrido=recorrido, field=field, value=value):
                        before = self.estado()
                        response = self.enviar(recorrido, **{field: value})
                        self.assertContains(response, message, count=1, status_code=200)
                        form = self.formulario_respuesta(response, recorrido)
                        self.assertEqual(set(form.errors), {field})
                        self.assertEqual(len(form.errors[field]), 1)
                        self.assertEqual(self.estado(), before)

    def test_dos_causas_distintas_se_conservan_una_vez_cada_una(self):
        for recorrido in ('alta', 'edicion'):
            with self.subTest(recorrido=recorrido):
                before = self.estado()
                response = self.enviar(recorrido, cantidad_pendiente=11, minimo_operativo=12)
                self.assertContains(response, self.SUMA, count=1)
                self.assertContains(response, self.MINIMO, count=1)
                self.assertEqual(sum(map(len, response.context['form'].errors.values())), 2)
                self.assertEqual(self.estado(), before)

    def test_errores_distintos_del_modelo_no_se_suprimen(self):
        original = ObjetoLugar.clean
        def clean(instance):
            try:
                original(instance)
            except ValidationError as error:
                errors = error.error_dict
                errors['cantidad_mala'].append(ValidationError('Otro problema de cantidades.', code='otro'))
                errors['detalle'] = [ValidationError('Problema distinto del modelo.', code='detalle')]
                raise ValidationError(errors)
        with patch.object(ObjetoLugar, 'clean', clean):
            form = CrearObjetoLugar(self.datos(cantidad_pendiente=11))
            form.instance.lugar = self.vacio
            self.assertFalse(form.is_valid())
        self.assertEqual(list(form.errors['cantidad_mala']), [self.SUMA, 'Otro problema de cantidades.'])
        self.assertEqual(list(form.errors['detalle']), ['Problema distinto del modelo.'])

    def test_modelo_rechaza_sumas_invalidas_sin_formulario_ni_historicos_nuevos(self):
        before = self.estado()
        for malas, pendientes in ((0, 11), (6, 5)):
            obj = ObjetoLugar.objects.get(pk=self.inventario.pk)
            obj.cantidad = 10
            obj.cantidad_mala = malas
            obj.cantidad_pendiente = pendientes
            for validar in (obj.full_clean, obj.save):
                with self.subTest(malas=malas, pendientes=pendientes, validar=validar.__name__):
                    with self.assertRaises(ValidationError) as raised:
                        validar()
                    self.assertEqual(raised.exception.message_dict['cantidad_mala'], [self.SUMA])
                    self.assertEqual(self.estado(), before)

    def test_formularios_historicos_tambien_conservan_un_aviso_por_causa(self):
        for form_class in (CrearHistorico, EditarHistorico):
            with self.subTest(form=form_class.__name__):
                data = {key + '_anterior': value for key, value in self.datos(cantidad_pendiente=11).items()
                        if key != 'tipo_de_objeto'}
                data.update(objeto_del_lugar=self.inventario.pk,
                            fecha_anterior=self.inventario.fecha.strftime('%d/%m/%Y'), estado_anterior='B')
                kwargs = ({'instance': HistoricoObjeto.objects.get(pk=self.historia.pk)}
                          if form_class is EditarHistorico else {'initial': {'objeto_del_lugar': self.inventario.pk}})
                form = form_class(data, **kwargs)
                before = self.estado()
                self.assertFalse(form.is_valid())
                self.assertEqual(list(form.errors['cantidad_mala_anterior']), [self.SUMA])
                self.assertEqual(self.estado(), before)


class UnicodeSecundarioTests(DatosPrioritarios, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.crear_datos()

    def catalogos(self):
        return [(Sector, 'sector', CrearSector, EditarSector, {}), (TipoLugar, 'tipo_de_lugar', CrearTipoLugar, EditarTipoLugar, {}), (CategoriaObjeto, 'nombre_de_categoria', CrearCategoriaObjeto, EditarCategoria, {}), (Objeto, 'nombre_del_objeto', CrearObjeto, EditarObjeto, {'objeto_categoria': self.categoria})]

    def test_formularios_rechazan_equivalentes_unicode_sin_javascript(self):
        pairs = [('ÁREA Ñ', 'área ñ'), ('Café', 'Cafe\u0301'), ('Straße', 'STRASSE'), ('ΟΣ', 'ος'), (' Sala\u00a0  Azul ', 'sala azul')]
        for model, field, create, edit, extras in self.catalogos():
            for index, (first, second) in enumerate(pairs):
                with self.subTest(model=model.__name__, second=second):
                    prefix = f'{index} '
                    original = model.objects.create(**{field: prefix + first}, **extras)
                    payload = {field: prefix + second, **{k: v.pk for k,v in extras.items()}}
                    form = create(payload)
                    self.assertFalse(form.is_valid())
                    self.assertIn(field, form.errors)
                    self.assertTrue(edit({field: prefix + first, **{k:v.pk for k,v in extras.items()}}, instance=original).is_valid())

    def test_nombres_distintos_conservan_acentos_y_compatibilidad(self):
        for model, field, create, edit, extras in self.catalogos():
            for first, second in [('Cafe', 'Café'), ('Ano', 'Año'), ('Sala A', 'Sala Ａ')]:
                model.objects.create(**{field:first}, **extras)
                form = create({field:second, **{k:v.pk for k,v in extras.items()}})
                self.assertTrue(form.is_valid(), form.errors.as_json())

    def test_model_full_clean_detecta_equivalentes(self):
        for model, field, create, edit, extras in self.catalogos():
            model.objects.create(**{field:'Straße'}, **extras)
            with self.assertRaises(ValidationError):
                model(**{field:'STRASSE'}, **extras).full_clean()

    def test_indices_impiden_bypass_por_orm_y_sql_directo(self):
        for model, field, create, edit, extras in self.catalogos():
            original = model.objects.create(**{field:'Café'}, **extras)
            with self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.create(**{field:'CAFE\u0301'}, **extras)
            another = model.objects.create(**{field:'Otro nombre'}, **extras)
            with self.assertRaises(IntegrityError), transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(f'UPDATE "{model._meta.db_table}" SET "{field}"=%s WHERE id=%s', ['cafe\u0301', another.pk])
            original.refresh_from_db()
            self.assertEqual(getattr(original, field), 'Café')

    def test_post_manipulado_creacion_y_edicion_no_duplica(self):
        self.client.force_login(self.encargado)
        routes = [('crear_sector', 'editar_sector'), ('crear_tipo_lugar', 'editar_tipo_lugar'), ('crear_categoria_objeto', 'editar_categoria'), ('crear_objeto', 'editar_objeto')]
        for (model, field, create, edit, extras), (create_url, edit_url) in zip(self.catalogos(), routes):
            original = model.objects.create(**{field:'ÁREA Straße'}, **extras)
            another = model.objects.create(**{field:'Nombre de control'}, **extras)
            payload = {field:'A\u0301REA STRASSE', **{k:v.pk for k,v in extras.items()}}
            for url in (reverse(create_url), reverse(edit_url, args=[another.pk])):
                response = self.client.post(url, payload)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context['form'].errors)
            another.refresh_from_db()
            self.assertEqual(getattr(another, field), 'Nombre de control')

    def test_excel_resuelve_mismos_catalogos_unicode(self):
        self.sector.sector = 'Área Ñ'; self.sector.save()
        self.tipo_lugar.tipo_de_lugar = 'Café'; self.tipo_lugar.save()
        self.categoria.nombre_de_categoria = 'Straße'; self.categoria.save()
        self.objeto.nombre_del_objeto = 'Estación Ñ'; self.objeto.save()
        result = import_from_rows([self.fila(sector='A\u0301REA Ñ', tipo_de_lugar='CAFE\u0301', categoria='STRASSE', objeto='ESTACIO\u0301N Ñ')])
        self.assertEqual(result, {'created':0, 'updated':1, 'unchanged':0})
        self.assertEqual((Sector.objects.count(), TipoLugar.objects.count(), CategoriaObjeto.objects.count(), Objeto.objects.count()), (2,1,1,1))

    def test_colision_entre_validacion_y_guardado_no_es_error_500(self):
        self.client.force_login(self.encargado)
        from .vistas import sectores
        original = sectores.CrearSector.save
        def competitor(form, *args, **kwargs):
            Sector.objects.create(sector='STRASSE')
            return original(form, *args, **kwargs)
        with patch.object(sectores.CrearSector, 'save', competitor):
            response = self.client.post(reverse('crear_sector'), {'sector':'Straße'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())


class ConsultasLugaresTests(DatosPrioritarios, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.crear_datos()

    def test_consultas_no_crecen_por_lugar_y_enlaces_conservados(self):
        self.client.force_login(self.encargado)
        with CaptureQueriesContext(connection) as small:
            response = self.client.get(reverse('lista_lugares'))
        self.assertContains(response, reverse('editar_lugar', args=[self.origen.pk]))
        for i in range(100):
            Lugar.objects.create(nombre_del_lugar=f'Lugar SQL {i}', piso=self.piso, lugar_tipo_lugar=self.tipo_lugar)
        with CaptureQueriesContext(connection) as large:
            response = self.client.get(reverse('lista_lugares'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(small), len(large))

    def test_revocar_grupo_se_refleja_en_la_siguiente_solicitud(self):
        self.client.force_login(self.encargado)
        self.assertEqual(self.client.get(reverse('lista_lugares')).status_code, 200)
        self.encargado.groups.clear()
        self.assertEqual(self.client.get(reverse('lista_lugares')).status_code, 403)

    def test_operador_sin_edicion_y_jefe_sin_listado_global(self):
        self.client.force_login(self.operador)
        response = self.client.get(reverse('lista_lugares'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, reverse('editar_lugar', args=[self.origen.pk]))
        self.client.force_login(self.jefe)
        self.assertEqual(self.client.get(reverse('lista_lugares')).status_code, 403)

    def test_revocacion_de_asignacion_misma_sesion(self):
        self.client.force_login(self.jefe)
        url = reverse('detalle_lugar_jefe', args=[self.origen.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        AsignacionLugarJefe.objects.filter(usuario=self.jefe, lugar=self.origen).delete()
        self.assertEqual(self.client.get(url).status_code, 404)


class LoginVacioTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user('login_sintetico', password='Clave-sintetica-segura-41')

    def test_campos_vacios_no_llaman_authenticate_ni_axes(self):
        for data, expected in [({}, {'username','password'}), ({'username':'   ', 'password':'x'}, {'username'}), ({'username':self.user.username}, {'password'})]:
            with patch('django.contrib.auth.forms.authenticate') as authenticate:
                response = self.client.post(reverse('signin'), data)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(set(response.context['form'].errors), expected)
            authenticate.assert_not_called()
            self.assertEqual(AccessAttempt.objects.count(), 0)

    def test_mensajes_junto_a_cada_campo(self):
        response = self.client.post(reverse('signin'), {'username':'','password':''})
        self.assertContains(response, 'Indica tu usuario.')
        self.assertContains(response, 'Indica tu contraseña.')
        self.assertFalse(response.context['form'].non_field_errors())

    def test_intento_real_incorrecto_sigue_registrado(self):
        response = self.client.post(reverse('signin'), {'username':self.user.username, 'password':'incorrecta'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertEqual(AccessAttempt.objects.get(username=self.user.username).failures_since_start, 1)

    @override_settings(AXES_FAILURE_LIMIT=2)
    def test_axes_conserva_el_bloqueo(self):
        for _ in range(2):
            self.client.post(reverse('signin'), {'username':self.user.username, 'password':'incorrecta'})
        response = self.client.post(reverse('signin'), {'username':self.user.username, 'password':'Clave-sintetica-segura-41'})
        self.assertEqual(response.status_code, 429)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_login_valido_y_destino_seguro_conservados(self):
        response = self.client.post(reverse('signin'), {'username':self.user.username, 'password':'Clave-sintetica-segura-41', 'next':'https://externo.invalid/'})
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)

    def test_csrf_sigue_obligatorio(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse('signin'), {'username':'','password':''}).status_code, 403)


class ExcelCorruptoCacheTests(DatosPrioritarios, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.crear_datos()

    def test_no_zip_xlsx_muestra_mensaje_espanol_y_registra_detalle(self):
        with self.assertLogs('p_w_pvsa.servicios.excel', level='WARNING') as logs:
            with self.assertRaisesMessage(ValueError, MENSAJE_EXCEL_INVALIDO):
                parse_excel(io.BytesIO(b'no es un ZIP'))
        self.assertIsNotNone(logs.records[0].exc_info)

    def test_zip_sin_libro_y_xml_roto_son_archivos_invalidos(self):
        for name, content in [('irrelevante.txt', b'hola'), ('[Content_Types].xml', b'<malformado')]:
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, 'w') as z:
                z.writestr(name, content)
            with self.assertLogs('p_w_pvsa.servicios.excel', level='WARNING'):
                with self.assertRaisesMessage(ValueError, MENSAJE_EXCEL_INVALIDO):
                    parse_excel(stream)

    def test_upload_corrupto_no_expone_excepcion_ni_escribe(self):
        self.client.force_login(self.encargado)
        before = self.cantidades()
        histories = HistoricoObjeto.objects.count()
        with self.assertLogs('p_w_pvsa.servicios.excel', level='WARNING'):
            response = self.client.post(reverse('carga_masiva'), {'archivo':SimpleUploadedFile('corrupto.xlsx', b'no es un zip')})
        self.assertContains(response, MENSAJE_EXCEL_INVALIDO)
        self.assertNotContains(response, 'File is not a zip file')
        self.assertEqual(self.cantidades(), before)
        self.assertEqual(HistoricoObjeto.objects.count(), histories)

    def test_excepcion_interna_no_aparece_cruda(self):
        self.client.force_login(self.encargado)
        with patch('p_w_pvsa.vistas.excel.parse_excel', side_effect=RuntimeError('detalle interno sensible')):
            with self.assertLogs('p_w_pvsa.vistas.excel', level='ERROR'):
                response = self.client.post(reverse('carga_masiva'), {'archivo':SimpleUploadedFile('fallo.xlsx', b'x')})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'detalle interno sensible')
        self.assertContains(response, 'No se pudo procesar el archivo Excel.')

    def test_html_de_excel_carga_url_versionada_y_limites(self):
        self.client.force_login(self.encargado)
        response = self.client.get(reverse('carga_masiva'))
        self.assertContains(response, 'excel_previsualizacion.js?v=20261130-etapa4-1')
        rows, token = self.previsualizar([self.fila()])
        response = self.client.post(reverse('carga_masiva'), {'accion':'previsualizar', 'payload_json':json.dumps({'objetos_lugar':rows})})
        self.assertContains(response, 'id="btnPrevisualizar"')
        self.assertContains(response, 'max="32767"', count=4)


class MigracionSecundariaTests(DatosPrioritarios, TransactionTestCase):
    anterior = [('p_w_pvsa', '0019_tipolugar_revision_habituales')]
    actual = [('p_w_pvsa', '0020_limites_inventario_nombres_unicode')]

    def volver(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_migracion_preserva_datos_json_y_trigger_inmutable(self):
        MigrationExecutor(connection).migrate(self.anterior)
        try:
            self.crear_datos()
            self.inventario.cantidad = 11; self.inventario.save()
            tables = connection.introspection.table_names()
            def rows():
                with connection.cursor() as cursor:
                    return {table:cursor.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall() for table in tables if table != 'django_migrations'}
            before = rows()
            with connection.cursor() as cursor:
                triggers = cursor.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' ORDER BY name").fetchall()
            MigrationExecutor(connection).migrate(self.actual)
            self.assertEqual(rows(), before)
            with connection.cursor() as cursor:
                self.assertEqual(cursor.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' ORDER BY name").fetchall(), triggers)
                self.assertEqual(cursor.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
                self.assertFalse(cursor.execute('PRAGMA foreign_key_check').fetchall())
            with self.assertRaises(IntegrityError), transaction.atomic():
                HistoricoObjeto.objects.update(variante_anterior={'alterado':True})
        finally:
            self.volver()

    def test_migracion_se_detiene_ante_colisiones_sin_renombrar(self):
        MigrationExecutor(connection).migrate(self.anterior)
        duplicates = []
        try:
            for model, field, extras in [(Sector,'sector',{}),(TipoLugar,'tipo_de_lugar',{}),(CategoriaObjeto,'nombre_de_categoria',{})]:
                first = model.objects.create(**{field:'Café'})
                second = model.objects.create(**{field:'CAFE\u0301'})
                duplicates.append(second)
                with self.assertRaisesMessage(RuntimeError, 'nombres equivalentes'):
                    MigrationExecutor(connection).migrate(self.actual)
                first.refresh_from_db();second.refresh_from_db()
                self.assertEqual(getattr(first,field),'Café')
                self.assertEqual(getattr(second,field),'CAFE\u0301')
                second.delete();duplicates.remove(second)
            category = CategoriaObjeto.objects.first()
            first = Objeto.objects.create(nombre_del_objeto='Straße', objeto_categoria=category)
            second = Objeto.objects.create(nombre_del_objeto='STRASSE', objeto_categoria=category)
            duplicates.append(second)
            with self.assertRaisesMessage(RuntimeError, 'nombres equivalentes'):
                MigrationExecutor(connection).migrate(self.actual)
        finally:
            for obj in duplicates:obj.delete()
            self.volver()

    def test_migracion_se_detiene_ante_cantidad_incompatible(self):
        MigrationExecutor(connection).migrate(self.anterior)
        try:
            self.crear_datos()
            for value in (32768, 0, 1.5, 'abc'):
                with self.subTest(value=value):
                    with connection.cursor() as cursor:
                        cursor.execute('UPDATE p_w_pvsa_objetolugar SET cantidad=%s WHERE id=%s', [value, self.inventario.pk])
                    with self.assertRaisesMessage(RuntimeError, 'cantidades fuera del rango'):
                        MigrationExecutor(connection).migrate(self.actual)
                    self.assertEqual(ObjetoLugar.objects.get(pk=self.inventario.pk).cantidad, value)
        finally:
            ObjetoLugar.objects.filter(pk=self.inventario.pk).update(cantidad=10)
            self.volver()

    def test_inserciones_concurrentes_unicode_tienen_un_solo_ganador(self):
        barrier = Barrier(2)
        def create(name):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                Sector.objects.create(sector=name)
                return 'creado'
            except IntegrityError:
                return 'duplicado'
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(create, ['Straße concurrente', 'STRASSE CONCURRENTE']))
        self.assertEqual(sorted(results), ['creado','duplicado'])
        self.assertEqual(Sector.objects.count(), 1)
