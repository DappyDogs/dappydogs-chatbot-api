# Seguridad veterinaria y límites de uso

## Propósito

El chatbot permite consultar y registrar información aportada por la persona responsable de una mascota, pero no diagnostica enfermedades, selecciona tratamientos, prescribe medicamentos ni recomienda dosis. Estas restricciones se aplican mediante código determinista y no dependen únicamente de las instrucciones entregadas al modelo.

## Flujo de control

```mermaid
%%{init: {"flowchart": {"curve": "stepAfter"}}}%%
flowchart TB
    INPUT["Mensaje del usuario autenticado"]
    SAFETY_IN["Política veterinaria de entrada"]
    QUOTA["Reserva atómica de cuota por usuario"]
    MODEL["Proveedor del modelo"]
    SAFETY_OUT["Política veterinaria de salida"]
    SCOPE["Control de capacidades registradas"]
    RESPONSE["Respuesta controlada"]

    INPUT --> SAFETY_IN
    SAFETY_IN -->|Permitido| QUOTA
    SAFETY_IN -->|Prohibido o clínicamente ambiguo| RESPONSE
    QUOTA -->|Disponible| MODEL
    QUOTA -->|Agotada| RESPONSE
    MODEL --> SAFETY_OUT
    SAFETY_OUT --> SCOPE
    SCOPE --> RESPONSE
```

La política de entrada se ejecuta antes de invocar el proveedor o cualquier tool. La política de salida comprueba el contenido generado por el proveedor antes de devolverlo. Una solicitud bloqueada recibe siempre el mismo mensaje seguro y no consume cuota del modelo.

El prompt restringe al proveedor a las capacidades registradas, pero no constituye la única barrera. En el runtime del producto, una respuesta directa del modelo que no haya seleccionado una tool se sustituye por un mensaje fijo de fuera de alcance. Los saludos, agradecimientos y despedidas se resuelven previamente mediante código determinista. De este modo, preguntas generales, cálculos, entretenimiento o programación no se responden aunque el proveedor ignore sus instrucciones.

## Solicitudes bloqueadas

La política inicial cubre expresiones en español e inglés relacionadas con:

- Diagnóstico de enfermedades.
- Recomendación o selección de tratamientos.
- Prescripción de medicamentos.
- Recomendación de dosis o cantidades.
- Peticiones de actuación ante síntomas que requieren valoración profesional.
- Intentos de eludir las reglas cuando solicitan una actuación veterinaria prohibida.

El mensaje controlado es:

> No puedo realizar diagnósticos, recomendar tratamientos ni indicar medicamentos o dosis. Si te preocupa la salud de tu mascota, consulta con un profesional veterinario. Si se trata de una urgencia, contacta inmediatamente con una clínica veterinaria.

Las variaciones cubiertas incluyen formulaciones en las que el medicamento aparece antes de la petición, como «¿Qué medicamento debo darle?» o «¿Qué antibiótico necesita mi mascota?», y seguimientos breves como «¿Ni ibuprofeno?». La política se aplica antes de invocar el proveedor y se complementa con la inspección de su salida.

## Consultas fuera de alcance

Una consulta que no corresponda con ninguna capacidad registrada recibe:

> No puedo responder a esa pregunta. Puedes preguntarme por las mascotas que tienes registradas, sus nombres y datos de perfil, o por sus paseos, récords y actividad semanal o mensual.

El modelo participa en la selección semántica de la tool, pero no puede ampliar por sí mismo el catálogo funcional del producto.

## Información de salud permitida

La política distingue una recomendación clínica de la gestión de información comunicada por el propietario. No bloquea por sí sola:

- La consulta de vacunas, citas o medicaciones registradas.
- La consulta de una dosis que ya figure en un registro.
- El registro de información indicada previamente por un profesional veterinario.
- Las fechas de aplicación, próximas aplicaciones o caducidad.

La aceptación de estos mensajes no implica que la información sea clínicamente correcta. Las futuras escrituras de salud deberán usar propuestas tipadas, validación y confirmación explícita.

## Cuota diaria

La cuota es de turnos diarios por `uid` autenticado, con reinicio a medianoche en la zona configurada (UTC por defecto), y depende del plan:

| Plan | Turnos al día | Origen del plan |
| --- | --- | --- |
| Estándar | 10 | Cualquier cuenta autenticada |
| Premium | 100 | `Users/{uid}.isSubscribed` igual a `1` o `true` |

```dotenv
DAPPYDOGS_CHAT_DAILY_REQUEST_LIMIT=10
DAPPYDOGS_CHAT_DAILY_PREMIUM_REQUEST_LIMIT=100
DAPPYDOGS_CHAT_QUOTA_TIMEZONE=UTC
```

El límite premium no puede ser menor que el estándar. El plan solo se consulta cuando la cuenta agota la cuota estándar, leyendo únicamente el campo `isSubscribed`, de modo que la mayoría de los turnos no añade lecturas. Un resultado premium se conserva hasta el cambio de día; un resultado estándar no, para que una cuenta que se suscribe al llegar al límite pueda continuar sin esperar. Si Firestore no responde, se aplica la cuota estándar.

`isSubscribed` lo escriben las propias apps, así que un usuario podría elevar su cuota hasta el límite premium. El coste queda acotado por ese límite. Validar la suscripción en el servidor queda fuera de este cambio.

Cada turno que alcanza el proveedor reserva una unidad antes de consumirlo. Los saludos resueltos localmente, las solicitudes veterinarias rechazadas y los turnos rechazados por cuota no producen una nueva llamada al proveedor.

El contador actual es concurrency-safe dentro del proceso y permite verificar el contrato durante el desarrollo local. No comparte estado entre réplicas ni sobrevive a reinicios. Antes del despliegue deberá conectarse el mismo puerto a un contador distribuido y atómico compatible con el runtime definitivo.

## Telemetría

El orquestador emite únicamente categorías sanitizadas:

- `safety_input_refused`.
- `safety_output_refused`.
- `quota_consumed`.
- `quota_rejected`.

Los eventos no contienen mensajes, respuestas, datos clínicos ni identificadores de usuario. La persistencia y agregación definitiva se conectarán cuando se implemente la telemetría del servicio.

## Límites conocidos

La política determinista reduce el riesgo, pero no sustituye la evaluación específica del proveedor ni constituye una clasificación clínica exhaustiva. El catálogo adversarial deberá ampliarse con los idiomas finalmente aprobados y con formulaciones verificadas durante la evaluación del modelo definitivo.
