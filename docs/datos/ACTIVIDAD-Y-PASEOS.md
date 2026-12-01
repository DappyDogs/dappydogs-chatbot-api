# Acceso a actividad y paseos

## Propósito

Este documento describe el contrato con el que la API consulta los paseos asociados al usuario autenticado y traduce los documentos existentes de `Routes` a un modelo canónico de actividad. Esta capa solo realiza lecturas y nunca corrige, completa ni reescribe los datos de origen.

## Autoridad e identidad

El repositorio recibe un `AuthenticatedPrincipal` ya verificado y filtra cada consulta mediante `principal.uid`. No acepta un identificador de usuario procedente del cliente, del modelo de lenguaje ni del cursor de paginación.

La consulta combina obligatoriamente:

1. Igualdad de `userId` con el principal autenticado.
2. Inicio del periodo incluido mediante `time >= start`.
3. Fin del periodo excluido mediante `time < end`.
4. Orden estable por `time` y por identificador interno del documento.
5. Límite máximo de 500 documentos por página.

El cursor solo conserva la posición temporal y el identificador interno necesarios para continuar el mismo periodo. Rechaza tiempos no finitos, posiciones fuera del periodo, identificadores vacíos, separadores de ruta y longitudes incompatibles con Firestore. El cursor no cambia el filtro de identidad.

## Proyección mínima

La consulta solicita exclusivamente:

- `userId`.
- `time`.
- `durationInSeconds`.
- `distanceInMeters`.

No solicita ni deserializa `coordinates`, imágenes, nombres, raza ni el campo histórico opcional `id`. Las dos variantes superiores observadas, con y sin `id`, producen el mismo contrato bruto porque ese valor no es una identidad canónica.

## Modelo canónico

Cada `WalkRecord` válido contiene:

- Inicio como `datetime` UTC consciente de zona.
- Duración positiva expresada en segundos enteros.
- Distancia no negativa expresada en metros mediante `Decimal`.

`Routes.time` admite enteros y decimales en escala Unix de segundos. Los valores con escala de milisegundos, cadenas, booleanos, valores no finitos o fechas fuera del rango representable se rechazan como incompatibles. La conversión sucede únicamente en memoria y nunca se persiste en Firestore.

## Política de compatibilidad

Los límites defensivos actuales son una duración máxima de 24 horas y una distancia máxima de 200 kilómetros por paseo. Impiden que los valores extremos observados contaminen cálculos posteriores sin modificar el origen. Estos límites son configuración de compatibilidad del producto y deberán revisarse si se valida un caso de uso legítimo que los supere.

La distancia cero se conserva porque puede representar un paseo registrado sin desplazamiento fiable, pero genera la advertencia saneada `zero_distance`. Una duración nula o negativa invalida el registro porque no representa un intervalo utilizable.

Los documentos incompatibles se excluyen sin convertir sus campos silenciosamente en cero. Las categorías cerradas son:

- `duplicate_document`.
- `invalid_distance`.
- `invalid_duration`.
- `invalid_timestamp`.
- `malformed_document`.
- `principal_mismatch`.
- `zero_distance`.

Los eventos de compatibilidad no contienen identificadores, coordenadas ni valores originales.

## Paginación e índices

Cada página consulta como máximo el tamaño solicitado más un documento para determinar si existe continuación. El tamaño permitido es de 1 a 500. Los historiales grandes se recorren mediante cursor y nunca mediante una lectura global previa. La llamada al SDK aplica un timeout explícito y configurable de diez segundos por defecto; los fallos y agotamientos se traducen a un error de fuente saneado.

La consulta necesita un índice de colección compatible con igualdad por `userId` y orden ascendente por `time`; Firestore añade el identificador documental como desempate estable. La consola del proyecto compartido confirma que el índice manual de `Routes` con `userId`, `time` y `__name__` ascendentes está habilitado. Esta implementación utiliza esa forma de consulta, pero no crea índices ni modifica configuración remota.

## Evidencia automatizada

Las pruebas verifican:

- Aislamiento por el principal autenticado y periodo autorizado.
- Proyección mínima sin `coordinates`.
- Orden y cursor deterministas.
- Paginación acotada.
- Enteros y decimales Unix en segundos.
- Rechazo de milisegundos, tipos incorrectos y valores no finitos.
- Política para duración, distancia cero y distancias extremas.
- Compatibilidad con variantes que incluyen o no el campo `id`.
- Exclusión de duplicados y documentos malformados mediante eventos saneados.
- Saneamiento de fallos del proveedor.

## Verificación con Firestore

Se ha ejecutado una consulta controlada de solo lectura contra la base `(default)` del proyecto configurado, limitada a un documento y sin imprimir identificadores ni valores de origen. La consulta utilizó el repositorio de producto, el índice habilitado y las credenciales ADC del entorno. El resultado produjo un registro canónico sin eventos de incompatibilidad, con fecha UTC, duración entera, distancia decimal y cursor de continuación.

## Dependencias pendientes

La capacidad conversacional y las estadísticas de actividad todavía requieren sus propios casos de uso y herramientas cerradas. El uso permanente de Firestore en el ejecutable requiere completar la composición de Firebase durante el arranque; las pruebas ordinarias continúan utilizando dobles deterministas.
