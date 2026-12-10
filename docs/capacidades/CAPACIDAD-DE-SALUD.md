# Capacidad conversacional de salud y cuidados

El chat consulta registros de vacunación, desparasitación, medicación y citas veterinarias de una mascota. También puede preparar un borrador de alta y mostrarlo para revisión.

## Consultas disponibles

| Qué puedes consultar | Ejemplos |
|---|---|
| Historial de vacunación | «¿Qué vacunas tiene mi perro?», «Muéstrame sus vacunas registradas». |
| Próxima aplicación registrada | «¿Y cuándo es la próxima?», «¿Cuándo es la próxima desparasitación registrada?». |
| Cuidados registrados | «¿Qué desparasitaciones constan?», «¿Qué medicaciones tengo anotadas?». |
| Historial y próximas citas | «¿Qué citas veterinarias tengo registradas?», «¿Tengo alguna cita próxima?». |
| Varias consultas en el mismo turno | «¿Qué vacunas y desparasitaciones tiene mi perro?». |
| Mascota asociada | Después de listar citas, «¿Para qué mascota son?». |

El servicio resuelve la mascota dentro del perfil autorizado. Si el usuario indica un nombre, lo contrasta con ese perfil. El resultado identifica a la mascota y distingue las fechas que constan en los registros de cualquier recomendación veterinaria.

## Preparar y revisar un alta

1. El usuario pide anotar un registro, por ejemplo «Apunta una cita veterinaria para mañana a las 12:00».
2. El chat interpreta la petición y pregunta por los campos obligatorios que faltan. En el ejemplo, pregunta «¿Cuál es el motivo de la cita?».
3. Si los datos son válidos, el chat muestra un borrador con la mascota y los campos que se van a revisar. El consumidor recibe también la propuesta estructurada, con su versión y vencimiento.
4. Si el usuario responde «Los datos son correctos», el chat conserva el borrador y explica que el guardado aún no está disponible.

Las fechas y horas de nuevas citas se interpretan en la zona `Europe/Madrid` y la vista previa muestra la hora peninsular española. El contrato conserva el instante en UTC.

La edición validada está disponible en el servicio de propuestas. La edición desde el chat, la tarjeta móvil y la escritura tras confirmar quedan pendientes de integración. El borrador se mantiene en memoria del proceso.

Consulta el [contrato de registros de salud](../datos/REGISTROS-DE-SALUD.md) para ver los campos y sus validaciones y la [política de seguridad veterinaria](../seguridad/SEGURIDAD-VETERINARIA-Y-LIMITES.md) para conocer los límites del chat.
