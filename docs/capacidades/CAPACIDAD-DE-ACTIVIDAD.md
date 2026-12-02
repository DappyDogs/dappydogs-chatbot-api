# Capacidad de actividad y estadísticas de paseos

## Estado

El motor determinista de estadísticas está implementado y probado. La lectura autorizada y paginada de `Routes` también está implementada mediante un puerto independiente. La exposición de estos cálculos como herramientas del chatbot y su presentación conversacional permanecen pendientes; por tanto, las preguntas de este documento todavía no están disponibles en el ejecutable del chat.

## Separación de responsabilidades

La capacidad se divide en tres fronteras:

1. El repositorio autorizado obtiene exclusivamente los paseos del principal autenticado y del periodo solicitado.
2. El motor de estadísticas recibe `WalkRecord` canónicos y calcula resultados tipados sin conocer Firebase, el modelo de lenguaje ni el transporte HTTP.
3. La futura integración conversacional seleccionará una operación permitida y presentará el resultado sin recalcular ni alterar las cifras.

Las estadísticas funcionales de paseos no forman parte de la telemetría del chatbot. La instrumentación de uso, errores y consumo del proveedor pertenece al módulo independiente de analytics.

## Fuente de datos

No existe una base de datos seleccionada por defecto dentro del motor. `ActivityStatisticsService` recibe una implementación de `RouteRepository` mediante inyección de dependencias:

- Las pruebas ordinarias utilizan repositorios controlados y datos sintéticos.
- El adaptador `FirestoreRouteRepository` permite consultar la colección real `Routes` cuando el arranque de la aplicación lo componga explícitamente con proyecto, base de datos, credenciales y principal autenticado.
- El ejecutable actual del chat utiliza una fuente local de perfiles y todavía no compone el repositorio de paseos.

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

El motor mantiene metros y segundos como unidades canónicas. La conversión a kilómetros, minutos u horas y el redondeo de presentación corresponden a la futura capa conversacional, no al cálculo.

## Periodos soportados por el motor

- Cualquier intervalo UTC válido con inicio incluido y final excluido.
- Semana actual desde el lunes a medianoche en la zona horaria configurada hasta el instante proporcionado por el reloj.
- Mes actual desde el primer día a medianoche en la zona horaria configurada hasta el instante proporcionado por el reloj.
- Dos periodos explícitos para realizar una comparación básica.

El reloj es inyectable y la zona horaria utiliza identificadores IANA. Los cambios de mes, año y horario estacional se resuelven antes de convertir los límites a UTC.

## Catálogo conversacional planificado

Las siguientes formulaciones son variaciones representativas de intenciones futuras. No constituyen frases literales ni capacidades disponibles todavía.

| Intención | Variaciones representativas | Resultado determinista requerido |
|---|---|---|
| Contar paseos de la semana | «¿Cuántos paseos hemos dado esta semana?»<br/>«¿Cuántas veces ha salido esta semana?»<br/>«Dime el número de paseos de esta semana» | Número de paseos del periodo semanal. |
| Consultar distancia semanal | «¿Cuánto ha paseado esta semana?»<br/>«¿Qué distancia hemos recorrido esta semana?»<br/>«Dime los kilómetros paseados esta semana» | Distancia total semanal, convertida para presentación. |
| Consultar duración semanal | «¿Cuánto tiempo ha paseado esta semana?»<br/>«¿Cuántos minutos hemos estado paseando esta semana?»<br/>«Dime la duración total de los paseos de esta semana» | Duración total semanal, convertida para presentación. |
| Consultar promedios | «¿Cuál es la distancia media de sus paseos?»<br/>«¿Cuánto dura de media cada paseo?»<br/>«Dime el promedio de actividad por paseo» | Distancia media, duración media o ambas. |
| Consultar actividad mensual | «¿Cuántos paseos lleva este mes?»<br/>«¿Qué distancia ha recorrido este mes?»<br/>«Resume la actividad de este mes» | Resumen mensual solicitado. |
| Comparar periodos | «Compara este mes con el anterior»<br/>«¿Ha paseado más este mes que el pasado?»<br/>«¿Cómo ha cambiado la actividad respecto al periodo anterior?» | Diferencias absolutas y porcentuales de los periodos autorizados. |

Las consultas sobre el último paseo, un día concreto, semanas anteriores o meses anteriores necesitan que la futura herramienta defina y valide esos periodos. No se presentan como disponibles únicamente porque el motor acepte intervalos explícitos.

## Casos vacíos y comparaciones

Cuando no existen paseos válidos, el resultado distingue una actividad vacía de un error de acceso a datos. Los totales son cero y los promedios permanecen ausentes. Si el periodo de referencia de una comparación tiene valor cero, se devuelve la diferencia absoluta, pero no se fabrica un porcentaje.

## Verificación

Las pruebas automatizadas cubren totales, promedios, precisión decimal, periodos vacíos, límites incluidos y excluidos, cambios de calendario y horario estacional, comparaciones con referencia cero, paginación completa, cursores repetidos y límites de seguridad.
