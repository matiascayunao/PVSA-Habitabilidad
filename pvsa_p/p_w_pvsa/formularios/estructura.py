from ..normalizacion import ClaveNombre, clave_nombre, nombres_equivalentes
from django import forms
from django.core.exceptions import ValidationError
from .cantidades import CantidadField
from ..validaciones import MAX_CANTIDAD
from django.forms import ModelForm, formset_factory
from ..servicios.habituales import resolver_sugerencia
from ..servicios.identificadores import entero_identificador
from ..models import Sector, Ubicacion, Piso, TipoLugar, Lugar, CategoriaObjeto, Objeto, TipoObjeto, ObjetoLugar


def _normalizar_nombre(valor):
    return " ".join((valor or "").split())


class CrearSector(ModelForm):
    class Meta:
        model = Sector
        fields = ["sector"]
        widgets = {
            "sector": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Ej: Patio Norte",
                    "autocomplete": "off",
                }
            )
        }

    def clean_sector(self):
        nombre = _normalizar_nombre(self.cleaned_data.get("sector"))

        if not nombre:
            return nombre

        if Sector.objects.alias(_pvsa_nombre=ClaveNombre('sector')).filter(_pvsa_nombre=clave_nombre(nombre)).exists():
            raise forms.ValidationError(
                "Ya existe un sector con este nombre."
            )

        return nombre


class CrearUbicacion(ModelForm):
    class Meta:
        model = Ubicacion
        fields = ["ubicacion", "sector"]
        widgets = {
            "ubicacion": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Ej: Edificio Central",
                    "autocomplete": "off",
                }
            ),
            "sector": forms.Select(attrs={"class": "form-select"}),
        }

    def clean_ubicacion(self):
        nombre = _normalizar_nombre(self.cleaned_data.get("ubicacion"))
        return nombre

    def clean(self):
        cleaned = super().clean()
        nombre, sector = cleaned.get('ubicacion'), cleaned.get('sector')
        if nombre and sector and nombres_equivalentes(Ubicacion.objects.filter(sector=sector), 'ubicacion', nombre).exists():
            self.add_error('ubicacion', 'Ya existe una ubicación equivalente en este sector.')
        return cleaned


class CrearPiso(ModelForm):
    class Meta:
        model = Piso
        fields = ["piso", "ubicacion"]
        widgets = {
            "piso": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "step": "1",
                }
            ),
            "ubicacion": forms.Select(attrs={"class": "form-select"}),
        }

    def clean(self):
        cleaned = super().clean()

        piso = cleaned.get("piso")
        ubicacion = cleaned.get("ubicacion")

        if piso is not None and ubicacion:
            if Piso.objects.filter(
                piso=piso,
                ubicacion=ubicacion,
            ).exists():
                self.add_error(
                    "piso",
                    f"El piso {piso} ya existe en esta ubicación.",
                )

        return cleaned


class EditarSector(ModelForm):
    class Meta:
        model = Sector
        fields = ["sector"]
        widgets = {
            "sector": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "autocomplete": "off",
                }
            )
        }

    def clean_sector(self):
        nombre = _normalizar_nombre(self.cleaned_data.get("sector"))

        if not nombre:
            return nombre

        existe = (
            Sector.objects
            .alias(_pvsa_nombre=ClaveNombre('sector')).filter(_pvsa_nombre=clave_nombre(nombre))
            .exclude(pk=self.instance.pk)
            .exists()
        )

        if existe:
            raise forms.ValidationError(
                "Ya existe otro sector con este nombre."
            )

        return nombre


class EditarUbicacion(ModelForm):
    class Meta:
        model = Ubicacion
        fields = ["ubicacion"]
        widgets = {
            "ubicacion": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "autocomplete": "off",
                }
            )
        }

    def clean_ubicacion(self):
        nombre = _normalizar_nombre(self.cleaned_data.get("ubicacion"))

        if not nombre:
            return nombre

        existente = (
            nombres_equivalentes(Ubicacion.objects.filter(sector_id=self.instance.sector_id), 'ubicacion', nombre)
            .select_related("sector")
            .exclude(pk=self.instance.pk)
            .first()
        )

        if existente:
            raise forms.ValidationError(
                f'Ya existe la ubicación "{existente.ubicacion}" '
                f'en el sector "{existente.sector.sector}".'
            )

        return nombre


class EditarPiso(ModelForm):
    class Meta:
        model = Piso
        fields = ["piso"]
        widgets = {
            "piso": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "step": "1",
                }
            )
        }

    def clean_piso(self):
        piso = self.cleaned_data.get("piso")

        if piso is None:
            return piso

        existe = (
            Piso.objects
            .filter(
                piso=piso,
                ubicacion_id=self.instance.ubicacion_id,
            )
            .exclude(pk=self.instance.pk)
            .exists()
        )

        if existe:
            raise forms.ValidationError(
                f"El piso {piso} ya existe en esta ubicación."
            )

        return piso


class EstructuraCompletaForm(forms.Form):
    sector_existente = forms.ModelChoiceField(
        label="Sector existente",
        queryset=Sector.objects.all().order_by("sector"),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    sector_nuevo = forms.CharField(
        label="Nuevo sector",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "autocomplete": "off",
            }
        ),
    )

    ubicacion_existente = forms.ModelChoiceField(
        label="Ubicación existente",
        queryset=Ubicacion.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    ubicacion_nueva = forms.CharField(
        label="Nueva ubicación",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "autocomplete": "off",
            }
        ),
    )

    piso_existente = forms.ModelChoiceField(
        label="Piso existente",
        queryset=Piso.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    piso_nuevo = forms.IntegerField(
        label="Nuevo piso",
        required=False,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )

    tipo_lugar_existente = forms.ModelChoiceField(
        label="Tipo de lugar existente",
        queryset=TipoLugar.objects.all().order_by("tipo_de_lugar"),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    tipo_lugar_nuevo = forms.CharField(
        label="Nuevo tipo de lugar",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "autocomplete": "off",
            }
        ),
    )

    lugar_existente = forms.ModelChoiceField(
        label="Lugar existente",
        queryset=Lugar.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    lugar_nuevo = forms.CharField(
        label="Nuevo lugar",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "autocomplete": "off",
            }
        ),
    )
    lugar_es_area_comun = forms.BooleanField(
        label="¿Es un área común?",
        required=False,
        initial=False,
        widget=forms.CheckboxInput(
            attrs={
                "class": "form-check-input",
            }
        ),
        help_text=(
            "Marca esta opción para baños, comedores, "
            "vestidores u otros espacios compartidos. "
            "El QR del nuevo lugar será público inicialmente."
        ),
    )


    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        data = self.data or None

        self.fields["ubicacion_existente"].queryset = Ubicacion.objects.none()
        self.fields["piso_existente"].queryset = Piso.objects.none()
        self.fields["lugar_existente"].queryset = Lugar.objects.none()

        if not data:
            return

        def identificador(nombre):
            try:
                return entero_identificador(data.get(nombre))
            except (ValueError, TypeError):
                return None

        sector_id = identificador("sector_existente")
        ubicacion_id = identificador("ubicacion_existente")
        piso_id = identificador("piso_existente")
        tipo_lugar_id = identificador("tipo_lugar_existente")

        if sector_id is not None:
            self.fields["ubicacion_existente"].queryset = (
                Ubicacion.objects
                .filter(sector_id=sector_id)
                .order_by("ubicacion")
            )

        if ubicacion_id is not None:
            self.fields["piso_existente"].queryset = (
                Piso.objects
                .filter(ubicacion_id=ubicacion_id)
                .order_by("piso")
            )

        if piso_id is not None and tipo_lugar_id is not None:
            self.fields["lugar_existente"].queryset = (
                Lugar.objects
                .filter(
                    piso_id=piso_id,
                    lugar_tipo_lugar_id=tipo_lugar_id,
                )
                .order_by("nombre_del_lugar")
            )

    def clean(self):
        cleaned = super().clean()

        def texto(valor):
            return " ".join((valor or "").split())

        pares = (
            ("sector_existente", "sector_nuevo", "sector"),
            ("ubicacion_existente", "ubicacion_nueva", "ubicación"),
            ("piso_existente", "piso_nuevo", "piso"),
            ("tipo_lugar_existente", "tipo_lugar_nuevo", "tipo de lugar"),
            ("lugar_existente", "lugar_nuevo", "lugar"),
        )

        for existente, nuevo, nombre in pares:
            valor_existente = cleaned.get(existente)
            valor_nuevo = cleaned.get(nuevo)

            if isinstance(valor_nuevo, str):
                valor_nuevo = texto(valor_nuevo)
                cleaned[nuevo] = valor_nuevo

            vacio_nuevo = valor_nuevo in (None, "")

            if valor_existente and not vacio_nuevo:
                self.add_error(
                    nuevo,
                    f"Selecciona un {nombre} existente o crea uno nuevo, no ambos.",
                )
            elif not valor_existente and vacio_nuevo:
                self.add_error(
                    nuevo,
                    f"Selecciona un {nombre} existente o crea uno nuevo.",
                )

        sector_nuevo = cleaned.get("sector_nuevo")
        if sector_nuevo and Sector.objects.alias(_pvsa_nombre=ClaveNombre('sector')).filter(_pvsa_nombre=clave_nombre(sector_nuevo)).exists():
            self.add_error(
                "sector_nuevo",
                "Ya existe un sector con este nombre. Selecciónalo como existente.",
            )

        ubicacion_nueva = cleaned.get("ubicacion_nueva")
        if ubicacion_nueva:
            existente = (
                nombres_equivalentes(Ubicacion.objects.filter(sector=cleaned.get('sector_existente')), 'ubicacion', ubicacion_nueva)
                .select_related("sector")
                .first()
            )
            if existente:
                self.add_error(
                    "ubicacion_nueva",
                    f"Ya existe esta ubicación en el sector {existente.sector.sector}. "
                    "Selecciónala como existente.",
                )
            elif Ubicacion.objects.filter(ubicacion=ubicacion_nueva).exists():
                self.add_error(
                    "ubicacion_nueva",
                    "Ya existe una ubicación con ese nombre en otro sector; actualmente los nombres exactos deben ser únicos.",
                )

        piso_nuevo = cleaned.get("piso_nuevo")
        ubicacion_existente = cleaned.get("ubicacion_existente")

        if piso_nuevo not in (None, "") and ubicacion_existente:
            if Piso.objects.filter(
                ubicacion=ubicacion_existente,
                piso=piso_nuevo,
            ).exists():
                self.add_error(
                    "piso_nuevo",
                    "Este piso ya existe en la ubicación seleccionada.",
                )

        tipo_lugar_nuevo = cleaned.get("tipo_lugar_nuevo")
        if tipo_lugar_nuevo and TipoLugar.objects.alias(_pvsa_nombre=ClaveNombre('tipo_de_lugar')).filter(_pvsa_nombre=clave_nombre(tipo_lugar_nuevo)).exists():
            self.add_error(
                "tipo_lugar_nuevo",
                "Ya existe un tipo de lugar con este nombre. Selecciónalo como existente.",
            )

        lugar_existente = cleaned.get("lugar_existente")
        lugar_nuevo = cleaned.get("lugar_nuevo")
        piso_existente = cleaned.get("piso_existente")
        tipo_lugar_existente = cleaned.get("tipo_lugar_existente")

        if lugar_existente:
            if not piso_existente or not tipo_lugar_existente:
                self.add_error(
                    "lugar_existente",
                    "Para usar un lugar existente debes seleccionar un piso y tipo de lugar existentes.",
                )
            elif (
                lugar_existente.piso_id != piso_existente.id
                or lugar_existente.lugar_tipo_lugar_id != tipo_lugar_existente.id
            ):
                self.add_error(
                    "lugar_existente",
                    "El lugar seleccionado no coincide con el piso y tipo de lugar elegidos.",
                )

        if lugar_nuevo and piso_existente:
            if nombres_equivalentes(Lugar.objects.filter(piso=piso_existente), 'nombre_del_lugar', lugar_nuevo).exists():
                self.add_error(
                    "lugar_nuevo",
                    "Ya existe un lugar con este nombre en el piso seleccionado.",
                )

        return cleaned


class ObjetoLugarFilaForm(forms.Form):
    sugerencia_habitual = forms.CharField(required=False, max_length=120, widget=forms.HiddenInput)

    def __init__(self, *args, tipo_lugar=None, **kwargs):
        self.tipo_lugar = tipo_lugar
        super().__init__(*args, **kwargs)

    def limpiar_sugerencia(self, cleaned):
        sugerencia = resolver_sugerencia(cleaned["sugerencia_habitual"], self.tipo_lugar)
        for campo, clave in [("categoria_existente", "categoria_id"), ("objeto_existente", "objeto_id"), ("tipo_objeto_existente", "tipo_objeto_id")]:
            valor = cleaned.get(campo)
            if valor and valor.pk != sugerencia[clave]:
                raise forms.ValidationError("Los datos de la sugerencia fueron modificados. Selecciónala nuevamente.")
        for campo, clave in [("categoria_nueva", "categoria_nombre"), ("objeto_nuevo", "objeto_nombre")]:
            if cleaned.get(campo) and _normalizar_nombre(cleaned[campo]) != sugerencia[clave]:
                raise forms.ValidationError("Los datos de la sugerencia fueron modificados. Selecciónala nuevamente.")
        if cleaned.get("marca") or cleaned.get("material"):
            raise forms.ValidationError("La variante no corresponde a la sugerencia seleccionada.")
        cleaned["categoria_existente"] = CategoriaObjeto.objects.filter(pk=sugerencia["categoria_id"]).first()
        cleaned["objeto_existente"] = Objeto.objects.filter(pk=sugerencia["objeto_id"]).first()
        cleaned["tipo_objeto_existente"] = TipoObjeto.objects.filter(pk=sugerencia["tipo_objeto_id"]).first()
        cleaned["categoria_nueva"] = "" if cleaned["categoria_existente"] else sugerencia["categoria_nombre"]
        cleaned["objeto_nuevo"] = "" if cleaned["objeto_existente"] else sugerencia["objeto_nombre"]
        cleaned["_sugerencia"] = sugerencia
        return self.validar_cantidades(cleaned)

    categoria_existente = forms.ModelChoiceField(
        label="Categoría existente",
        queryset=CategoriaObjeto.objects.all().order_by("nombre_de_categoria"),
        required=False,
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
    )
    categoria_nueva = forms.CharField(
        label="Nueva categoría",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
                "autocomplete": "off",
            }
        ),
    )

    objeto_existente = forms.ModelChoiceField(
        label="Objeto existente",
        queryset=(
            Objeto.objects
            .select_related("objeto_categoria")
            .all()
            .order_by(
                "objeto_categoria__nombre_de_categoria",
                "nombre_del_objeto",
            )
        ),
        required=False,
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
    )
    objeto_nuevo = forms.CharField(
        label="Nuevo objeto",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
                "autocomplete": "off",
            }
        ),
    )

    tipo_objeto_existente = forms.ModelChoiceField(
        label="Variante existente",
        queryset=(
            TipoObjeto.objects
            .select_related("objeto")
            .all()
            .order_by("objeto__nombre_del_objeto", "marca", "material")
        ),
        required=False,
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
    )
    marca = forms.CharField(
        label="Marca",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
                "autocomplete": "off",
            }
        ),
    )
    material = forms.CharField(
        label="Material",
        max_length=100,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "form-control form-control-sm",
                "autocomplete": "off",
            }
        ),
    )

    cantidad = CantidadField(
        max_value=MAX_CANTIDAD,
        label="Cantidad total",
        min_value=1,
        required=False,
        widget=forms.NumberInput(
            attrs={"class": "form-control form-control-sm"}
        ),
    )
    estado = forms.ChoiceField(
        label="Estado",
        required=False,
        choices=ObjetoLugar.ESTADO,
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
    )
    detalle = forms.CharField(
        label="Detalle",
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={"class": "form-control form-control-sm"}
        ),
    )
    importancia = forms.TypedChoiceField(
        label="Importancia",
        required=False,
        coerce=int,
        choices=(
            (1, "Baja"),
            (2, "Media"),
            (3, "Alta / Crítica"),
        ),
        initial=1,
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
    )
    cantidad_mala = CantidadField(
        max_value=MAX_CANTIDAD,
        label="Con falla",
        min_value=0,
        required=False,
        initial=0,
        widget=forms.NumberInput(
            attrs={"class": "form-control form-control-sm"}
        ),
    )
    cantidad_pendiente = CantidadField(
        max_value=MAX_CANTIDAD,
        label="Por revisar",
        min_value=0,
        required=False,
        initial=0,
        widget=forms.NumberInput(
            attrs={"class": "form-control form-control-sm"}
        ),
    )
    minimo_operativo = CantidadField(
        max_value=MAX_CANTIDAD,
        label="Mínimo operativo",
        min_value=1,
        required=False,
        initial=1,
        widget=forms.NumberInput(
            attrs={"class": "form-control form-control-sm"}
        ),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("sugerencia_habitual"):
            return self.limpiar_sugerencia(cleaned)

        def texto(valor):
            return " ".join((valor or "").split())

        fields_to_check = [
            "categoria_existente",
            "categoria_nueva",
            "objeto_existente",
            "objeto_nuevo",
            "tipo_objeto_existente",
            "marca",
            "material",
            "cantidad",
            "detalle",
        ]

        cantidades_indicadas = any(
            nombre in cleaned and cleaned[nombre] not in (None, self.fields[nombre].initial)
            for nombre in ("cantidad_mala", "cantidad_pendiente", "minimo_operativo", "importancia")
        )
        if not cantidades_indicadas and not any(
            cleaned.get(field) not in (None, "", 0)
            for field in fields_to_check
        ):
            cleaned["__empty__"] = True
            return cleaned

        categoria_existente = cleaned.get("categoria_existente")
        categoria_nueva = texto(cleaned.get("categoria_nueva"))
        objeto_existente = cleaned.get("objeto_existente")
        objeto_nuevo = texto(cleaned.get("objeto_nuevo"))
        tipo_existente = cleaned.get("tipo_objeto_existente")
        marca = texto(cleaned.get("marca"))
        material = texto(cleaned.get("material"))

        cleaned["categoria_nueva"] = categoria_nueva
        cleaned["objeto_nuevo"] = objeto_nuevo
        cleaned["marca"] = marca
        cleaned["material"] = material

        if categoria_existente and categoria_nueva:
            self.add_error(
                "categoria_nueva",
                "Usa una categoría existente o crea una nueva, no ambas.",
            )
        elif not categoria_existente and not categoria_nueva:
            self.add_error(
                "categoria_nueva",
                "Selecciona una categoría existente o crea una nueva.",
            )

        if categoria_nueva and CategoriaObjeto.objects.alias(_pvsa_nombre=ClaveNombre('nombre_de_categoria')).filter(_pvsa_nombre=clave_nombre(categoria_nueva)).exists():
            self.add_error(
                "categoria_nueva",
                "Esta categoría ya existe. Selecciónala como existente.",
            )

        if objeto_existente and objeto_nuevo:
            self.add_error(
                "objeto_nuevo",
                "Usa un objeto existente o crea uno nuevo, no ambos.",
            )
        elif not objeto_existente and not objeto_nuevo:
            self.add_error(
                "objeto_nuevo",
                "Selecciona un objeto existente o crea uno nuevo.",
            )

        if objeto_nuevo and Objeto.objects.alias(_pvsa_nombre=ClaveNombre('nombre_del_objeto')).filter(_pvsa_nombre=clave_nombre(objeto_nuevo)).exists():
            self.add_error(
                "objeto_nuevo",
                "Este objeto ya existe. Selecciónalo como existente.",
            )

        if (
            categoria_existente
            and objeto_existente
            and objeto_existente.objeto_categoria_id != categoria_existente.id
        ):
            self.add_error(
                "objeto_existente",
                "El objeto seleccionado no pertenece a la categoría elegida.",
            )

        if tipo_existente and (marca or material):
            self.add_error(
                "tipo_objeto_existente",
                "Usa una variante existente o escribe marca/material para crear una nueva, no ambas.",
            )

        if (
            tipo_existente
            and objeto_existente
            and tipo_existente.objeto_id != objeto_existente.id
        ):
            self.add_error(
                "tipo_objeto_existente",
                "La variante seleccionada no pertenece al objeto elegido.",
            )

        if (
            not tipo_existente
            and marca.casefold() in ("", "sin marca")
            and material.casefold() in ("", "sin material")
        ):
            marca = material = ""
            cleaned["marca"] = marca
            cleaned["material"] = material

        if not tipo_existente and objeto_existente:
            if not marca and not material:
                variantes = list(TipoObjeto.objects.filter(objeto=objeto_existente).order_by("pk"))
                for solo_vacios in (True, False):
                    existente = next((variante for variante in variantes if
                        texto(variante.marca).casefold() in (("",) if solo_vacios else ("", "sin marca"))
                        and texto(variante.material).casefold() in (("",) if solo_vacios else ("", "sin material"))
                    ), None)
                    if existente is not None:
                        cleaned["tipo_objeto_existente"] = existente
                        return self.validar_cantidades(cleaned)

            marca_normalizada = marca.casefold()
            material_normalizado = material.casefold()

            for existente in TipoObjeto.objects.filter(objeto=objeto_existente):
                if (
                    (existente.marca or "").strip().casefold()
                    == marca_normalizada
                    and
                    (existente.material or "").strip().casefold()
                    == material_normalizado
                ):
                    self.add_error(
                        "tipo_objeto_existente",
                        "Esta variante ya existe. Selecciónala como variante existente.",
                    )
                    break

        return self.validar_cantidades(cleaned)

    def validar_cantidades(self, cleaned):
        cantidad = cleaned.get("cantidad")
        cantidad_mala = cleaned.get("cantidad_mala") or 0
        cantidad_pendiente = cleaned.get("cantidad_pendiente") or 0
        minimo_operativo = cleaned.get("minimo_operativo") or 1

        if any(campo in self.errors for campo in ("cantidad", "cantidad_mala", "cantidad_pendiente", "minimo_operativo")):
            return cleaned

        if cantidad in (None, ""):
            self.add_error(
                "cantidad",
                "Indica la cantidad total.",
            )
        else:
            if cantidad_mala + cantidad_pendiente > cantidad:
                self.add_error(None, ValidationError(
                    "La suma de unidades con falla y por revisar no puede superar la cantidad total.", code="cantidad_suma"
                ))

            if minimo_operativo > cantidad:
                self.add_error(
                    "minimo_operativo",
                    ValidationError("El mínimo operativo no puede ser mayor que la cantidad total.", code="cantidad_minimo"),
                )

        cleaned["importancia"] = cleaned.get("importancia") or 1
        cleaned["cantidad_mala"] = cantidad_mala
        cleaned["cantidad_pendiente"] = cantidad_pendiente
        cleaned["minimo_operativo"] = minimo_operativo
        cleaned["__empty__"] = False

        return cleaned


ObjetoLugarFilaFormSet = formset_factory(
    ObjetoLugarFilaForm,
    extra=1,
    can_delete=False,
    max_num=1000,
    validate_max=True,
    absolute_max=1000,
)
