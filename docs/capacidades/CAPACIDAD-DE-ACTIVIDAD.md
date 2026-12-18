# Capacidad de actividad y estadísticas de paseos

## Estado

El motor determinista, la lectura autorizada y paginada de `Routes` y las tools conversacionales de actividad están implementados y probados. El ejecutable registra estas capacidades cuando se configura explícitamente la conexión de solo lectura a Firestore.

## Separación de responsabilidades

La capacidad se divide en tres fronteras:

1. El repositorio autorizado obtiene exclusivamente los paseos del principal autenticado y del periodo solicitado.
2. El motor de estadísticas recibe `WalkRecord` canónicos y calcula resultados tipados sin conocer Firebase, el modelo de lenguaje ni el transporte HTTP.
3. La integración conversacional selecciona una operación permitida y presenta el resultado sin recalcular ni alterar las cifras.

Las estadísticas funcionales de paseos no forman parte de la telemetría del chatbot. La instrumentación de uso, errores y consumo del proveedor pertenece al módulo independiente de analytics.

## Fuente de datos

No existe una base de datos seleccionada por defecto dentro del motor. `ActivityStatisticsService` recibe una implementación de `RouteRepository` mediante inyección de dependencias:

- Las pruebas ordinarias utilizan repositorios controlados y datos sintéticos.
- El adaptador `FirestoreRouteRepository` consulta la colección real `Routes` cuando el arranque recibe proyecto, base de datos y credenciales ADC.
- El ejecutable registra las tools de actividad solo cuando `DAPPYDOGS_FIRESTORE_PROJECT_ID` está configurado; en caso contrario no inicializa Firestore.

Ningún cálculo escribe, corrige o completa documentos de Firestore.

## Estadísticas disponibles

| Resultado | Unidad | Periodo vacío | Descripción |
|---|---:|---:|---|
| Número de paseos | Paseos | `0` | Cantidad de paseos válidos dentro del periodo semiabierto. |
| Distancia total | Metros | `0` | Suma exacta de las distancias canónicas. |
| Duración total | Segundos | `0` | Suma de las duraciones canónicas. |
| Distancia media | Metros por paseo | Ausente | Distancia total dividida por el número de paseos. |
| Duración media | Segundos por paseo | Ausente | Duración total dividida por el número de paseos. |
| Diferencia de paseos | Paseos | `0` cuando ambos coinciden | Diferencia absoluta entre el periodo actual y el de referencia. |
| Diferencia de distancia | Metros | `0` cuando ambos coinciden | Diferencia absoluta entre ambos periodos. |
| Diferencia de duración | Segundos | `0` cuando ambos coinciden | Diferencia absoluta entre ambos periodos. |
| Variación porcentual de paseos | Porcentaje | Ausente si la referencia es `0` | Cambio relativo respecto al periodo de referencia. |
| Variación porcentual de distancia | Porcentaje | Ausente si la referencia es `0` | Cambio relativo respecto al periodo de referencia. |
| Variación porcentual de duración | Porcentaje | Ausente si la referencia es `0` | Cambio relativo respecto al periodo de referencia. |

El motor mantiene metros y segundos como unidades canónicas. La presentación de una comparación utiliza una tabla Markdown y convierte distancias largas a kilómetros y duraciones a horas, minutos y segundos. Esta conversión se limita al renderizado; el payload estructurado conserva las unidades canónicas y toda la precisión del cálculo.

## Periodos soportados por el motor

- Cualquier intervalo UTC válido con inicio incluido y final excluido.
- Semana actual desde el lunes a medianoche en la zona horaria configurada hasta el instante proporcionado por el reloj.
- Mes actual desde el primer día a medianoche en la zona horaria configurada hasta el instante proporcionado por el reloj.
- Dos periodos explícitos para realizar una comparación básica.

El reloj es inyectable y la zona horaria utiliza identificadores IANA. Los cambios de mes, año y horario estacional se resuelven antes de convertir los límites a UTC.

## Catálogo conversacional disponible

Las siguientes formulaciones son variaciones representativas de las intenciones disponibles. El modelo selecciona una tool tipada; no se realiza coincidencia literal con las frases.

| Intención | Variaciones representativas | Resultado determinista requerido |
|---|---|---|
| Contar paseos de la semana | «¿Cuántos paseos hemos dado esta semana?»<br/>«¿Cuántas veces ha salido esta semana?»<br/>«Dime el número de paseos de esta semana» | Número de paseos del periodo semanal. |
| Consultar distancia semanal | «¿Cuánto ha paseado esta semana?»<br/>«¿Qué distancia hemos recorrido esta semana?»<br/>«Dime los kilómetros paseados esta semana» | Distancia total semanal, convertida para presentación. |
| Consultar duración semanal | «¿Cuánto tiempo ha paseado esta semana?»<br/>«¿Cuántos minutos hemos estado paseando esta semana?»<br/>«Dime la duración total de los paseos de esta semana» | Duración total semanal, convertida para presentación. |
| Consultar promedios | «¿Cuál es la distancia media de sus paseos?»<br/>«¿Cuánto dura de media cada paseo?»<br/>«Dime el promedio de actividad por paseo» | Distancia media, duración media o ambas. |
| Consultar actividad mensual | «¿Cuántos paseos lleva este mes?»<br/>«¿Qué distancia ha recorrido este mes?»<br/>«Resume la actividad de este mes» | Resumen mensual solicitado. |
| Comparar periodos | «Compara este mes con el anterior»<br/>«¿Ha paseado más este mes que el pasado?»<br/>«¿Cómo ha cambiado la actividad respecto al periodo anterior?» | Diferencias absolutas y porcentuales de los periodos autorizados. |

También se puede consultar el año natural anterior o los últimos dos años desde el momento de la consulta. Por ejemplo: «¿Cuántos paseos di el año pasado?» o «¿Cuánta distancia recorrí en los últimos dos años?». Estas respuestas se calculan sobre los paseos registrados, no sobre el historial de mensajes ni la telemetría del chatbot. Un día concreto o un intervalo arbitrario permanecen fuera del catálogo.

## Paseos individuales y récords

La tool `get_walk_record` permite consultar el último paseo válido y los máximos o mínimos por duración o distancia. Si el usuario no indica un periodo, la consulta recorre de forma paginada todo el historial válido; también admite los periodos cerrados del resumen de actividad.

El usuario puede solicitar únicamente la fecha, la duración, la distancia o una combinación de esos detalles. Los registros con distancia cero se excluyen de estas consultas individuales para no presentar un paseo sin desplazamiento fiable como último paseo o récord. Los datos se seleccionan por código y el modelo no recibe rutas, coordenadas ni documentos completos.

Cuando «paseo más largo» o «paseo más corto» no concreta el criterio, el asistente pregunta si se refiere a duración, distancia o ambas. La respuesta se conserva dentro de la conversación para ejecutar una o las dos consultas solicitadas.

Variaciones representativas:

- «¿Cuánto duró mi último paseo?»
- «¿Cuándo fue el paseo más reciente?»
- «¿Cuál ha sido mi paseo de mayor duración?»
- «¿Qué distancia máxima he recorrido en un paseo?»
- «¿Cuál fue el paseo más corto del mes pasado?»
- «¿Cuál ha sido la distancia mínima recorrida en un paseo?»

## Casos vacíos y comparaciones

Cuando no existen paseos válidos, el resultado distingue una actividad vacía de un error de acceso a datos. Los totales son cero y los promedios permanecen ausentes. Si el periodo de referencia de una comparación tiene valor cero, se devuelve la diferencia absoluta, pero no se fabrica un porcentaje.

## Verificación

Las pruebas automatizadas cubren totales, promedios, precisión decimal, periodos vacíos, límites incluidos y excluidos, cambios de calendario y horario estacional, comparaciones con referencia cero, paginación completa, cursores repetidos, límites de seguridad, contratos cerrados de tools, minimización de métricas, aislamiento por principal y respuestas fundamentadas del orquestador.
