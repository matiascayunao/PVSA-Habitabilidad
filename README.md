# PVSA — Sistema de Gestión de Habitabilidad e Inventarios

PVSA es una aplicación web para la gestión de habitabilidad de instalaciones portuarias. Permite administrar la distribución de los espacios físicos, los inventarios de mobiliario y equipamiento, su estado de operatividad y las incidencias asociadas a cada lugar.

El proyecto nace de la necesidad de centralizar información que anteriormente se administraba mediante planillas Excel. La carga y exportación de archivos Excel se mantienen como parte del sistema, principalmente para el registro inicial, la actualización masiva y la consulta de información fuera de la aplicación.

El sistema está desarrollado con Python, Django, HTML, CSS y JavaScript. Utiliza SQLite en el entorno de desarrollo, openpyxl para el procesamiento de archivos Excel, Pillow para el manejo de imágenes y qrcode para la generación de códigos QR.

## Instalación y ejecución local

### Requisitos

- Python compatible con Django y las dependencias declaradas en `requirements.txt`.
- Una copia del repositorio.
- PowerShell o CMD en Windows.
- Un navegador web actualizado.

Desde la carpeta raíz del proyecto, instalar las dependencias en un entorno virtual:

```powershell
cd pvsa_p
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ..\requirements.txt
```

Si ya existe un entorno virtual con las dependencias instaladas, no es necesario volver a crearlo.

Para una instalación nueva, configurar primero las variables de entorno necesarias. A continuación, preparar la base de datos y crear la cuenta administrativa inicial:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
```

Estos pasos corresponden a una instalación nueva. Si se dispone de una base de datos existente, se debe revisar su configuración y el estado de las migraciones antes de efectuar cambios. No es necesario crear nuevamente los usuarios al iniciar el sistema.

### Inicio del servidor

Desde la carpeta `pvsa_p`, ejecutar:

```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

Con el entorno virtual activado, también se puede utilizar `py manage.py runserver`.

La aplicación queda disponible en <http://127.0.0.1:8000/>.

No se requiere Visual Studio Code para ejecutar el proyecto. El servidor `runserver` es de desarrollo y no debe utilizarse como servidor de producción.

## Funcionamiento

### Estructura de las instalaciones

Los espacios físicos se organizan mediante la siguiente jerarquía:

```text
Sector
└── Ubicación
    └── Piso
        └── Lugar
```

Un sector agrupa instalaciones o dependencias. Cada ubicación contiene uno o más pisos, en los que se registran los lugares específicos, como oficinas, baños, vestidores, comedores, salas de reuniones, bodegas o salas técnicas.

Cada lugar tiene un tipo asociado, puede clasificarse como área común y dispone de su propio inventario y configuración QR. Los lugares pueden registrarse sin inventario y completarse posteriormente.

Los sectores, ubicaciones, pisos, tipos de lugar y lugares se administran desde sus respectivos módulos. Los selectores dependientes mantienen la relación entre los distintos niveles de la estructura y se actualizan al cambiar la selección superior.

### Catálogos e inventarios

Los catálogos organizan los elementos mediante categorías, objetos y variantes. Una variante identifica las características de un objeto, entre ellas su marca y material. La marca y el material son opcionales; la asociación con una variante es obligatoria para registrar un inventario.

Cada registro de inventario contiene la siguiente información:

- Lugar, categoría, objeto y variante.
- Cantidad total, unidades con fallas y unidades pendientes de revisión.
- Mínimo operativo e importancia (Baja, Media o Alta).
- Condición, porcentaje de operatividad, detalle y fecha.

Las unidades en funcionamiento se obtienen a partir del total, descontando las unidades con fallas y pendientes. Las cantidades deben ser enteras y válidas, la suma de fallas y pendientes no puede superar el total y el mínimo operativo debe estar dentro del rango permitido.

No se permite registrar más de una vez la misma variante en un mismo lugar. Las validaciones se realizan tanto en los formularios como en el servidor.

La búsqueda de nombres y las comprobaciones de duplicados consideran mayúsculas, minúsculas, espacios y representaciones Unicode equivalentes. No se eliminan las diferencias reales entre caracteres acentuados y no acentuados: `Cafe` y `Café`, por ejemplo, pueden representar nombres distintos.

La resolución de ubicaciones durante una importación considera el sector correspondiente. Se mantiene la restricción de unicidad global del nombre exacto de ubicación en el esquema actual. Si esa restricción impide una creación o existen varios destinos equivalentes, la operación se rechaza sin seleccionar una ubicación arbitrariamente.

### Registro completo y objetos habituales

El módulo Registro completo permite registrar la estructura de un lugar y sus inventarios en un mismo formulario. Se pueden utilizar entidades existentes o incorporar nuevas cuando corresponda, evitando repetir la creación de catálogos y estructuras.

Los objetos habituales se configuran por tipo de lugar y se utilizan como sugerencias al registrar inventarios. La configuración admite variantes, importancia y orden; las sugerencias pueden complementarse con los habituales virtuales disponibles en el sistema.

Un registro completo puede combinar varios habituales con objetos agregados manualmente. Antes de guardar, se pueden ajustar las cantidades, los mínimos operativos y la importancia de cada fila, así como retirar los elementos que no correspondan al lugar.

Las filas sugeridas conservan la importancia configurada y se comprueba que las variantes no estén repetidas. Cuando se detectan datos inválidos, el formulario conserva los valores introducidos y presenta los errores junto a los campos o filas afectados. El resumen de validación permite localizar los errores sin repetir innecesariamente los mensajes.

### Operatividad

La operatividad se calcula a partir de las cantidades registradas y las reglas de mínimo operativo. Las unidades pendientes de revisión aportan el equivalente a 0,5 unidades funcionales. La importancia de cada inventario interviene en la ponderación del resultado del lugar.

La clasificación utilizada en los filtros de inventario es:

| Condición | Operatividad |
| --- | --- |
| Crítico | Inferior al 50 % |
| Requiere atención | Desde el 50 % hasta menos del 80 % |
| Operativo | Desde el 80 % |

Según la regla de negocio vigente, un lugar sin inventarios tiene una operatividad del 100 %. Esto representa el valor asignado por el sistema en ausencia de inventarios y no una inspección que certifique el estado físico del lugar.

### Históricos y actualización de inventarios

Los cambios relevantes de inventario generan registros históricos con los valores anteriores. Esto permite consultar la evolución de cantidades, condiciones, mínimos, importancia y demás antecedentes conservados por el sistema. Los traslados también mantienen la trazabilidad correspondiente.

Los históricos incluyen opciones de búsqueda, filtrado, ordenamiento y paginación. La consulta conserva la identidad histórica de los registros y de sus variantes. La eliminación ordinaria de inventarios con históricos asociados está restringida por las reglas de integridad.

Las funciones administrativas de edición y eliminación de históricos están disponibles para los perfiles administrativos autorizados, sujetas a las restricciones del sistema. Las jefaturas solo pueden consultar los históricos de sus lugares autorizados y no tienen permisos para editarlos ni eliminarlos.

El sistema detecta formularios de inventario desactualizados. Si un inventario se modifica desde otra sesión o pestaña después de abrir un formulario de edición, se rechaza el guardado obsoleto para evitar sobrescribir los cambios posteriores.

### Importación y exportación Excel

El módulo de carga masiva admite archivos en el formato normalizado de importación y archivos con la estructura de exportación generada por PVSA.

La exportación distribuye la información por sector y ubicación e incluye los datos de la estructura y de los inventarios: categoría, objeto, tipo, cantidad, estado, detalle, fecha, marca, material, fallas, pendientes, mínimo e importancia. También contempla las ubicaciones y los lugares sin inventarios.

La importación permite crear estructuras, catálogos e inventarios, además de actualizar registros existentes. El archivo se valida antes de aplicar los cambios y se presenta una previsualización para su revisión. La cancelación de una previsualización no modifica los inventarios.

Durante la carga se comprueban los encabezados, campos obligatorios, cantidades, relaciones y duplicados. Se reutilizan las entidades existentes cuando se identifican inequívocamente. La resolución de variantes distingue los atributos vacíos de los textos literales `Sin marca` y `Sin material`, manteniendo la compatibilidad con los registros existentes.

Las filas idénticas repetidas se contabilizan una sola vez. Las filas contradictorias o con destinos ambiguos se rechazan. La normalización de nombres evita generar estructuras duplicadas por diferencias de mayúsculas, espacios o representación Unicode.

La confirmación de una importación distingue entre inventarios creados, actualizados y sin cambios. Una modificación efectiva conserva el identificador del inventario y genera el histórico correspondiente. Los registros sin cambios no requieren un nuevo guardado ni generan históricos adicionales.

Si la información cambia después de preparar la previsualización, la confirmación obsoleta se rechaza. También se impide confirmar dos veces la misma previsualización.

### Estado general

La sección Estado general (Resumen general) presenta indicadores, gráficos y tablas sobre la información registrada en PVSA. Incluye la clasificación de sectores y ubicaciones por estado, la distribución de lugares por tipo, las ubicaciones con mayor cantidad de unidades con fallas y los objetos que requieren atención.

Los recuentos de lugares físicos incluyen los espacios sin inventario. Los indicadores de inventario se calculan sobre los registros correspondientes a los filtros aplicados.

La sección dispone de filtros por sector, ubicación, piso, tipo de lugar, categoría, objeto, variante, condición, marca y material. También permite ordenar los resultados, seleccionar las secciones visibles y restablecer los filtros.

Los gráficos incorporan información contextual al interactuar con sus segmentos, identificando los sectores o ubicaciones correspondientes y sus porcentajes. Los datos decimales se presentan de forma consistente con el formato en español de Chile.

### Áreas propias y áreas comunes

Los lugares pueden asignarse a una jefatura o clasificarse como áreas comunes. La asignación permite que una jefatura gestione los inventarios de sus propios espacios y consulte sus históricos dentro de los permisos establecidos.

Las áreas comunes se utilizan para espacios compartidos, como baños, vestidores o comedores. Las jefaturas autorizadas pueden consultarlas y reportar incidencias, sin que ello implique permisos de edición sobre sus inventarios ni acceso a los lugares de otros departamentos.

### Incidencias y códigos QR

Las incidencias se asocian a un lugar y permiten registrar una descripción, fotografías, estado y antecedentes de atención. El seguimiento contempla los estados Nuevo, En revisión y Resuelto, junto con las observaciones, fechas y usuario de atención correspondientes.

Cada lugar puede disponer de un código QR descargable. Su configuración admite acceso público, privado o deshabilitado:

- Público: permite enviar un reporte de incidencia sin iniciar sesión.
- Privado: requiere autenticación y permisos sobre el recurso solicitado.
- Deshabilitado: impide el acceso mediante el enlace QR hasta que se habilite nuevamente.

La clasificación del lugar como área común interviene en la configuración inicial de visibilidad. El personal administrativo autorizado puede modificarla posteriormente sin alterar la clasificación del lugar.

El acceso público mediante QR no equivale a una cuenta del sistema ni concede acceso a inventarios, históricos o fotografías privadas.

Los enlaces QR deben generarse utilizando una dirección accesible desde los dispositivos que los escanearán. Una dirección local como `127.0.0.1` solo es válida en el equipo que ejecuta el servidor.

## Usuarios y permisos

El sistema contempla tres perfiles internos. El uso de jefaturas es opcional y depende de cómo se distribuyan las responsabilidades dentro de la organización.

### Administrador técnico del sistema

Corresponde a una cuenta Django con privilegios de superusuario (`is_superuser=True`). Tiene acceso completo a las funciones de PVSA, la administración de cuentas, grupos, permisos, jefaturas, asignaciones y Django Admin. Su función incluye la configuración y el soporte técnico del sistema.

### Encargado de habitabilidad

Es el perfil operativo principal de PVSA. Administra las estructuras, catálogos, habituales, inventarios, históricos, cargas Excel, incidencias, códigos QR y el Estado general.

No puede administrar usuarios, grupos, permisos, jefaturas ni asignaciones de otros usuarios, ni acceder a Django Admin. En la implementación corresponde al grupo Django `Administrador`.

### Jefe de departamento

Corresponde al grupo Django `Jefe de departamento`. Puede consultar y actualizar los inventarios de sus lugares asignados de acuerdo con los permisos disponibles, consultar sus históricos en modo de solo lectura y utilizar las funciones autorizadas de incidencias y áreas comunes.

No tiene acceso global a los catálogos administrativos, a los inventarios de otros departamentos ni a la administración de cuentas. Una jefatura sin lugares asignados no obtiene acceso a inventarios privados por conocer su dirección o identificador.

### Acceso público

Los visitantes sin autenticación pueden reportar incidencias únicamente mediante los QR públicos habilitados. No constituyen un grupo de usuarios de Django.

| Función | Administrador técnico | Encargado de habitabilidad | Jefe de departamento | Visitante |
| --- | --- | --- | --- | --- |
| Estructuras y catálogos | Completa | Completa | Consulta según permisos | No |
| Inventarios | Completa | Completa | Lugares asignados | No |
| Configuración de habituales | Sí | Sí | Sin administración global | No |
| Consulta de históricos | Global | Global | Lugares autorizados | No |
| Edición y eliminación administrativa de históricos | Según restricciones | Según restricciones | No | No |
| Excel y Estado general | Sí | Sí | Según funciones autorizadas | No |
| Incidencias | Completa | Completa | Según permisos | Reporte QR público |
| Configuración QR | Completa | Completa | Según permisos | No |
| Usuarios, jefaturas y asignaciones | Sí | No | No | No |
| Django Admin | Sí | No | No | No |

Las restricciones se aplican en el servidor, independientemente de que los botones o enlaces estén visibles en la interfaz.

## Organización del código

El proyecto utiliza la estructura de Django y separa la implementación por responsabilidades. La lógica de inventarios, estructuras, Excel y otras operaciones se concentra en servicios, mientras que los formularios y modelos mantienen sus respectivas validaciones.

```text
.
├── README.md
├── requirements.txt
└── pvsa_p/
    ├── manage.py
    ├── mysite/                  # Configuración del proyecto y rutas principales
    └── p_w_pvsa/
        ├── administracion/      # Configuración de Django Admin
        ├── formularios/         # Formularios y validación de entradas
        ├── modelos/             # Modelos, relaciones y restricciones
        ├── servicios/           # Lógica de negocio y operaciones
        ├── vistas/              # Solicitudes HTTP y respuestas
        ├── migrations/          # Migraciones de Django
        ├── templates/           # Plantillas HTML y componentes reutilizables
        ├── static/              # CSS y módulos JavaScript
        ├── normalizacion.py     # Normalización de nombres
        ├── validaciones.py      # Validaciones compartidas
        ├── tests.py             # Pruebas automatizadas
        └── tests_secundarios.py  # Pruebas complementarias
```

La modularización incluye los formularios de cantidades, la configuración de habituales, la previsualización Excel y los estados de validación de formularios en JavaScript. Los nombres de los módulos internos se mantienen por compatibilidad con las referencias existentes.

## Seguridad y conservación de datos

PVSA utiliza autenticación de Django, controles de acceso por perfil y asignación, protección CSRF y protección frente a intentos reiterados de inicio de sesión mediante django-axes.

El cierre de sesión requiere una solicitud POST válida con protección CSRF. Las solicitudes GET a `/logout/` se rechazan con HTTP 405 y mantienen la sesión activa. Las solicitudes POST sin un token CSRF válido se rechazan con HTTP 403. Los accesos denegados y recursos inexistentes cuentan con páginas controladas en español (403 y 404), sin exposición de información de depuración en la configuración normal.

Las fotografías privadas se entregan mediante vistas que verifican la autenticación y los permisos correspondientes. No deben publicarse directamente como archivos estáticos ni mediante una ruta abierta de almacenamiento.

La protección de la integridad incluye validación de relaciones e identificadores, control de duplicados, conservación de la identidad histórica y detección de actualizaciones obsoletas.

La base de datos, los archivos privados, las claves de configuración, las credenciales y los archivos de respaldo no forman parte de los datos que deben publicarse en el repositorio. La recuperación de una instalación debe contemplar conjuntamente la base de datos, el almacenamiento de fotografías y una versión compatible del código.

## Comprobaciones técnicas

Los siguientes comandos se ejecutan desde `pvsa_p` con las dependencias instaladas:

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py showmigrations
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

Para ejecutar las pruebas automatizadas en un entorno de pruebas autorizado:

```powershell
.\.venv\Scripts\python.exe manage.py test p_w_pvsa
```

Django utiliza una base de datos de pruebas para la ejecución de la suite. Este procedimiento no debe realizarse configurando la base de datos operativa como destino de las pruebas ni utilizarse para alterar información real.


## Estado de validación

Última revisión funcional: 2 de diciembre de 2026.

La versión actual fue revisada mediante comprobaciones técnicas, solicitudes HTTP y recorridos reales en el navegador, utilizando registros sintéticos para las operaciones de escritura. Se verificaron, entre otros, los siguientes aspectos:

- Creación y edición de los ocho tipos de entidades de estructura y catálogo, validación de campos, selectores dependientes, nombres equivalentes y relaciones inválidas.
- Registro completo con varios inventarios, habituales de distintas importancias, objetos manuales y eliminación de filas antes de guardar.
- Altas y actualizaciones de inventarios, conservación de campos tras errores y rechazo de ediciones desactualizadas.
- Operatividad del 0 % al 100 %, valores próximos a los límites del 50 % y 80 %, ponderación por importancia y lugares sin inventario.
- Exportación, importación, actualización masiva, reimportación sin cambios, rechazo de archivos inválidos, contadores de resultados, conservación de históricos y confirmaciones obsoletas o repetidas.
- Previsualización de una exportación completa de 13 hojas y 61 filas. En una comprobación posterior se conciliaron 65 inventarios y 24 lugares con los datos visibles en la aplicación, sin confirmar modificaciones sobre los registros operacionales.
- Seguimiento de incidencias, acceso a fotografías privadas, configuración de QR, descarga, decodificación y consulta de sus enlaces.
- Permisos de los tres perfiles internos, accesos a lugares asignados y no asignados, protección de históricos frente a escrituras de jefaturas, CSRF y cierre de sesión.
- Comprobaciones responsive en anchuras de 320, 390, 768, 1024, 1280 y 1920 píxeles, incluyendo mediciones de desbordamiento e interacciones representativas con menús, formularios, filtros y gráficos.

En las últimas comprobaciones técnicas se verificó la integridad de SQLite, sus claves foráneas y la ausencia de migraciones pendientes. El esquema aplicado se mantiene hasta la migración `0020`.

Las últimas correcciones funcionales, centradas en la normalización de ubicaciones, la compatibilidad de variantes y los resultados de las importaciones Excel, se incorporaron a la rama `main`.

La validación local se considera satisfactoria en los recorridos ejecutados, sin defectos funcionales importantes conocidos pendientes de corrección. La suite actual contiene 113 métodos de prueba identificados; no se ejecutó completa sobre esta última versión. Quedan fuera de la validación realizada la navegación real entre páginas de históricos con más de 50 registros, el escaneo físico de QR desde un teléfono y una matriz exhaustiva de navegadores, resoluciones y combinaciones de formularios.

## Despliegue en producción

La instalación definitiva requiere adaptar el proyecto a la infraestructura de la organización. Antes de habilitar el sistema para sus usuarios, el responsable técnico debe configurar y comprobar:

- Servidor de aplicación y servidor web adecuados para Django.
- Dominio o dirección de acceso, HTTPS y configuración de los enlaces QR.
- Variables de entorno, clave secreta, hosts permitidos y orígenes CSRF.
- Desactivación de la depuración, cookies seguras y demás controles de seguridad según el entorno.
- Base de datos y almacenamiento persistente, archivos estáticos y fotografías privadas.
- Cuentas definitivas, permisos y asignaciones. Las cuentas y registros sintéticos de validación no deben confundirse con datos operacionales.
- Política de respaldos, recuperación, registros de aplicación y monitorización.
- Correo SMTP cuando se utilicen funciones que dependan de ese servicio.

La revisión de producción puede iniciarse con `manage.py check --deploy`, ejecutado con la configuración del entorno correspondiente. Este comando no sustituye las pruebas de aceptación ni de seguridad en la infraestructura definitiva.

El repositorio mantiene el código de la aplicación en la rama `main`. La configuración específica de cada instalación y los datos operativos deben gestionarse fuera del código versionado.