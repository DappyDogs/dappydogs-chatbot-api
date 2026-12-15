# Registro de cambios

Todos los cambios relevantes de este proyecto se documentan en este archivo.

El formato se basa en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto sigue el [versionado semántico](https://semver.org/lang/es/).

## [Sin publicar]

### Seguridad

- Se amplía la detección determinista de solicitudes veterinarias sobre medicamentos y se impide que el proveedor responda consultas generales fuera del catálogo de capacidades.
- Se protegen seguimientos breves que mencionan medicamentos y se finaliza la sesión interactiva después de una despedida completa.

### Configuración

- Se habilita la lectura de actividad desde la base de datos Firestore de Dappy Dogs en la configuración local.

### Añadido

- API HTTP versionada para conversar y confirmar propuestas de salud, con guía de integración móvil y esquema OpenAPI.

- Modificación confirmada de registros de salud en el emulador, con vista previa de los cambios y detección de modificaciones concurrentes.
- Telemetría opcional del chatbot, agregación diaria por cuenta y consulta operativa autorizada, sin conservar contenido de conversaciones.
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
