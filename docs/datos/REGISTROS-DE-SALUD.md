# Registros de salud y cuidados

## Propósito

`healthRecords` almacena información de salud y cuidados comunicada por el usuario. Es una estructura nueva y versionada; no reutiliza ni corrige formatos de las colecciones heredadas.

La ruta canónica es:

```text
Users/{uid}/healthRecords/{recordId}
```

El propietario se obtiene siempre de la identidad autenticada. Ni el modelo ni el cliente pueden elegir otro `uid`.

## Contrato común de la versión 2

| Campo | Tipo | Obligatorio | Regla |
|---|---|---:|---|
| `recordId` | cadena | Sí | Identificador estable; coincide con el documento. |
| `ownerUid` | cadena | Sí | Usuario propietario obtenido del principal autenticado. |
| `recordType` | enum | Sí | `vaccination`, `deworming`, `medication` o `appointment`. |
| `schemaVersion` | entero | Sí | Valor cerrado `2`. |
| `petId` | cadena | Sí | Clave provisional derivada del nombre normalizado de la mascota dentro de la cuenta propietaria. |
| `origin` | enum | Sí | `chatbot`, `mobile_app` o `system`. |
| `idempotencyKey` | cadena | Sí | Clave estable para evitar duplicados en la confirmación. |
| `createdAt` | timestamp | Sí | Instante gestionado por el servidor. |
| `updatedAt` | timestamp | Sí | Instante gestionado por el servidor, no anterior a `createdAt`. |

Los objetos son cerrados: una propiedad desconocida invalida el registro. Las cadenas se recortan y tienen límites explícitos. Las claves dinámicas y los indicadores numéricos quedan prohibidos.

## Fechas civiles e instantes

Las fechas sin hora se almacenan en formato ISO `AAAA-MM-DD`. Este formato representa un día civil, conserva el orden cronológico y evita convertirlo artificialmente en un instante dependiente de una zona horaria.

Los eventos con hora y los campos de auditoría utilizan timestamps nativos de Firestore. No se aceptan timestamps Unix escritos como cadenas ni fechas con formatos locales.

## Vacunación

| Campo | Tipo | Obligatorio |
|---|---|---:|
| `vaccineName` | cadena | Sí |
| `applicationDate` | fecha civil | Sí |
| `nextApplicationDate` | fecha civil | No |
| `batchNumber` | cadena | Sí |
| `vaccineExpirationDate` | fecha civil | Sí |
| `veterinarian` | objeto | Sí |

`nextApplicationDate` debe ser posterior a `applicationDate`. La relación entre caducidad y aplicación se conserva como información registrada y no se utiliza para emitir una valoración clínica ni para impedir documentar un hecho histórico.

El veterinario incluye nombre, apellidos, tipo de acreditación y número profesional. Los tipos admitidos inicialmente son la cédula profesional mexicana y el número de colegiado español.

## Desparasitación

| Campo | Tipo | Obligatorio |
|---|---|---:|
| `productName` | cadena | Sí |
| `applicationDate` | fecha civil | Sí |
| `nextApplicationDate` | fecha civil | No |
| `veterinarian` | objeto | No |

## Medicación registrada

| Campo | Tipo | Obligatorio |
|---|---|---:|
| `medicationName` | cadena | Sí |
| `startDate` | fecha civil | Sí |
| `endDate` | fecha civil | No |
| `veterinarian` | objeto | No |

El contrato no añade dosis, diagnósticos ni instrucciones clínicas no acordadas. `endDate` no puede ser anterior a `startDate`.

## Cita veterinaria

| Campo | Tipo | Obligatorio |
|---|---|---:|
| `subject` | cadena | Sí |
| `scheduledAt` | timestamp | Sí |
| `veterinarian` | objeto | No |

## Asociación a mascotas

Cada registro pertenece a la cuenta autorizada mediante `ownerUid` y se vincula provisionalmente a la mascota mediante `petId`. El servicio deriva esa clave de `dogName` en el perfil autorizado, homogeneizando mayúsculas, tildes y espacios. Un cambio de nombre que modifique la clave deja fuera de las consultas los registros con el nombre anterior. Si el mismo nombre normalizado coincide con varias mascotas, el servicio rechaza la selección por nombre. Esta clave no distingue la reutilización del mismo nombre en una misma cuenta.

## Consultas e índices

La configuración versionada incluye índices con filtro por mascota y tipo para:

- Tipo y fecha de aplicación.
- Tipo y próxima fecha.
- Tipo y fecha de inicio de medicación.
- Tipo y fecha de cita.
- Paginación estable mediante el identificador documental.

Las consultas se ejecutan siempre dentro de `Users/{uid}/healthRecords`; no se realiza un escaneo global para localizar registros de un usuario.

El chat puede listar vacunaciones, desparasitaciones, medicaciones y citas por mascota y tipo. Si el usuario indica un nombre, el servicio lo contrasta con su perfil autorizado. Si omite el nombre y hay varias mascotas, el chat pregunta cuál debe consultar. Puede consultar próximas aplicaciones de vacunas y desparasitaciones desde el día actual en la zona horaria configurada, y próximas citas desde el instante actual. Las fechas civiles se muestran sin conversión y las horas de las citas se muestran en UTC.

La respuesta indica la mascota asociada y muestra los datos y fechas registrados. El repositorio pagina por fecha e identificador y valida la cuenta, la mascota y la versión de cada registro recuperado. El modelo puede pedir una consulta por nombre y la aplicación resuelve la identidad. Los datos devueltos se renderizan en la aplicación y quedan fuera del historial remitido al modelo.

La baja de cuentas y el borrado en cascada pertenecen al ciclo de vida de cuentas del producto. La consulta de salud es de solo lectura.

## Reglas y escrituras

Las reglas permiten a un usuario autenticado leer exclusivamente su propia subcolección. Todas las escrituras directas desde clientes quedan denegadas. Las escrituras futuras se realizarán desde la API mediante Firebase Admin, después de validar el contrato y completar el flujo de confirmación idempotente.

El fichero `firebase/firestore.health-records.rules` es un arnés aislado para el emulador. No contiene las reglas globales actuales del cliente y no debe desplegarse directamente en producción. Antes de cualquier despliegue, su bloque específico debe integrarse y probarse sobre una exportación verificada de las reglas reales.

### Compatibilidad con las reglas publicadas

La versión de reglas de Firestore publicada en `dog-community` se verificó en modo lectura el 2 de diciembre de 2026. Contiene una autorización global de lectura y escritura para cualquier usuario autenticado.

Este patrón es incompatible con el aislamiento requerido para `healthRecords`: las coincidencias de reglas son aditivas y una autorización global verdadera no puede anularse mediante una regla más específica que deniegue el acceso. Este comportamiento está definido por Firebase en la documentación sobre [reglas con coincidencias solapadas](https://firebase.google.com/docs/firestore/security/rules-structure#overlapping_match_statements).

Por tanto, el despliegue permanece bloqueado hasta sustituir la autorización global por reglas explícitas compatibles con los accesos que realmente necesitan las aplicaciones existentes. Esa modificación debe coordinarse y probarse con iOS y Android; aplicar únicamente el fragmento nuevo produciría una falsa sensación de seguridad y sustituir todas las reglas por el arnés del emulador rompería otros accesos.

Esta limitación no afecta al contrato de dominio ni a las pruebas locales y no autoriza a sanear o modificar documentos existentes.

## Propuestas de alta

La aplicación puede construir una propuesta de alta a partir de campos extraídos y validarlos con el mismo contrato que usa el registro de salud. La cuenta y la mascota se resuelven en el servicio. El identificador de operación, la versión y los instantes de auditoría se generan en el servidor.

La propuesta queda ligada a la cuenta y a la conversación. La edición sustituye los campos del formulario por un conjunto completo, incrementa la versión y conserva el vencimiento original. Una edición inválida no altera la propuesta. Cancelar o caducar impide que se pueda confirmar. La verificación previa a la confirmación usa el contenido revisado y exige la versión vigente.

La implementación en memoria conserva propuestas durante 15 minutos por defecto y retiene los estados terminales como máximo otro intervalo equivalente. El chat del emulador usa el adaptador de Firestore para conservar la propuesta y habilitar la confirmación.

El adaptador de Firestore usa un documento por operación, identificado por la clave opaca. Guarda `schemaVersion`, `ownerUid`, `conversationId`, `version`, `state`, `createdAt`, `updatedAt`, `expiresAt`, `purgeAt`, el nombre de la mascota y un objeto `record` con los campos del contrato. El servidor calcula la expiración y el adaptador fija `purgeAt` para limpiar propuestas y comprobantes tras su periodo de retención. La política TTL debe configurarse al desplegar el adaptador. La confirmación comprueba el vencimiento independientemente de la limpieza.

El chat acepta peticiones de alta para preparar una propuesta. Si faltan campos obligatorios, pregunta por ellos. Cuando los datos pasan la validación, muestra la mascota y los campos para revisión y devuelve una propuesta estructurada con su identificador opaco, versión y vencimiento. El identificador se entrega al consumidor mediante el resultado de aplicación y queda fuera del texto del chat. La edición validada está disponible en el servicio de propuestas.

Para las citas, el formulario recoge fecha y hora por separado y usa la hora peninsular española (`Europe/Madrid`). La vista previa muestra la hora local y el borrador conserva el instante en UTC. Si la hora es ambigua o inexistente por un cambio de hora, se pide al usuario que indique otra.

La confirmación crea el registro, crea un comprobante y marca la propuesta como consumida en una sola escritura por lotes, condicionada a que la propuesta conserve su última marca de actualización. El registro usa timestamps de Firestore para auditoría. Un reintento equivalente devuelve el mismo identificador. La reutilización de una clave para otra propuesta o una versión incorrecta se rechaza.

El endpoint `POST /v1/health-records/confirm` se habilita al configurar el servicio de confirmación. Requiere Firebase Auth y App Check. El cuerpo admite únicamente `conversation_id`, `operation_id`, `version` e `idempotency_key`. La composición desplegada y la integración móvil siguen pendientes.

Las propuestas de modificación guardan el registro original y su revisión de Firestore. Se combinan los cambios explícitos con el registro original y se revalida el resultado completo. La confirmación comprueba la revisión del registro mediante una precondición en el mismo lote que consume la propuesta y actualiza únicamente los campos confirmados y `updatedAt`. Se conservan el identificador, la fecha de creación y los demás metadatos de alta.

## Evolución

Las consultas usan el contrato de la versión 2. La versión 1 carece de `petId` y sus registros no se atribuyen automáticamente a ninguna mascota. Una evolución compatible requiere:

1. Definir un contrato nuevo con versión incrementada.
2. Mantener el lector anterior mientras existan documentos de esa versión.
3. Añadir índices y pruebas antes de producir nuevos documentos.
4. Ejecutar cualquier migración mediante un proceso explícito, auditable e idempotente.

Esta política se aplica únicamente a `healthRecords`; no implica migrar ni sanear colecciones heredadas.

## Validación local

Las validaciones de dominio se ejecutan con:

```powershell
make test
```

Las reglas se prueban exclusivamente contra el emulador:

```powershell
make install-rules
make test-rules
```

El proyecto de emulación usa el identificador ficticio `demo-dappydogs` y no se conecta a Firestore real. El emulador de Firestore requiere Java; se recomienda Java 21 para mantener compatibilidad con sus siguientes versiones. La instalación y requisitos oficiales se mantienen en la [documentación de Firebase Local Emulator Suite](https://firebase.google.com/docs/emulator-suite/install_and_configure).
