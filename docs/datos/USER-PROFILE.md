# Acceso al perfil de usuario

## Propósito

Este documento describe el contrato con el que la API accede al perfil del perro asociado al usuario autenticado.

La API selecciona exclusivamente la información necesaria para las funcionalidades de perfil y la proyecta sobre un modelo de producto reducido. La estructura interna de la fuente de datos no se expone al modelo conversacional ni a los clientes de la API.

## Autoridad e identidad

El repositorio recibe un `AuthenticatedPrincipal` producido por Firebase Auth y App Check. La ruta de lectura se deriva exclusivamente de `principal.uid`:

```text
Users/{principal.uid}
```

El repositorio no acepta un identificador de usuario procedente del cuerpo HTTP, del modelo de lenguaje ni de los argumentos de una herramienta. El campo `userId` de la fuente se utiliza únicamente como señal de compatibilidad: una ausencia o discrepancia genera un diagnóstico saneado, pero no cambia la identidad efectiva.

## Modelo canónico

El modelo `DogProfile` contiene exclusivamente:

- Nombre del perro.
- Fecha o año de nacimiento y su precisión.
- Raza.
- Sexo.
- Sociabilidad.
- Energía.
- Diagnósticos de compatibilidad expresados mediante categorías cerradas.

El directorio de mascotas representa una colección `0..N` asociada al principal autenticado. Cada entrada contiene una referencia interna estable y el nombre cuando está disponible. La consulta de cantidad se calcula a partir de esa colección, no mediante una estimación del modelo.

Las consultas de atributos pueden incluir un nombre de mascota. La fuente debe resolverlo únicamente dentro del directorio del principal autenticado y devolver un resultado ausente si no existe. Nunca utiliza un `uid` proporcionado por el modelo ni amplía la búsqueda a mascotas de otras cuentas.

La estructura actual contiene un único perro embebido en `Users/{uid}` y, por tanto, su adaptador solo puede aportar cero o una entrada. Esto no limita el contrato de producto `0..N`. Una consulta Firestore para múltiples mascotas requiere una fuente, una relación de propiedad y unas reglas de acceso previamente definidas y verificadas.

No contiene identificadores, correo electrónico, nombre del propietario, imágenes, tokens de dispositivo, coordenadas, estado premium, amistades ni estado del paseo. Estos campos tampoco aparecen en los fixtures ni en los logs del adaptador.

La fuente heredada puede contener `userCreationTime`, que representa la creación de la cuenta de usuario. No existe un campo contrastado de creación de la mascota, por lo que el producto no utiliza ese valor para responder cuándo se añadió o registró un perro.

## Estados de los datos de origen

El contrato bruto diferencia para cada campo relevante:

- Campo ausente.
- Valor `null`.
- Cadena vacía.
- Valor presente.
- Valor presente con tipo o formato inválido.

La fuente actual presenta siete firmas estructurales distintas cuando se consideran únicamente los campos relevantes para perfil. Todas están representadas mediante fixtures sintéticos y anonimizados. Los valores personales reales no forman parte del repositorio.

## Fechas de nacimiento

`dogDate` se interpreta mediante reglas deterministas:

- Cuatro dígitos numéricos representan únicamente un año y conservan precisión anual.
- Nueve o diez dígitos numéricos representan segundos desde época Unix y producen una fecha civil UTC.
- El resultado debe estar entre la fecha actual y el límite conservador de treinta años configurado para los datos de origen.
- Cadenas como `"null"`, longitudes desconocidas, fechas futuras o valores fuera de rango permanecen sin normalizar.

La adaptación no inventa mes, día ni zona horaria cuando el origen no los proporciona.

## Catálogos numéricos

Raza, sexo, sociabilidad y energía se almacenan como enteros. Las etiquetas deben proceder de catálogos contrastados con las aplicaciones iOS y Android y se inyectan mediante `ProfileCatalogs`.

El chat usa las tablas en español contrastadas con iOS y Android, versionadas en el código en `normalization/profile_catalogs.py`. Un código conocido devuelve su etiqueta. El código 0 de raza es «Otra raza» y no equivale a un valor ausente; un sexo ausente o desconocido nunca se interpreta como «Macho». La integración conversacional se describe en [Capacidad conversacional de perfil](../capacidades/CAPACIDAD-DE-PERFIL.md).

Para códigos enteros fuera del catálogo:

- El código numérico se conserva dentro del contrato de compatibilidad.
- La etiqueta permanece ausente.
- El estado del catálogo es `unknown`.
- Se genera el diagnóstico `unknown_catalog_value`.
- El modelo de lenguaje no debe inferir una etiqueta.

Los catálogos se copian y congelan al configurar el normalizador para impedir cambios accidentales durante la ejecución.

### Raza (`dogBreed`)

| Código | Raza | Código | Raza |
|---:|---|---:|---|
| 0 | Otra raza | 40 | Setter Irlandés |
| 1 | Mestizo | 41 | Jack Russell Terrier |
| 2 | Akita | 42 | Kelpie |
| 3 | Cocker Americano | 43 | King Charles Spaniel |
| 4 | Galgo Afgano | 44 | Komondor |
| 5 | Bulldog Americano | 45 | Labradoodle |
| 6 | American Bully | 46 | Labrador |
| 7 | Pastor Australiano | 47 | Perro de Agua |
| 8 | Basset Hound | 48 | Leonberger |
| 9 | Beagle | 49 | Lhasa Apso |
| 10 | Collie Barbudo | 50 | Salchicha Pelo Largo |
| 11 | Pastor Belga | 51 | Manchester Terrier |
| 12 | Bernese Montaña | 52 | Terranova |
| 13 | Viejo Pastor Inglés | 53 | Norfolk Terrier |
| 14 | Boerboel | 54 | Pastor Inglés |
| 15 | Border Collie | 55 | Terrier Inglés |
| 16 | Border Terrier | 56 | Pekinés |
| 17 | Borzoi | 57 | Pitbull |
| 18 | Boxer | 58 | Caniche |
| 19 | Braco | 59 | Pastor Polaco |
| 20 | Bulldog Inglés | 60 | Pomerania |
| 21 | Bull Terrier | 61 | Pomsky |
| 22 | Mastín Italiano | 62 | Pastor Portugués |
| 23 | Perro Leopardo | 63 | Presa Canario |
| 24 | Chihuahua | 64 | Pug |
| 25 | Chow Chow | 65 | Rat Terrier |
| 26 | Crestado Chino | 66 | Rottweiler |
| 27 | Cocker Inglés | 67 | Perro Lobo |
| 28 | Dálmata | 68 | Schnauzer |
| 29 | Dóberman | 69 | Shiba Inu |
| 30 | Mastín Inglés | 70 | Shih Tzu |
| 31 | Pointer Inglés | 71 | Samoyedo |
| 32 | Toy Spaniel Inglés | 72 | Husky Siberiano |
| 33 | Bulldog Francés | 73 | Staffy |
| 34 | Poodle Francés | 74 | Salchicha |
| 35 | Pastor Alemán | 75 | Terrier |
| 36 | Golden Retriever | 76 | Mastín Tibetano |
| 37 | Goldendoodle | 77 | Xoloitzcuintle |
| 38 | Gran Danés | 78 | Yorkshire Terrier |
| 39 | Galgo |  |  |

### Sexo, sociabilidad y energía

| Código | Sexo (`dogGender`) | Sociabilidad (`dogSociability`) | Energía (`dogEnergy`) |
|---:|---|---|---|
| 0 | Sin correspondencia | Sin definir | Sin definir |
| 1 | Macho | Muy sociable | Tranquilo |
| 2 | Hembra | Sociable (solo con machos) | Intenso |
| 3 | Sin correspondencia | Sociable (solo con hembras) | Juguetón |
| 4 | Sin correspondencia | Poco sociable | Deportista |
| 5 | Sin correspondencia | Nada sociable | Explosivo |

«Sin correspondencia» indica que el chatbot no asigna una etiqueta a ese código. Las etiquetas de energía son cualitativas: sus códigos no representan una escala estricta. Para sociabilidad se respeta el significado del código numérico (2: solo con machos; 3: solo con hembras), independientemente de los nombres internos de las claves de traducción.

Estas tablas documentan las etiquetas en español que usa el chatbot. Las traducciones de las aplicaciones no se incluyen en el catálogo del backend.

## Fuentes de datos

### Firestore

`FirestoreDogProfileRepository` lee exclusivamente `Users/{uid}` y traduce los fallos del SDK a un error de fuente saneado. La interfaz utiliza protocolos propios para que el dominio y la normalización no dependan de tipos de Firebase.

### Fixture de desarrollo

`LocalSnapshotDogProfileRepository` permite validar el producto con fixtures JSON sintéticos y versionados. Comprueba que el identificador resuelva dentro del directorio configurado, rechaza contratos malformados y nunca escribe en la fuente.

Esta fuente se utiliza en desarrollo y pruebas deterministas sin depender de Firebase. El contrato de aplicación se mantiene estable al inyectar el repositorio Firestore.

## Diagnósticos y privacidad

Los diagnósticos se limitan a pares de categorías como:

- Campo e incidencia.
- Ausente, nulo, vacío, inválido o incoherente.
- Código de catálogo desconocido.

No incorporan identificadores, valores originales ni contenido personal. Los errores de proveedor tampoco exponen el detalle interno del SDK.

## Evidencia automatizada

Las pruebas verifican:

- Aislamiento de la lectura mediante la identidad autenticada.
- Rechazo de recorridos de ruta en el adaptador de snapshot.
- Contratos ausentes o JSON malformado.
- Equivalencia entre documentos sintéticos representativos de iOS y Android.
- Las siete firmas estructurales relevantes observadas en los 898 documentos.
- Fechas de cuatro, nueve y diez dígitos y formatos inválidos.
- Catálogos conocidos, desconocidos e inmutables.
- Exclusión de correo, token, localización, suscripción y relaciones.
- Saneamiento de fallos de Firestore.

## Dependencias pendientes

Para cerrar la integración funcional todavía es necesario:

1. Identificar la fuente real de múltiples mascotas y su relación con el usuario autenticado.
2. Implementar el adaptador Firestore del directorio `0..N` sin exponer identificadores de usuario al modelo.
3. Inicializar el cliente real de Firestore en el runtime finalmente elegido.
5. Ejecutar la prueba de integración autenticada contra un entorno aislado cuando esté disponible.

