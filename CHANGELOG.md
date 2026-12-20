# Registro de cambios

Todos los cambios relevantes de este proyecto se documentan en este archivo.

El formato se basa en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto sigue el [versionado semántico](https://semver.org/lang/es/).

## [Sin publicar]

### Seguridad

- Se amplía la detección determinista de solicitudes veterinarias sobre medicamentos y se impide que el proveedor responda consultas generales fuera del catálogo de capacidades.
- Se protegen seguimientos breves que mencionan medicamentos y se finaliza la sesión interactiva después de una despedida completa.
- Los resultados de autenticación HTTP se registran sin credenciales ni identificadores de cuenta. Las peticiones rechazadas no invocan el modelo ni generan eventos de consumo por cuenta.

### Configuración

- La cuota diaria distingue plan: 10 turnos en el estándar y 100 en premium, según `Users.isSubscribed`. Ambos límites se configuran con `DAPPYDOGS_CHAT_DAILY_REQUEST_LIMIT` y `DAPPYDOGS_CHAT_DAILY_PREMIUM_REQUEST_LIMIT`. El plan solo se lee al agotar la cuota estándar y, si no está disponible, se aplica la estándar.
- Se habilita la lectura de actividad desde la base de datos Firestore de Dappy Dogs en la configuración local.
- Se incorpora un contenedor Docker que ejecuta la API sin privilegios de administrador y un Blueprint de Render para el alojamiento temporal en el plan gratuito, con despliegue desde `main` tras superar el CI. El Blueprint prepara la recogida de métricas en la misma base Firestore y mantiene deshabilitadas las escrituras de salud y la consulta operativa de métricas.

### Añadido

- API conversacional v1 con Firebase Auth y App Check: envío de mensajes con continuidad entre turnos, presentación de propuestas de salud y confirmación idempotente mediante una ruta separada cuando se habilitan escrituras. Incluye esquema OpenAPI y guía de integración móvil con ejemplos, errores y reglas de reintento.
- Catálogos en español de las 79 razas y de los códigos de sexo, sociabilidad y energía utilizados por iOS y Android. Las etiquetas se resuelven al leer el perfil, sin modificar los datos de origen ni inventar una etiqueta para un código desconocido.
- Consultas de paseos del año natural anterior y de los últimos dos años, con recuento, distancia y duración calculados a partir de los paseos registrados.
- Telemetría por turno con resultado, capacidades y consumo de tokens de entrada y salida por proveedor y modelo, sin guardar contenido conversacional. Los eventos y resúmenes se conservan en colecciones dedicadas de la misma base Firestore.
- Resúmenes diarios reproducibles por cuenta, comando de reproceso y lectura operativa autorizada por día o periodo histórico. El servidor resuelve internamente la referencia seudónima de la cuenta y devuelve totales y denominadores, sin calcular importes monetarios.
- Modificación confirmada de registros de salud en el emulador, con vista previa de los cambios y detección de modificaciones concurrentes.
- Confirmación atómica de propuestas de alta de salud, con reintentos idempotentes, validada en Firestore emulado.
- Preparación conversacional de propuestas de alta de salud, con preguntas por los campos que faltan, revisión de los datos y control de versión y caducidad.
- Contrato cerrado y versionado de `healthRecords` para vacunas, desparasitaciones, medicaciones y citas.
- Índices y reglas aisladas de `healthRecords`, con pruebas contra el emulador de Firestore.
- Documentación del modelo temporal, seguridad y evolución de los registros de salud.
- Fundaciones ejecutables del servicio Python con configuración tipada, endpoints de salud, pruebas automatizadas, formato, lint y comprobaciones estáticas de tipos.
- Frontera de verificación de Firebase Auth y App Check con identidad derivada en el servidor, validación estricta de cabeceras, fallos saneados y pruebas de seguridad.
- Integración continua mediante GitHub Actions para comprobar formato, lint, tipos estáticos y pruebas en cada `push` y `pull request`.
- Contrato HTTP versionado con correlación generada por el servidor, logs estructurados y saneados, estructuras de error estables, límites de tamaño del cuerpo y timeouts de petición.
- Modelo canónico y fuentes de solo lectura para perfiles de `Users`, con aislamiento por identidad autenticada, normalización defensiva y fixtures anonimizados.
- Orquestador conversacional neutral al proveedor, contexto temporal acotado y registro cerrado y validado de tools.
- Adaptador de OpenAI sobre la API Responses con function calling correlacionado, uso tipado, almacenamiento de respuestas desactivado y errores saneados, sin acoplar el núcleo conversacional.
- Capacidades `get_registered_pets` y `get_dog_profile` aisladas por principal autenticado, directorio `0..N` con recuento y nombres disponibles, selección de mascota por nombre, proyección mínima de atributos, conservación de códigos numéricos y ejecutor conversacional sobre las fuentes configuradas.
- Respuestas sociales deterministas para saludos, agradecimientos y despedidas completas, sin consultar el modelo ni la fuente de perfiles.
- Catálogo general de consultas conversacionales con intenciones disponibles, variaciones representativas y capacidades planificadas.
- Política veterinaria determinista antes y después del modelo, respuesta segura fija, cuota diaria configurable por usuario autenticado y eventos sanitizados de seguridad y consumo.
- Modelo canónico y repositorio paginado de solo lectura para paseos de `Routes`, con aislamiento por usuario y periodo, proyección mínima sin coordenadas, normalización UTC, límites defensivos y eventos de compatibilidad saneados.
- Módulo independiente de estadísticas de actividad con periodos semanales y mensuales en zona horaria explícita, totales, promedios, comparaciones básicas, semántica de periodos vacíos y recorrido paginado acotado.
- Tools cerradas de resumen y comparación de actividad, con selección mínima de métricas, periodos permitidos, respuestas deterministas y composición opcional de Firestore mediante ADC.
- Tool cerrada para consultar el último paseo y los máximos o mínimos por duración o distancia, con historial paginado, periodos autorizados, exclusión de distancias cero y proyección mínima de detalles.
- Documentación de la identidad de servicio, el uso de Application Default Credentials y la frontera de acceso de solo lectura a Firebase.

### Cambiado

- Reorganización de la documentación técnica por arquitectura, seguridad, capacidades, datos e infraestructura, con el análisis verificado de Firestore consolidado y sin dependencias de exportaciones privadas.
- Presentación determinista en tablas Markdown para perfiles con varios atributos y comparaciones de actividad, con unidades legibles y payloads canónicos sin pérdida de precisión.

## [0.1.0] - 2026-10-27

### Añadido

- Fundaciones iniciales del repositorio para la API del chatbot de IA de Dappy Dogs.
- Presentación pública del proyecto, esqueleto de comandos de desarrollo y exclusiones del repositorio orientadas a Python.
