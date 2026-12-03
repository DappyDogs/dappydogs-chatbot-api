# Registros de salud y cuidados

## Propósito

`healthRecords` almacena información de salud y cuidados comunicada por el usuario. Es una estructura nueva y versionada; no reutiliza ni corrige formatos de las colecciones heredadas.

La ruta canónica es:

```text
Users/{uid}/healthRecords/{recordId}
```

El propietario se obtiene siempre de la identidad autenticada. Ni el modelo ni el cliente pueden elegir otro `uid`.

## Contrato común de la versión 1

| Campo | Tipo | Obligatorio | Regla |
|---|---|---:|---|
| `recordId` | cadena | Sí | Identificador estable; coincide con el documento. |
| `ownerUid` | cadena | Sí | Usuario propietario obtenido del principal autenticado. |
| `recordType` | enum | Sí | `vaccination`, `deworming`, `medication` o `appointment`. |
| `schemaVersion` | entero | Sí | Valor cerrado `1`. |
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

La versión 1 no añade dosis, diagnósticos ni instrucciones clínicas no acordadas. `endDate` no puede ser anterior a `startDate`.

## Cita veterinaria

| Campo | Tipo | Obligatorio |
|---|---|---:|
| `subject` | cadena | Sí |
| `scheduledAt` | timestamp | Sí |
| `veterinarian` | objeto | No |

## Asociación futura a mascotas

La versión 1 pertenece al usuario y mantiene el alcance actual de una única mascota efectiva por cuenta. No incorpora un identificador especulativo ni duplica el perfil heredado. El soporte real para varias mascotas requerirá una nueva versión de esquema que introduzca una referencia estable y una migración explícita.

## Consultas e índices

La configuración versionada incluye índices para:

- Tipo y fecha de aplicación.
- Tipo y próxima fecha.
- Tipo y fecha de inicio de medicación.
- Tipo y fecha de cita.
- Paginación estable mediante el identificador documental.

Las consultas se ejecutan siempre dentro de `Users/{uid}/healthRecords`; no se realiza un escaneo global para localizar registros de un usuario.

## Reglas y escrituras

Las reglas permiten a un usuario autenticado leer exclusivamente su propia subcolección. Todas las escrituras directas desde clientes quedan denegadas. Las escrituras futuras se realizarán desde la API mediante Firebase Admin, después de validar el contrato y completar el flujo de confirmación idempotente.

El fichero `firebase/firestore.health-records.rules` es un arnés aislado para el emulador. No contiene las reglas globales actuales del cliente y no debe desplegarse directamente en producción. Antes de cualquier despliegue, su bloque específico debe integrarse y probarse sobre una exportación verificada de las reglas reales.

### Compatibilidad con las reglas publicadas

La versión de reglas de Firestore publicada en `dog-community` se verificó en modo lectura el 2 de diciembre de 2026. Contiene una autorización global de lectura y escritura para cualquier usuario autenticado.

Este patrón es incompatible con el aislamiento requerido para `healthRecords`: las coincidencias de reglas son aditivas y una autorización global verdadera no puede anularse mediante una regla más específica que deniegue el acceso. Este comportamiento está definido por Firebase en la documentación sobre [reglas con coincidencias solapadas](https://firebase.google.com/docs/firestore/security/rules-structure#overlapping_match_statements).

Por tanto, el despliegue permanece bloqueado hasta sustituir la autorización global por reglas explícitas compatibles con los accesos que realmente necesitan las aplicaciones existentes. Esa modificación debe coordinarse y probarse con iOS y Android; aplicar únicamente el fragmento nuevo produciría una falsa sensación de seguridad y sustituir todas las reglas por el arnés del emulador rompería otros accesos.

Esta limitación no afecta al contrato de dominio ni a las pruebas locales y no autoriza a sanear o modificar documentos existentes.

## Evolución

Un lector de la versión 1 rechaza versiones desconocidas para evitar interpretaciones parciales. Una evolución compatible requiere:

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
