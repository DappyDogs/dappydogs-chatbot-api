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
4. En el chat del emulador, la vista previa pregunta si quieres guardar. Puedes responder «Sí», «Los datos están bien» o «Confirmo» para guardar exactamente la propuesta revisada. Repetir la confirmación devuelve el resultado del primer guardado.

Las fechas y horas de nuevas citas se interpretan en la zona `Europe/Madrid` y la vista previa muestra la hora peninsular española. El contrato conserva el instante en UTC.

Puedes indicar la fecha como `13/12`, `13/12/26`, `13/12/2026` o `1/9`. Si omites el año, se usa el año actual en Madrid. Una expresión como «el día 01/09 del año que viene» selecciona el año siguiente. También puedes responder «mañana», «pasado mañana» o «el domingo que viene». La vista previa muestra siempre la fecha completa para que puedas comprobarla antes de guardar.

La edición de la propuesta de alta está disponible en el servicio. La tarjeta móvil y la activación del guardado en un entorno real quedan pendientes de integración.

## Modificar un registro existente

En el chat del emulador, puedes pedir «Cambia al día 20 la cita de Revisión anual de mi perro» o «Cambia la hora de la cita Revisión anual a las 16:00». El chat identifica el registro por su motivo o nombre y, si hace falta, pide la fecha original. La vista previa muestra el registro y los valores anterior y nuevo. Si solo cambias la hora, conserva la fecha.

Tras revisar los cambios, responde «Sí», «Los datos están bien» o «Confirmo» para aplicar la modificación. Si el registro cambió desde que se preparó la propuesta, solicita el cambio de nuevo para revisar los datos actualizados.

Después de consultar las citas puedes pedir «Quiero modificar una de ellas». Si hay varias, el chat pide que identifiques la cita. «Mueve la Revisión anual al día siguiente a la misma hora» desplaza la fecha de la cita registrada y conserva su hora local.

Para vacunas y otros cuidados puedes nombrar el registro o pedir que se te muestren las coincidencias. Si dices «la hora» después de seleccionar una cita, el chat conserva esa selección y pregunta la hora nueva.

El chat distingue si estás consultando registros, eligiendo uno, indicando el cambio o revisando una propuesta. Puedes responder en lenguaje natural a la pregunta pendiente o cambiar de tema. El servicio conserva la selección y la versión de la propuesta para aplicar el cambio que confirmes.

Consulta el [contrato de registros de salud](../datos/REGISTROS-DE-SALUD.md) para ver los campos y sus validaciones y la [política de seguridad veterinaria](../seguridad/SEGURIDAD-VETERINARIA-Y-LIMITES.md) para conocer los límites del chat.
