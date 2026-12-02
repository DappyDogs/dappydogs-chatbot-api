# Identidad de servicio y acceso a Firebase

## Estado del documento

Este documento describe el contrato de identidad con el que la API de Dappy Dogs verifica credenciales y accede a los datos autorizados de Firebase. Los adaptadores de autenticación y lectura existen, el repositorio de paseos se ha verificado mediante una consulta real de solo lectura y el ejecutable puede componer Firestore de forma explícita cuando se configura el proyecto.

## Dos identidades diferentes

La arquitectura distingue dos identidades que cumplen responsabilidades independientes:

- La identidad del usuario procede de un Firebase Auth ID Token verificado por la API y determina el alcance funcional de cada operación.
- La identidad del servicio permite que Firebase Admin acceda al proyecto desde el proceso de backend.

La identidad del servicio nunca sustituye la autorización del usuario. Aunque sus permisos técnicos permitan acceder a varios documentos, cada repositorio limita la consulta al `uid` obtenido del principal autenticado y a los recursos necesarios para la capacidad ejecutada.

## Credenciales predeterminadas de aplicación

Firebase Admin utiliza Application Default Credentials (ADC) para descubrir la identidad disponible en el entorno. El código no contiene rutas a credenciales, claves privadas ni secretos de cuentas de servicio.

El origen de ADC depende del entorno de ejecución:

| Entorno | Origen de la identidad | Gestión |
| --- | --- | --- |
| Desarrollo local | Credenciales de usuario generadas mediante `gcloud auth application-default login` | Se almacenan fuera del repositorio y no se copian al proyecto |
| Entorno desplegado | Identidad gestionada asociada al servicio de ejecución | La plataforma entrega credenciales temporales sin distribuir archivos de claves |

La identidad gestionada evita incorporar claves persistentes al contenedor, a variables de entorno o al repositorio. El entorno de ejecución renueva las credenciales temporales y la API las obtiene mediante ADC. La selección concreta del servicio de ejecución permanece abierta; este contrato no presupone Cloud Run, GKE ni otra plataforma específica.

## Configuración de la conexión

La composición de Firebase mantiene explícitos los parámetros no secretos del proyecto:

- Identificador del proyecto Firebase autorizado.
- Identificador de la base de datos de Firestore.
- Timeout de las operaciones de lectura.

La configuración tipada utiliza `DAPPYDOGS_FIRESTORE_PROJECT_ID`, `DAPPYDOGS_FIRESTORE_DATABASE_ID` y `DAPPYDOGS_FIRESTORE_TIMEOUT_SECONDS`. ADC aporta la identidad, pero no actúa como fuente implícita para elegir el proyecto ni la base de datos. Si el proyecto no está configurado, el ejecutable no inicializa el cliente ni registra las tools de actividad. Los secretos del proveedor del modelo u otros servicios no forman parte de esta conexión.

## Frontera de composición

La frontera de composición del proceso es el único punto autorizado para inicializar Firebase Admin, construir el cliente de Firestore e inyectarlo en adaptadores de infraestructura de solo lectura. Los casos de uso, el dominio y el modelo de lenguaje reciben contratos internos y nunca reciben el SDK, credenciales ni rutas físicas de Firebase.

```mermaid
%%{init: {"flowchart": {"curve": "stepAfter"}}}%%
flowchart TB
    ENV["Entorno de ejecución"]
    ADC["Application Default Credentials"]
    COMPOSITION["Composición de Firebase Admin"]
    FIRESTORE["Cliente de Cloud Firestore"]
    REPOSITORY["Repositorio autorizado de solo lectura"]
    USE_CASE["Caso de uso"]
    DOMAIN["Modelo canónico"]

    ENV --> ADC
    ADC --> COMPOSITION
    COMPOSITION --> FIRESTORE
    FIRESTORE --> REPOSITORY
    REPOSITORY --> USE_CASE
    USE_CASE --> DOMAIN
```

## Acceso de solo lectura a datos existentes

Los datos existentes de `Users` y `Routes` se consumen mediante adaptadores de solo lectura. La normalización transforma documentos heredados en modelos canónicos dentro de la memoria del proceso; no corrige, migra ni reescribe Firestore.

Las consultas aplican las siguientes restricciones:

- El usuario se deriva del principal autenticado, no del mensaje ni de argumentos generados por el modelo.
- Solo se proyectan los campos requeridos por la capacidad.
- Las consultas están acotadas mediante filtros, paginación, límites y timeout.
- Los errores del SDK se traducen a errores internos saneados.
- Los logs no contienen tokens, identificadores de documentos, rutas, ubicaciones ni valores personales.
- Las pruebas ordinarias y el flujo de integración continua utilizan dobles o fixtures y no dependen de Firebase real.

El modelo de lenguaje no accede a Firestore. Solo puede solicitar una capacidad cerrada; la aplicación autoriza la operación, ejecuta el repositorio y devuelve un resultado estructurado y minimizado.

## Permisos de la identidad del servicio

La identidad del servicio aplica el principio de mínimo privilegio. Para las capacidades de consulta sobre datos existentes, el permiso esperado es de lectura de Datastore o Firestore. La presencia accidental de permisos más amplios no autoriza escrituras desde esta API.

Las escrituras nuevas de salud y cuidados pertenecen a contratos separados, con propuestas pendientes, confirmación explícita, idempotencia y permisos específicos. No se habilitan como consecuencia de configurar la lectura de `Users` o `Routes`.

## Estado operativo

El repositorio contiene la verificación de Firebase Auth y App Check, los puertos de aplicación y los adaptadores de lectura para perfiles y paseos. También se ha comprobado que el repositorio de paseos puede ejecutar una consulta real, paginada y acotada mediante ADC sin modificar la base de datos.

La aplicación ejecutable inicializa el cliente de Firestore mediante ADC únicamente cuando recibe un proyecto y una base de datos explícitos. En ese caso inyecta el cliente en `FirestoreRouteRepository`, registra las tools de actividad y conserva el perfil sobre la fuente configurada para desarrollo. Sin configuración de Firestore, el chat continúa funcionando sin acceso a paseos. Esta composición no concede capacidades de escritura: el único adaptador conectado para `Routes` expone operaciones de lectura filtradas, proyectadas, paginadas y acotadas.

## Evidencia y validación

La validación automatizada cubre el aislamiento por principal, la proyección mínima, la paginación, los cursores, las variantes de datos, los límites defensivos y los fallos del proveedor. Las pruebas no utilizan credenciales ni documentos reales.

La comprobación real se limita a lecturas expresamente autorizadas, con proyección, límite y timeout. No se realizan escrituras, cambios de reglas, creación de índices ni modificaciones de configuración remota durante estas verificaciones.
