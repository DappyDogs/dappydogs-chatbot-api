# API conversacional v1

Las apps iOS y Android consumen la misma API. El backend interpreta el mensaje, ejecuta las consultas permitidas y devuelve texto y, cuando corresponda, una propuesta de alta o edición de salud. La app muestra la respuesta y solicita confirmación explícita antes de guardar una propuesta.

## Conexión y autenticación

Usar la URL base del entorno asignado por el equipo de backend. No hay una URL pública hasta completar el despliegue. Los endpoints de negocio requieren ambas cabeceras:

```http
Authorization: Bearer <firebase-id-token>
X-Firebase-AppCheck: <app-check-token>
Content-Type: application/json
```

Utilizar los SDK de Firebase para obtener los tokens de la sesión y de la aplicación. No enviar el UID, la clave de OpenAI ni credenciales de servicio. El backend obtiene la cuenta del token verificado.

## Endpoints

| Método y ruta | Función |
|---|---|
| `POST /v1/chat/messages` | Envía un mensaje de perfil, paseos, actividad o salud. Inicia o continúa la conversación. |
| `POST /v1/health-records/confirm` | Guarda exactamente una propuesta de salud revisada. Disponible solo si el entorno habilita escrituras de salud. |
| `GET /health/live`, `GET /health/ready` | Comprobaciones operativas del servicio; no forman parte del flujo móvil. |
| `GET /openapi.json` | Especificación generada con los tipos de la API. La UI interactiva se ofrece en `/docs` fuera de producción. |

### Enviar un mensaje

En el primer mensaje, omitir `conversation_id`. La respuesta devuelve el identificador generado por el servidor. Reutilizarlo en los siguientes mensajes de la misma conversación. Enviar un turno por vez y abrir una conversación nueva si el usuario vuelve a empezar o si `should_end` es verdadero.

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

### Revisar y confirmar una propuesta

Si `proposals` contiene una propuesta, usar `pet_name` y `fields` para mostrar el borrador. Cada propuesta incluye `operation_id`, `version` y `expires_at`. Los campos dependen del tipo de registro y de la operación; en una edición pueden representar los valores anterior y nuevo. Para modificar el borrador, enviar la corrección por el chat con el mismo identificador y mostrar la nueva versión que devuelva. Escribir «Confirmo» como mensaje **no guarda**: el botón de confirmación debe llamar al endpoint específico.

```json
{
  "conversation_id": "4ae8c1a8ecd849a498fcac155672fb8f",
  "operation_id": "902e17af72b74122a720fbc465f6efe0",
  "version": 1,
  "idempotency_key": "client-confirmation-5e065810"
}
```

Crear una clave de idempotencia única por confirmación. Si se pierde la respuesta o hay un fallo temporal, repetir **el mismo cuerpo y la misma clave**; no generar otra. Una confirmación correcta devuelve `record_id` y `replayed`, que indica si ya se había procesado. No enviar los campos de la propuesta en la confirmación. Si el usuario decide no guardar, no enviar la confirmación.

## Errores

Las respuestas de error contienen `error.code`, `error.message` y `error.request_id`. Conservar el identificador para soporte, sin registrar tokens ni mensajes. La app puede traducir los códigos a sus propios textos.

| HTTP | Tratamiento |
|---|---|
| 401 | Renovar la sesión o los tokens de Firebase y comprobar App Check. |
| 404 / 410 | La propuesta no está disponible o ha caducado; solicitar una nueva. Un entorno sin escrituras no expone la ruta de confirmación. |
| 409 | Si es `conversation_busy`, esperar a que finalice el turno. Si la propuesta ya no es válida, recargar o solicitar otra. |
| 413 / 422 | Revisar el tamaño y el formato de la petición. |
| 429 | Mostrar el límite diario; no reintentar en bucle. |
| 502 / 503 / 504 | Mostrar fallo temporal. No repetir automáticamente mensajes conversacionales: un turno cuya respuesta se perdió puede haber sido procesado. Para confirmaciones, reutilizar la clave de idempotencia. |

## Arranque del servicio

La factoría del servicio se inicia con `uvicorn dappydogs_chatbot_api.api.runtime:create_service --factory`. Requiere el proyecto Firebase explícito, credenciales de servicio válidas y la clave del proveedor. El arranque de infraestructura anterior sigue sirviendo para comprobar la base HTTP sin activar los clientes cloud.

Las escrituras de salud y la telemetría están deshabilitadas por defecto. Habilitarlas requiere un almacén autorizado y aislado; en desarrollo y preproducción no deben apuntar a la base real. La instrumentación de turnos se conecta mediante `DAPPYDOGS_API_METRICS_KEY` cuando se autoriza el almacén; véase [Métricas del chatbot](../datos/METRICAS-DEL-CHATBOT.md).

La continuidad, el control de solicitudes simultáneas y la cuota actual residen en memoria de proceso. Para la primera integración se requiere una sola instancia con un solo proceso; para escalar entre réplicas hay que proporcionar estado y cuota compartidos. No existe todavía un despliegue configurado para esta API en GCP.
