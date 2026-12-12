# Orquestación del modelo y registro de herramientas

## Propósito

La capa de orquestación procesa un turno conversacional sin conceder al modelo acceso directo a Firebase, autoridad sobre la identidad ni capacidad para ejecutar operaciones fuera del registro permitido. El núcleo utiliza contratos neutrales al proveedor y la composición actual conecta esos contratos con OpenAI mediante un adaptador aislado.

## Flujo controlado

```mermaid
%%{init: {"flowchart": {"curve": "stepAfter"}}}%%
flowchart TB
    USER["Mensaje autenticado"]
    ORCH["Orquestador"]
    MODEL["Proveedor del modelo"]
    DECISION{"Resultado del modelo"}
    REGISTRY["Registro cerrado de tools"]
    HANDLER["Manejador de aplicación"]
    GROUNDED["Resultado validado y fundamentado"]
    RESULT["Respuesta fundamentada"]

    USER --> ORCH
    ORCH --> MODEL
    MODEL --> DECISION
    DECISION -->|Respuesta directa permitida| RESULT
    DECISION -->|Solicitud de tool| REGISTRY
    REGISTRY --> HANDLER
    HANDLER --> GROUNDED
    GROUNDED --> RESULT
```

El orquestador separa la instrucción del sistema, los mensajes del usuario, las solicitudes de tools y sus resultados. La identidad procede siempre del principal autenticado y se entrega directamente al manejador; nunca forma parte de los argumentos que puede generar el modelo.

## Registro cerrado de tools

Cada tool declara un nombre único, una descripción, un modelo de argumentos Pydantic con propiedades adicionales prohibidas y un manejador de aplicación. Antes de ejecutar un grupo de solicitudes se validan todas sus tools y argumentos, por lo que una solicitud desconocida o inválida impide ejecutar el grupo completo.

Los resultados se serializan como JSON estructurado y tienen un tamaño máximo. Como regla general, el modelo solamente recibe el resultado mínimo devuelto por el manejador. Las capacidades que proporcionan una respuesta determinista final, como perfil y actividad, aplican una garantía más estricta: tras la selección de la operación por el modelo, la aplicación renderiza directamente la respuesta fundamentada y no realiza una segunda llamada al proveedor. En la composición del producto tampoco se admite una respuesta directa del modelo antes de ejecutar una tool: se reemplaza por el mensaje controlado de fuera de alcance. Las capacidades se documentan en [Capacidad conversacional de perfil](../capacidades/CAPACIDAD-DE-PERFIL.md) y [Capacidad de actividad y estadísticas de paseos](../capacidades/CAPACIDAD-DE-ACTIVIDAD.md).

La respuesta textual admite Markdown controlado generado por la aplicación. Las consultas breves conservan frases concisas, mientras que los perfiles con varios atributos y las comparaciones de actividad utilizan tablas. El cliente móvil podrá renderizar este Markdown. Si se opta por componentes nativos, la futura frontera HTTP deberá exponer un modelo de presentación derivado del payload estructurado; ese contrato todavía no forma parte de la respuesta conversacional pública.

## Contexto conversacional

Las preguntas reconocidas como recuerdos de la conversación pueden responderse con el historial temporal, sin consultar Firestore. Tras un guardado verificado, el historial recoge el tipo de registro y los campos modificados, sin copiar el registro devuelto ni sus identificadores. Las consultas sobre el estado actual siguen usando las herramientas de lectura.

Las instrucciones de estilo y comportamiento se mantienen en `application/chat_instructions.py`. El estilo pide un trato amable, directo y en el idioma del usuario. La aplicación también redacta los resultados deterministas y las aclaraciones para conservar los valores de la fuente y el mismo tono.

Cada turno presenta las herramientas disponibles con sus esquemas y aporta el historial reciente. De las últimas consultas se conservan únicamente los rasgos útiles para orientar la siguiente selección, como el tipo de consulta, el periodo y la métrica. Los borradores de salud aportan el estado del flujo, como la selección del registro o el campo pendiente. Los identificadores internos y los datos de las propuestas se mantienen en la aplicación. La herramienta `ask_clarification` permite pedir un dato faltante mediante una pregunta definida por el servicio.

El almacén inicial mantiene el contexto en memoria, separado por usuario autenticado e identificador de conversación. El historial conserva como máximo veinte mensajes y expira tras treinta minutos. Este almacenamiento es deliberadamente temporal: no proporciona recuperación entre reinicios ni constituye un registro clínico o una fuente de autorización.

El turno limita el tamaño del mensaje y el número de rondas de tools. Los fallos del proveedor, las respuestas inválidas, las tools desconocidas, los argumentos adicionales y los límites excedidos se convierten en estados controlados sin ejecutar operaciones adicionales.

Antes de invocar el proveedor, el orquestador aplica la política veterinaria determinista y reserva la cuota correspondiente al `uid` autenticado. También comprueba las salidas del proveedor y restringe su actuación al registro cerrado de tools. El contrato completo se documenta en [Seguridad veterinaria y límites de uso](../seguridad/SEGURIDAD-VETERINARIA-Y-LIMITES.md).

## Adaptador de OpenAI

El adaptador de OpenAI utiliza la API Responses y transforma los mensajes y contratos neutrales del núcleo al formato de function calling del proveedor. Conserva los identificadores de cada llamada para correlacionar de forma inequívoca sus resultados y traduce los fallos HTTP, respuestas inválidas y argumentos mal formados a errores controlados sin exponer la clave ni el cuerpo recibido.

La configuración local es:

```dotenv
DAPPYDOGS_MODEL_BASE_URL=https://api.openai.com/v1
DAPPYDOGS_MODEL_NAME=gpt-6-luna
DAPPYDOGS_MODEL_TIMEOUT_SECONDS=120
DAPPYDOGS_MODEL_MAX_OUTPUT_TOKENS=1024
OPENAI_API_KEY=
```

La clave se guarda únicamente en el `.env` local o en el gestor de secretos del entorno desplegado. El adaptador solo admite el endpoint oficial HTTPS de OpenAI y envía `store: false` en cada solicitud de Responses. Esta opción evita el almacenamiento de la respuesta como estado de aplicación del proveedor, pero no sustituye la revisión contractual de privacidad y tratamiento de datos necesaria antes del despliegue.

## Modelo seleccionado y costes

La selección técnica actual utiliza `gpt-6-luna` como modelo principal. Las pruebas funcionales realizadas muestran una selección correcta de las tools de perfil y actividad, respuestas fundamentadas, cumplimiento de los guardarraíles veterinarios y una relación coste-calidad adecuada para consultas frecuentes y acotadas. La decisión queda condicionada a la aceptación final del cliente y podrá revisarse si cambian las necesidades del producto o aparece una alternativa más adecuada.

Precios actualizados a 2 de diciembre de 2026. Tarifas Standard publicadas por OpenAI, expresadas en dólares estadounidenses por cada millón de tokens:

| Modelo | Entrada | Entrada en caché | Salida | Uso previsto | Fuente |
|---|---:|---:|---:|---|---|
| `gpt-6-luna` | 0,10 USD | 0,01 USD | 0,50 USD | Consultas acotadas y frecuentes | [Ficha y precios de GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) |

La ausencia de cargos observados durante las pruebas no significa que el modelo carezca de coste: puede deberse al crédito disponible, al redondeo o al retraso de consolidación del panel. El coste real debe calcularse con las unidades de uso devueltas por la API y la tarifa vigente en la fecha de consumo. OpenAI mantiene las tarifas actualizadas en su [documentación oficial de precios](https://developers.openai.com/api/docs/pricing).

No se configura un segundo modelo de respaldo. Ante un timeout, un fallo de red, una respuesta inválida o una indisponibilidad de OpenAI, la aplicación interrumpe el turno y devuelve el siguiente mensaje controlado:

> ¡Vaya! Ahora mismo no puedo responderte. Inténtalo de nuevo dentro de unos minutos, por favor.

La respuesta no expone detalles internos, cuerpos recibidos ni credenciales. Tampoco repite automáticamente la petición, por lo que evita duplicar el consumo y prolongar la espera durante una caída global. Este comportamiento se verifica mediante una prueba que simula la indisponibilidad del proveedor sin depender de un fallo real de OpenAI.

## Aislamiento del proveedor

OpenAI implementa el puerto neutral de mensajes, tools, respuesta y uso. Sus formatos, credenciales y errores permanecen dentro del adaptador, de modo que las capacidades, las políticas y los repositorios no dependen de la API Responses. La configuración permite cambiar el modelo de OpenAI sin modificar el núcleo conversacional.

## Estado actual

El contrato del orquestador, el registro cerrado, el contexto acotado, las capacidades de perfil y actividad, la política veterinaria, la cuota local y el adaptador de OpenAI están implementados y probados mediante contratos sin red. La ejecución interactiva con OpenAI se ha validado con consultas de perfil, actividad y seguridad veterinaria. Aún no existe un endpoint público del chatbot, el contador de cuota no es distribuido y no se ha registrado la capacidad de salud.
