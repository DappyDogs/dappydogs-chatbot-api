# Documentación técnica

La documentación se organiza por responsabilidad. Cada documento distingue las capacidades implementadas de las decisiones o integraciones todavía abiertas.

## Arquitectura

- [Arquitectura del chatbot](arquitectura/CHATBOT-ARCHITECTURE.md): visión del producto, límites y flujo general.
- [Orquestación del modelo y registro de herramientas](arquitectura/ORQUESTACION-DE-MODELO.md): integración neutral al proveedor y ejecución controlada de capacidades.

## Seguridad

- [Autenticación y verificación de la aplicación](seguridad/AUTHENTICATION.md): Firebase Auth, App Check y principal autenticado.
- [Seguridad veterinaria y límites de uso](seguridad/SEGURIDAD-VETERINARIA-Y-LIMITES.md): restricciones clínicas, cuota y telemetría saneada.

## Capacidades

- [Catálogo general de consultas conversacionales](capacidades/CATALOGO-DE-CONSULTAS.md): intenciones disponibles y planificadas.
- [Capacidad conversacional de perfil](capacidades/CAPACIDAD-DE-PERFIL.md): consultas de mascotas y perfil con respuestas fundamentadas.
- [Capacidad de actividad y estadísticas de paseos](capacidades/CAPACIDAD-DE-ACTIVIDAD.md): cálculos disponibles y catálogo conversacional planificado.
- [Capacidad de salud y cuidados](capacidades/CAPACIDAD-DE-SALUD.md): consultas por mascota y preparación de propuestas de alta.

## Datos

- [Base de datos de Firestore](datos/FIRESTORE-DATABASE.md): inventario, calidad, alcance y decisiones de compatibilidad.
- [Acceso al perfil de usuario](datos/USER-PROFILE.md): contrato canónico y normalización de `Users`.
- [Acceso a actividad y paseos](datos/ACTIVIDAD-Y-PASEOS.md): contrato canónico, paginación, normalización de `Routes` y estadísticas deterministas.
- [Registros de salud y cuidados](datos/REGISTROS-DE-SALUD.md): esquema versionado, tipos temporales, índices, reglas y evolución de `healthRecords`.
- [Métricas del chatbot](datos/METRICAS-DEL-CHATBOT.md): recogida por turno, consumo de tokens, resúmenes diarios y acceso operativo.

## Infraestructura

- [API conversacional v1](infraestructura/API-CONVERSACIONAL.md): guía para integrar las apps, con autenticación, ejemplos, propuestas de salud y errores.
- [Frontera HTTP, errores y observabilidad](infraestructura/HTTP-BOUNDARY.md): transporte, errores, límites y logs.
- [Identidad de servicio y acceso a Firebase](infraestructura/IDENTIDAD-Y-ACCESO-A-FIREBASE.md): ADC, identidad gestionada y composición de Firebase.
