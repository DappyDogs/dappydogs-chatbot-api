# API conversacional v1

Las apps iOS y Android consumen la misma API. El backend interpreta el mensaje, ejecuta las consultas permitidas y devuelve texto y, cuando corresponda, una propuesta de alta o edición de salud. La app muestra la respuesta y solicita confirmación explícita antes de guardar una propuesta.

## Conexión y autenticación

Usar una URL base HTTPS configurable en la app, sin barra final. La API aún no tiene una URL pública; hasta el despliegue se pueden desarrollar las pantallas con las respuestas de ejemplo de esta guía. El servicio temporal se construirá desde `main` y solo leerá los datos de las mascotas. No habilita confirmaciones de salud.

Todos los `POST /v1/…` requieren las dos cabeceras de autenticación y un cuerpo JSON:

```http
Authorization: Bearer <firebase-id-token>
X-Firebase-AppCheck: <app-check-token>
Content-Type: application/json
```

Obtener un **ID token de Firebase Auth** de la sesión actual (no el UID ni el token de Google Sign-In) y un **token de Firebase App Check** de la app configurada para el proyecto Firebase que verifica el backend. Enviar una sola instancia de cada cabecera. Los tokens no se guardan en la conversación ni se incluyen en logs, capturas, URLs o ejemplos de soporte. La app no necesita la clave de OpenAI ni credenciales de servicio.

## Endpoints

| Método y ruta | Función |
|---|---|
| `POST /v1/chat/messages` | Envía un mensaje de perfil, paseos, actividad o salud. Inicia o continúa la conversación. |
| `POST /v1/health-records/confirm` | Guarda exactamente una propuesta de salud revisada. Disponible solo si el entorno habilita escrituras de salud. |
| `POST /v1/metrics/daily/query`, `POST /v1/metrics/period/query` | Lectura operativa; no se llama desde el chat móvil. Disponible solo si se configura el almacén y la lista de operadores. |
| `GET /health/live`, `GET /health/ready` | Comprobaciones operativas del servicio; no forman parte del flujo móvil. |
| `GET /openapi.json` | Especificación generada con los tipos de la API. La UI interactiva se ofrece en `/docs` fuera de producción. |

### Enviar un mensaje

En el primer mensaje, omitir `conversation_id`. La respuesta devuelve el identificador generado por el servidor. Reutilizarlo en los siguientes mensajes de la misma conversación. Enviar un turno por vez y abrir una conversación nueva si el usuario vuelve a empezar o si `should_end` es verdadero.

| Campo de petición | Tipo y restricciones |
|---|---|
| `message` | Cadena obligatoria de 1 a 8.000 caracteres después de recortar espacios. Una cadena vacía o formada solo por espacios no es válida. |
| `conversation_id` | Omitido o `null` para un chat nuevo; de lo contrario, reutilizar la cadena de 32 caracteres hexadecimales en minúsculas devuelta por el servidor. |

No añadir campos al cuerpo. Ejemplo de llamada (terminal POSIX, con las variables de entorno ya definidas):

```bash
curl -sS -X POST "${API_BASE_URL}/v1/chat/messages" \
  -H "Authorization: Bearer ${FIREBASE_ID_TOKEN}" \
  -H "X-Firebase-AppCheck: ${FIREBASE_APP_CHECK_TOKEN}" \
  -H "Content-Type: application/json" \
  --data '{"message":"¿Cuántos paseos di el mes pasado?"}'
```

```json
{
  "message": "¿Cuántos paseos di el mes pasado?"
}
```

```json
{
  "conversation_id": "4ae8c1a8ecd849a498fcac155672fb8f",
  "content": "El mes pasado se han registrado 3 paseos.",
  "should_end": false,
  "proposals": []
}
```

Mostrar `content` como texto o Markdown seguro, sin ejecutar HTML. El límite de entrada es de 8.000 caracteres. La respuesta se entrega completa; no hay streaming. El identificador no autoriza el acceso a otra cuenta. El historial es temporal y puede no estar disponible después de un reinicio o de su expiración; no asumir recuperación entre instancias.

| Campo de respuesta HTTP 200 | Cómo usarlo |
|---|---|
| `conversation_id` | Conservarlo junto a la sesión actual; no reutilizarlo al cambiar de cuenta o empezar un chat nuevo. |
| `content` | Texto a mostrar. Incluye aclaraciones, ausencia de datos y redirecciones de seguridad; esos casos pueden ser respuestas HTTP 200 normales. No deducir una escritura a partir del texto. |
| `should_end` | Booleano. Si es verdadero, mostrar la despedida y descartar el identificador para el próximo chat. |
| `proposals` | Array de propuestas pendientes; puede ser vacío. Solo mostrar un control de confirmación por propuesta si la operación está habilitada en ese entorno. |

Para continuar se llama a la misma ruta pasando, por ejemplo, `{"conversation_id":"4ae8c1a8ecd849a498fcac155672fb8f","message":"¿Y el año pasado?"}`. No reenviar el historial. El servidor conserva en memoria hasta 20 mensajes por conversación durante 30 minutos desde la última actualización, sujeto a capacidad. Si ya no existe el contexto, reutilizar el identificador no lo recupera. No hay endpoint para listar, sincronizar o descargar conversaciones.

### Tiempos de espera, cancelación e idioma

- **Tiempo de espera.** El servidor corta cada petición a los 30 segundos (`DAPPYDOGS_REQUEST_TIMEOUT_SECONDS`) y responde `504` con el código `request_timeout`. La app debe esperar **35 segundos** como máximo, para recibir ese error antes que su propio corte. Mientras espera, mostrar un indicador de escritura y, pasados unos 10 segundos, un aviso de que la respuesta está tardando.
- **Cancelación.** Si el usuario sale de la pantalla o la app corta la petición, el turno puede seguir procesándose en el servidor hasta terminar o llegar a su límite, y cuenta para la cuota diaria. No reenviar automáticamente el mensaje. Si el siguiente mensaje de esa conversación recibe `409 conversation_busy`, esperar unos segundos y permitir que el usuario lo intente de nuevo.
- **Reintentos.** Ningún mensaje de chat se reintenta automáticamente, tampoco tras `504`: puede haberse procesado. La única repetición automática permitida es la de una confirmación de salud, con el mismo cuerpo y la misma clave de idempotencia, como máximo dos veces y con una espera creciente.
- **Tokens caducados.** Ante `401`, renovar el ID token de Firebase Auth y el token de App Check una sola vez y repetir la petición. Si vuelve a fallar, tratarlo como sesión no válida.
- **Idioma.** La petición no lleva idioma. El asistente responde en el idioma en que escribe el usuario, así que la app no necesita enviar la configuración regional del dispositivo. Los textos propios de la app (errores, límite diario, avisos) se localizan en la app.

### Revisar y confirmar una propuesta

Si `proposals` contiene una propuesta, usar `pet_name` y `fields` para mostrar el borrador. Cada propuesta incluye `operation_id`, `version` y `expires_at`. Los campos dependen del tipo de registro y de la operación; en una edición pueden representar los valores anterior y nuevo. Para modificar el borrador, enviar la corrección por el chat con el mismo identificador y mostrar la nueva versión que devuelva. Escribir «Confirmo» como mensaje **no guarda**: el botón de confirmación debe llamar al endpoint específico.

Ejemplo de un elemento de `proposals` para un alta:

```json
{
  "operation_id": "902e17af72b74122a720fbc465f6efe0",
  "version": 1,
  "expires_at": "2027-01-03T11:10:00Z",
  "pet_name": "Dappy",
  "fields": {
    "recordType": "appointment",
    "subject": "Revisión general",
    "scheduledAt": "2027-01-05T11:00:00Z"
  }
}
```

| Tipo de alta (`fields.recordType`) | Campos de negocio |
|---|---|
| `vaccination` | `vaccineName`, `applicationDate`, `batchNumber`, `vaccineExpirationDate`, `veterinarian`; `nextApplicationDate` es opcional. |
| `deworming` | `productName`, `applicationDate`; `nextApplicationDate` y `veterinarian` son opcionales. |
| `medication` | `medicationName`, `startDate`; `endDate` y `veterinarian` son opcionales. |
| `appointment` | `subject`, `scheduledAt`; `veterinarian` es opcional. |

Las fechas civiles usan `YYYY-MM-DD` y no se convierten de zona horaria. `scheduledAt` y `expires_at` son instantes ISO 8601 con zona horaria. El flujo de cita interpreta la fecha y hora introducidas como hora peninsular española; la app puede presentar el instante en esa zona. Si aparece `veterinarian`, sus campos son `firstName`, `lastName`, `credentialType` y `professionalCredential`.

En una edición, `fields` contiene solo los cambios; por ejemplo, `{"batchNumber":{"before":"DEMO-P01","after":"DEMO-P99"}}`. Puede no incluir `recordType`: no tratarlo como un documento completo. Si llega una propuesta con una nueva versión, retirar la anterior de la selección. Los valores opcionales pueden faltar o ser nulos, según el flujo.

Para guardar, enviar el siguiente cuerpo JSON a **`POST /v1/health-records/confirm`** con las mismas cabeceras. `operation_id`, `conversation_id` y `version` se copian de la respuesta correspondiente. `idempotency_key` debe tener entre 16 y 128 caracteres de `A–Z`, `a–z`, `0–9`, `:`, `_` o `-`; un UUID generado por la app es válido.

```json
{
  "conversation_id": "4ae8c1a8ecd849a498fcac155672fb8f",
  "operation_id": "902e17af72b74122a720fbc465f6efe0",
  "version": 1,
  "idempotency_key": "client-confirmation-5e065810"
}
```

Crear una clave de idempotencia única por confirmación. Si se pierde la respuesta o hay un fallo temporal, repetir **el mismo cuerpo y la misma clave**; no generar otra. Una confirmación correcta devuelve `record_id` y `replayed`, que indica si ya se había procesado. No enviar los campos de la propuesta en la confirmación. Si el usuario decide no guardar, no enviar la confirmación.

```json
{
  "record_id": "902e17af72b74122a720fbc465f6efe0",
  "replayed": false
}
```

No asumir que `record_id` siempre coincide con `operation_id`: la edición puede devolver el identificador de un registro existente. Si la primera confirmación o su repetición devuelve 200, no volver a enviar la propuesta como si fuera nueva. Tras guardar, se puede verificar el resultado con una nueva consulta conversacional. No existen rutas públicas independientes para listar, editar, borrar o cancelar registros.

## Errores

Las respuestas de error de la API contienen `error.code`, `error.message` y `error.request_id`. La respuesta también incluye `X-Request-ID`. Conservar ese identificador para soporte, sin registrar tokens ni mensajes. No tomar decisiones en función de `message`: usar el estado HTTP y, cuando corresponda, el código. Un error de red o del intermediario puede no traer este JSON.

```json
{
  "error": {
    "code": "daily_limit",
    "message": "Daily limit reached.",
    "request_id": "f40c19fa0c4e4aeab5d44730b84ae197"
  }
}
```

| HTTP | Tratamiento |
|---|---|
| 400 / 413 / 422 | Petición inválida, cuerpo demasiado grande o límites del turno. Revisar la entrada; no reintentar el mismo cuerpo sin cambios. |
| 401 | `authentication_required` o `invalid_authentication`. Revisar ambas cabeceras; renovar tokens si corresponde y evitar reintentos infinitos. |
| 403 | La identidad no tiene acceso a la consulta operativa de métricas. |
| 404 / 410 | `not_found` o `expired`. La propuesta no está disponible o ha caducado. Un entorno sin escrituras tampoco expone la ruta de confirmación. |
| 409 | `conversation_busy`: esperar al turno pendiente. En confirmación, `stale_version`, `not_pending`, `record_changed` o `idempotency_conflict`: no confirmar a ciegas; revisar la propuesta o consultar de nuevo. |
| 429 | `daily_limit`. Mostrar el límite diario de turnos, no de tokens. |
| 500 / 502 / 503 / 504 | Fallo del servicio, del modelo, de los datos o tiempo agotado (`504` con `request_timeout` cuando la petición supera los 30 segundos). No repetir automáticamente un mensaje: puede haberse procesado. Si se confirma una propuesta tras un fallo temporal, reutilizar el mismo cuerpo y clave. |

## Endpoints operativos

`GET /health/live` y `GET /health/ready` no requieren tokens y devuelven un objeto con `status` (`alive` o `ready`) y `service`. No comprueban por sí solos Firebase, App Check ni el proveedor de IA. `GET /openapi.json` publica el esquema de las rutas habilitadas; una ruta opcional puede no aparecer.

Las dos consultas de métricas son exclusivas de operadores permitidos y requieren Firebase Auth y App Check. No incluirlas en el cliente móvil de usuarios finales. Ambas reciben `user_id` (UID de Firebase Auth de la cuenta consultada), `start` y `end` en `YYYY-MM-DD`, en UTC, con inicio incluido y fin excluido. El servidor obtiene internamente la referencia seudónima y no devuelve identificadores de cuenta. La ruta diaria devuelve un array de resúmenes para hasta 31 días; la de periodo devuelve un agregado para hasta 3.660 días. No devuelven eventos crudos ni contenido conversacional. Los campos y las fórmulas están en [Métricas del chatbot](../datos/METRICAS-DEL-CHATBOT.md).

Cada resumen diario lleva `version` y `day`. El resumen de periodo lleva `start`, `end`, `calendar_days` y `days_with_summary`. Ambos contienen `turns`, `outcomes`, `capabilities`, `model_calls`, `input_tokens`, `output_tokens`, `input_complete_turns`, `output_complete_turns`, `input_complete_turn_tokens`, `output_complete_turn_tokens`, `confirmed_health_writes` y `usage_by_model`. Las claves de los mapas se devuelven cuando se observan. Cada elemento de `usage_by_model` incluye `provider`, `model`, `calls`, los dos totales de tokens y los dos recuentos de turnos con consumo completo. No se devuelve un importe monetario.

## Comprobaciones para la integración móvil

- Con respuestas simuladas: probar el primer turno, una pregunta de seguimiento, una respuesta sin propuestas, una despedida, una alerta de cuota, un `504 request_timeout` y un `409 conversation_busy`. Comprobar que el cliente no envía UID ni historial.
- Con la URL desplegada: comprobar un rechazo sin tokens y una consulta real autenticada. Verificar que cambiar de cuenta no reutiliza la conversación en la app.
- En un entorno autorizado para escrituras: probar una propuesta sin guardarla, corregirla, confirmar la versión revisada y repetir la confirmación con la misma clave. Este caso no aplica al primer despliegue de solo lectura.

## Arranque del servicio

La factoría del servicio se inicia con `uvicorn dappydogs_chatbot_api.api.runtime:create_service --factory`. Requiere el proyecto Firebase explícito, credenciales de servicio válidas y la clave del proveedor. El arranque de infraestructura anterior sigue sirviendo para comprobar la base HTTP sin activar los clientes cloud.

La imagen se construye desde la raíz con `docker build -t dappydogs-chatbot-api:local .`. Ejecuta esa misma factoría con un único proceso, sin privilegios de administrador, y escucha en `PORT` (8000 por defecto). El contexto de construcción excluye los archivos locales de credenciales. Configurar las variables y credenciales en el entorno de ejecución, no en la imagen. Se pueden usar `/health/live` y `/health/ready` para comprobar el arranque HTTP; no sustituyen una prueba de integración con Firebase y el proveedor.

Las escrituras de salud están deshabilitadas por defecto. La recogida de métricas requiere `DAPPYDOGS_API_METRICS_KEY` y utiliza la misma base Firestore que la API, en las colecciones `chatbotTelemetryEvents` y `chatbotMetricsDaily`. Véase [Métricas del chatbot](../datos/METRICAS-DEL-CHATBOT.md).

La continuidad, el control de solicitudes simultáneas y la cuota actual residen en memoria de proceso. Para la primera integración se requiere una sola instancia con un solo proceso; un reinicio o despliegue puede perder ese estado. No existe todavía un despliegue configurado en GCP.

## Despliegue en Render

El archivo `render.yaml` configura un servicio Docker temporal en Fráncfort con una instancia en el plan Starter. Render construye la imagen desde `main` y despliega cuando pasan los checks de GitHub del commit de esa rama. No hace falta un webhook ni una clave de Render en GitHub Actions. Para que solo las PR mergeadas puedan activar el despliegue, proteger `main` contra pushes directos en GitHub.

No se usa el plan gratuito porque se suspende tras 15 minutos sin tráfico y tarda alrededor de un minuto en reactivarse: la primera petición superaría el tiempo de espera de la app, y cada suspensión perdería el contexto de las conversaciones y la cuota en memoria. El plan Starter mantiene la instancia activa; un despliegue o reinicio sigue perdiendo ese estado en memoria. Véanse los [planes de Render](https://render.com/pricing).

1. Cuando el archivo esté en `main`, crear un Blueprint en Render enlazando el repositorio mediante la integración con GitHub y seleccionar `main`. Confirmar que el servicio muestra el plan Starter y que el cliente ha aprobado su coste antes de aplicar el Blueprint.
2. Configurar `OPENAI_API_KEY` y `DAPPYDOGS_FIRESTORE_PROJECT_ID` en Render. Para la identidad de Google, proporcionar una configuración ADC aprobada por el cliente como archivo secreto `google-adc.json`; Render la monta en `/etc/secrets/google-adc.json`. No usar las credenciales personales de desarrollo ni incluir el archivo en Git o en la imagen. Si el primer arranque falla por falta del archivo, añadirlo en **Environment → Secret Files** y desplegar de nuevo.
3. Guardar una clave estable de al menos 32 bytes en `DAPPYDOGS_API_METRICS_KEY` como secreto de Render, no en Git ni en el cliente móvil. Verificar que la identidad del backend puede escribir en las colecciones de métricas y que las reglas vigentes no permiten el acceso directo desde las apps.
4. Confirmar que el servicio pasa `/health/ready`, hacer una consulta autenticada con una cuenta de prueba autorizada y verificar que su turno aparece en `chatbotTelemetryEvents`. El chequeo HTTP por sí solo no prueba la integración con Firebase, el proveedor ni la persistencia de telemetría.

El Blueprint configura la recogida de telemetría; no activa escrituras de salud ni la consulta operativa de métricas. No conectar el tráfico de la app publicada hasta validar el acceso, el aislamiento y la configuración del servicio.
