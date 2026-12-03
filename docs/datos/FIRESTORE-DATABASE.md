# Base de datos de Firestore

## Propósito y alcance

Este documento recoge el inventario y las conclusiones estructurales verificadas de la base de datos utilizada por Dappy Dogs. La información se presenta de forma agregada y no incluye identificadores, valores personales, ubicaciones ni contenido de mensajes.

El chatbot consume únicamente `Users` y `Routes` para las capacidades actuales de perfil y actividad. Las demás colecciones se mantienen fuera del alcance mientras no exista una capacidad contratada que las necesite. La API no corrige, migra, reestructura ni normaliza físicamente los datos existentes.

## Inventario verificado

Se identificaron nueve colecciones raíz y 5.717 documentos raíz. Los mensajes almacenados exclusivamente en subcolecciones no forman parte de ese total.

| Colección | Documentos raíz | Función estructural observada | Alcance del chatbot |
| --- | ---: | --- | --- |
| `Friends` | 171 | Relaciones sociales representadas mediante claves dinámicas. | Fuera de alcance |
| `LikesReceived` | 870 | Interacciones recibidas con estructura de índice social. | Fuera de alcance |
| `LikesSended` | 498 | Interacciones enviadas; se conserva el nombre físico no normalizado. | Fuera de alcance |
| `Messages` | 0 | Contenedor sin documentos raíz; el contenido reside en subcolecciones con nombres dinámicos. | Fuera de alcance |
| `MessagesIndices` | 7 | Índices auxiliares para conversaciones o mensajes. | Fuera de alcance |
| `Notifications` | 141 | Notificaciones con mapas y claves dinámicas. | Fuera de alcance |
| `RoutePoops` | 45 | Eventos asociados a rutas, con propiedad opcional y referencias incompletas. | Fuera de alcance |
| `Routes` | 3.087 | Paseos con usuario, instante, duración, distancia, metadatos duplicados y coordenadas serializadas. | Lectura de actividad |
| `Users` | 898 | Datos de cuenta, propietario, perro, dispositivo, suscripción, ubicación, relaciones y estado de paseo. | Lectura de perfil |
| **Total** | **5.717** | Documentos contabilizados en las colecciones raíz. | — |

## Evaluación del modelo existente

La base heredada no aplica un esquema uniforme. Se observan campos opcionales sin contrato común, estados ausente, nulo y vacío, tipos temporales numéricos o textuales, claves construidas con identificadores, coordenadas serializadas, datos duplicados y referencias que no siempre pueden resolverse.

Ningún campo funcional analizado utiliza de forma consistente tipos nativos de Firestore para timestamps, referencias o geopoints. Esta heterogeneidad obliga a validar cada lectura antes de incorporarla al dominio o a un cálculo.

La API contiene una capa anticorrupción que traduce únicamente los campos necesarios a modelos canónicos. En este proyecto, «normalizar» significa transformar en memoria durante la lectura; nunca significa reescribir los documentos de origen.

## Colección `Users`

`Users` reúne responsabilidades que pertenecen a varios dominios y presenta 87 variantes superiores. Para el perfil del perro se identificaron siete firmas estructurales relevantes entre los 898 documentos.

La adaptación proyecta exclusivamente nombre, fecha de nacimiento y los códigos de raza, sexo, sociabilidad y energía. Excluye correo, datos del propietario, imágenes, tokens, ubicación, suscripción, relaciones y estado del paseo.

`dogDate` contiene principalmente cadenas Unix de diez dígitos, además de representaciones de nueve dígitos, años de cuatro dígitos, valores nulos, ausencias y valores inválidos. La adaptación valida el significado de cada valor, conserva la precisión disponible y no inventa fechas.

Los catálogos se conservan como códigos numéricos hasta disponer de correspondencias verificadas con iOS y Android. Un código sin etiqueta sigue siendo información disponible y no se sustituye por una inferencia del modelo.

El contrato completo se documenta en [Acceso al perfil de usuario](USER-PROFILE.md).

## Colección `Routes`

`Routes` presenta dos variantes superiores: 2.898 documentos comparten nueve campos y 189 añaden un campo `id` que no coincide necesariamente con la identidad documental y no se utiliza como identidad canónica.

`time` aparece como entero en 729 documentos y como decimal en 2.358; ambas variantes utilizan escala Unix de segundos. `durationInSeconds` se valida como entero positivo y `distanceInMeters` admite enteros y decimales no negativos.

La consulta implementada filtra por el usuario autenticado y un periodo semiabierto, pagina con orden estable y proyecta solo `userId`, `time`, `durationInSeconds` y `distanceInMeters`. No solicita ni deserializa coordenadas, imágenes o metadatos del perro.

Los documentos incompatibles se excluyen mediante categorías saneadas para impedir que valores inválidos distorsionen estadísticas posteriores. La transformación ocurre en memoria y no modifica Firestore.

La consola confirma un índice de colección habilitado sobre `userId`, `time` y `__name__` ascendentes, compatible con la consulta implementada. El contrato completo se documenta en [Acceso a actividad y paseos](ACTIVIDAD-Y-PASEOS.md).

## Datos de salud y cuidados

No existe una estructura canónica de salud o vacunación reutilizable para el chatbot. Los registros de salud y cuidados constituyen persistencia nueva y se diseñan con esquema versionado, campos estables, timestamps administrados por el servidor, autorización por propietario, validación, idempotencia e integración con el ciclo de vida de la cuenta.

La nueva persistencia no reproduce las prácticas observadas en las colecciones heredadas. Su implementación pertenece a las capacidades específicas de salud y a sus flujos de propuesta y confirmación.

El contrato previsto se describe en [Registros de salud y cuidados](REGISTROS-DE-SALUD.md). La revisión de solo lectura realizada el 2 de diciembre de 2026 confirma que las reglas globales publicadas permiten accesos demasiado amplios a usuarios autenticados. El fragmento estricto de `healthRecords` no puede desplegarse de forma segura mientras esa autorización global siga solapándose; su integración requiere revisar los accesos efectivos de las aplicaciones existentes y sustituir el comodín global sin provocar regresiones.

## Privacidad y operación

`Users`, `Routes`, relaciones, mensajes y notificaciones contienen o permiten inferir información personal. Por ello:

- El modelo recibe únicamente resultados canónicos y minimizados.
- Los logs y diagnósticos utilizan categorías cerradas sin valores originales.
- Las pruebas ordinarias usan fixtures sintéticos y no dependen de datos reales.
- Las comprobaciones contra Firestore requieren autorización explícita, filtros, proyección, límite y timeout.
- Las credenciales y los datos reales no forman parte del repositorio.

## Límites de responsabilidad

La limpieza, homogeneización, migración, eliminación de duplicados, reparación de referencias y rediseño general de la base existente no forman parte del alcance del chatbot. Cualquier remediación del modelo heredado constituye un trabajo separado.

La compatibilidad implementada se limita a las variaciones de `Users` y `Routes` que afectan a las capacidades contratadas. Las colecciones sociales, de mensajería, notificaciones y eventos auxiliares no requieren modelos ni repositorios en esta API.
