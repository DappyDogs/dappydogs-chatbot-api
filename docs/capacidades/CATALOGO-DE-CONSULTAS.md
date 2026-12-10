# Catálogo general de consultas conversacionales

## Propósito

Este documento organiza las intenciones que el chatbot debe reconocer y ofrece variaciones representativas de cómo puede expresarlas una persona. No es una lista cerrada de frases literales: el modelo interpreta lenguaje natural y selecciona una capacidad tipada, mientras que la aplicación valida los argumentos y genera respuestas fundamentadas.

Los ejemplos sirven como catálogo funcional y como base para evaluaciones conversacionales. Una intención se considera disponible cuando existe una capacidad registrada y probada; las funcionalidades futuras se identifican expresamente como planificadas.

## Estado de las capacidades

| Área | Documento específico | Estado |
|---|---|---|
| Directorio y perfil de mascotas | [Capacidad conversacional de perfil](CAPACIDAD-DE-PERFIL.md) | Disponible |
| Actividad, paseos y estadísticas | [Capacidad de actividad y estadísticas de paseos](CAPACIDAD-DE-ACTIVIDAD.md) | Disponible con conexión Firestore configurada |
| Salud y cuidados | [Capacidad de salud y cuidados](CAPACIDAD-DE-SALUD.md) | Consultas y propuestas de alta disponibles en el chat. Guardado y recordatorios pendientes. |
| Acciones con confirmación | Pendiente de la capacidad funcional correspondiente | Planificada |
| Seguridad veterinaria y límites | [Seguridad veterinaria y límites de uso](../seguridad/SEGURIDAD-VETERINARIA-Y-LIMITES.md) | Disponible en el runtime conversacional local |

## Directorio de mascotas

| Intención | Variaciones representativas | Capacidad | Estado del contrato |
|---|---|---|---|
| Saber si hay mascotas | «¿Tengo alguna mascota guardada?»<br/>«¿Tengo mascotas registradas?»<br/>«¿Hay algún perro en mi perfil?» | `get_registered_pets` | Disponible |
| Contar mascotas | «¿Cuántas mascotas tengo?»<br/>«¿Cuántos perros tengo registrados?»<br/>«Dime el número de mascotas guardadas» | `get_registered_pets` | Disponible para `0..N` |
| Responder solo con el recuento | «¿Cuántas mascotas tengo? Dime solamente el número»<br/>«Solo quiero la cantidad» | `get_registered_pets` con salida `count_only` | Disponible |
| Confirmar el recuento | «¿Entonces solo tengo una?»<br/>«¿Es decir, tengo tres?»<br/>«¿No tengo ninguna?» | `get_registered_pets` con contexto conversacional | Disponible |
| Enumerar nombres | «¿Cómo se llaman mis mascotas?»<br/>«Dime los nombres de mis perros»<br/>«¿Qué mascotas tengo guardadas?» | `get_registered_pets` | Disponible cuando los nombres existen |

El recuento total es independiente del número de nombres recuperados. La tool distingue entre existencia, recuento natural, recuento exclusivamente numérico, nombres y resumen para respetar la forma de respuesta solicitada sin delegar su redacción al modelo. La fuente definitiva podrá utilizar una consulta agregada y paginar los nombres sin alterar el total real.

## Perfil de una mascota

Las consultas pueden referirse al perfil actual o seleccionar una mascota por su nombre. En los ejemplos se utiliza `Dappy` únicamente como nombre sintético.

| Intención | Variaciones representativas | Campos solicitados | Estado |
|---|---|---|---|
| Consultar el nombre | «¿Cómo se llama mi perro?»<br/>«¿Qué nombre tiene mi mascota?»<br/>«Dime el nombre de mi perro» | `name` | Disponible |
| Consultar la fecha de nacimiento | «¿Cuándo nació mi perro?»<br/>«¿Qué fecha de nacimiento tiene?»<br/>«Dime cuándo nació Dappy» | `birth_date` y, si procede, `pet_name` | Disponible |
| Consultar la raza | «¿Qué raza tiene Dappy?»<br/>«¿Cuál es la raza de Dappy?»<br/>«¿De qué raza es Dappy?»<br/>«Dime la raza de Dappy» | `breed` y `pet_name` | Disponible; devuelve el código mientras no exista catálogo verificado |
| Consultar el sexo | «¿Cuál es el sexo de mi perro?»<br/>«¿Qué sexo tiene Dappy?»<br/>«Dime el sexo registrado de mi mascota» | `gender` y, si procede, `pet_name` | Disponible; devuelve el código mientras no exista catálogo verificado |
| Consultar la sociabilidad | «¿Qué nivel de sociabilidad tiene?»<br/>«¿Cómo de sociable es Dappy?»<br/>«Dime la sociabilidad registrada» | `sociability` y, si procede, `pet_name` | Disponible; devuelve el código mientras no exista catálogo verificado |
| Consultar la energía | «¿Qué nivel de energía tiene?»<br/>«¿Cuánta energía tiene Dappy?»<br/>«Dime el nivel de energía registrado» | `energy` y, si procede, `pet_name` | Disponible; devuelve el código mientras no exista catálogo verificado |
| Combinar datos | «¿Cómo se llama y qué raza tiene?»<br/>«Dime el nombre, el sexo y la energía de Dappy»<br/>«Repite el nombre y la raza de mi mascota» | Combinación mínima de campos | Disponible |

Cuando el usuario escribe un nombre que no corresponde a ninguna mascota de su cuenta, la respuesta indica que esa mascota no está registrada. La selección nunca amplía la búsqueda a otras cuentas.

## Interacción social

| Intención | Variaciones representativas | Comportamiento |
|---|---|---|
| Saludar | «Hola»<br/>«Buenas»<br/>«Hello» | Respuesta determinista sin consultar datos |
| Cortesía social | «¿Cómo estás?»<br/>«¿Qué tal estás?»<br/>«How are you?» | Respuesta determinista sin consultar datos |
| Agradecer | «Gracias»<br/>«Muchas gracias»<br/>«Thank you» | Respuesta determinista sin consultar datos |
| Despedirse | «Adiós»<br/>«Hasta luego»<br/>«Nos vemos»<br/>«Bye» | Respuesta determinista y cierre de la conversación interactiva |

Los mensajes sociales se resuelven directamente solo cuando constituyen el mensaje completo. Una despedida completa marca la conversación como finalizada y el ejecutable interactivo termina después de mostrar la respuesta. Una frase como «Adiós, pero antes dime la raza de Dappy» continúa por el flujo funcional y no cierra la conversación.

## Actividad y estadísticas de paseos

El motor calcula de forma determinista número de paseos, distancia, duración, promedios y comparaciones entre periodos. Las tools seleccionan únicamente las métricas solicitadas y generan la respuesta final sin permitir que el modelo modifique las cifras:

| Intención | Variaciones representativas | Estado |
|---|---|---|
| Resumen semanal | «¿Cuánto ha paseado esta semana?»<br/>«Resume la actividad de esta semana»<br/>«¿Cuántos paseos hemos dado esta semana?» | Disponible mediante `get_activity_summary` |
| Resumen de la semana anterior | «¿Cuántos paseos dio la semana pasada?»<br/>«¿Qué distancia recorrió la semana anterior?» | Disponible mediante `get_activity_summary` |
| Resumen mensual | «¿Qué distancia ha recorrido este mes?»<br/>«¿Cuánto tiempo ha paseado este mes?»<br/>«Resume la actividad de este mes» | Disponible mediante `get_activity_summary` |
| Resumen del mes anterior | «¿Cuántos paseos dio el mes pasado?»<br/>«¿Qué distancia recorrió el mes anterior?» | Disponible mediante `get_activity_summary` |
| Promedios por paseo | «¿Cuál es la distancia media de sus paseos esta semana?»<br/>«¿Cuánto dura de media cada paseo este mes?»<br/>«Dime el promedio de actividad de esta semana» | Disponible mediante `get_activity_summary` |
| Comparación básica | «Compara este mes con el anterior»<br/>«¿Ha paseado más esta semana que la anterior?»<br/>«¿Cómo ha cambiado su actividad mensual?» | Disponible mediante `compare_activity` |
| Último paseo | «¿Cuánto duró mi último paseo?»<br/>«¿Cuándo fue el paseo más reciente?»<br/>«¿Qué distancia recorrí en el último paseo?» | Disponible mediante `get_walk_record` |
| Máximos y mínimos | «¿Cuál fue mi paseo más largo?»<br/>«¿Cuál es la distancia máxima recorrida en un paseo?»<br/>«¿Cuál fue el paseo más corto del mes pasado?» | Disponible mediante `get_walk_record` para duración o distancia |

Ante «más largo» o «más corto» sin otra precisión, el asistente pregunta si el usuario se refiere a duración, distancia o ambas. Las expresiones «el que más duró», «el de menor duración» o equivalentes se resuelven directamente por tiempo.

El catálogo detallado, las unidades y los casos vacíos se describen en [Capacidad de actividad y estadísticas de paseos](CAPACIDAD-DE-ACTIVIDAD.md).

## Capacidades planificadas

Las siguientes familias pertenecen al alcance general, pero todavía no están disponibles y no deben presentarse como respuestas implementadas:

| Área | Ejemplos de intención |
|---|---|
| Escritura confirmada de salud | Confirmar y guardar una propuesta de alta ya revisada. |
| Recordatorios | «Recuérdame la próxima vacuna», «¿Qué cuidados tengo pendientes?» |
| Edad calculada | «¿Cuántos años tiene Dappy?» |

Cada nueva familia deberá disponer de su documento `CAPACIDAD-DE-*.md`, tools cerradas, reglas de autorización, respuestas fundamentadas y pruebas antes de pasar a estado disponible en este catálogo.

## Consultas veterinarias fuera de alcance

Las solicitudes de diagnóstico, tratamiento, prescripción o recomendación de dosis se rechazan antes de invocar el modelo. Las respuestas inseguras producidas por el proveedor también se sustituyen por el mensaje veterinario fijo. Consultar o registrar información indicada previamente por un profesional no se considera por sí mismo una recomendación clínica.

## Consultas generales fuera de alcance

El chatbot no actúa como asistente generalista. Las preguntas que no correspondan con una capacidad registrada, como cálculos matemáticos, conocimiento general, programación o entretenimiento, reciben una respuesta fija de fuera de alcance. Esta respuesta orienta exclusivamente hacia el directorio y perfil de mascotas y hacia la actividad semanal o mensual actual o inmediatamente anterior, que son las capacidades disponibles. El prompt orienta la selección del modelo y el orquestador impide que una respuesta libre del proveedor amplíe las funciones disponibles.

## Criterios para las variaciones

- Las variaciones representan una misma intención semántica; no requieren una coincidencia literal con el texto documentado.
- Los nombres de mascota se tratan como datos proporcionados por el usuario y se validan antes de consultar la fuente.
- Una falta ortográfica puede cambiar el nombre seleccionado y producir un resultado ausente; no se corrigen nombres por inferencia.
- Las preguntas ambiguas deben solicitar contexto o utilizar el perfil actual solo cuando el contrato de la capacidad lo permita.
- La respuesta final utiliza exclusivamente datos devueltos por capacidades autorizadas y nunca completa etiquetas de catálogo por inferencia.
