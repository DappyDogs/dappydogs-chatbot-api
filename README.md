<img src="images/dappydogs_logo.jpeg" align="right" width="160" alt="Logo de Dappy Dogs">

# API del chatbot de IA de Dappy Dogs

![Python](https://img.shields.io/badge/Python-3.14-blue.svg)
![Versión](https://img.shields.io/badge/Versión-0.1.0-informational)
![Tarea](https://img.shields.io/badge/Tarea-Chatbot%20de%20IA-ED4D6C)
![Última actualización](https://img.shields.io/badge/Actualización-nov%202026-brightgreen)

*Acceso conversacional al perfil, la actividad y los datos de cuidados de Dappy Dogs.*

Este repositorio contiene la API de backend y la capa de orquestación de IA del chatbot integrado en la aplicación móvil de Dappy Dogs. El servicio proporciona acceso controlado mediante lenguaje natural a perfiles de perros, paseos, estadísticas de actividad y registros de cuidados introducidos por sus responsables, preservando las fronteras de autenticación y aislamiento de datos.

## Contenido

- [Alcance](#alcance)
- [Principios fundamentales](#principios-fundamentales)
- [Arquitectura](#arquitectura)
- [Documentación](#documentación)
- [Desarrollo](#desarrollo)
- [Estado](#estado)
- [Licencia](#licencia)

## Alcance

El alcance inicial del producto incluye:

- Consultas sobre perfiles de perros, paseos y actividad registrada.
- Totales, promedios y comparaciones básicas de actividad calculados de forma determinista.
- Creación confirmada y consulta de registros de vacunación, desparasitación, medicación y citas.
- Instrumentación básica del uso del chatbot.

Quedan fuera del alcance inicial los diagnósticos veterinarios, las recomendaciones de tratamiento, el entrenamiento de modelos propietarios, la integración con dispositivos inteligentes, la extracción documental, la monitorización en tiempo real, las funcionalidades sociales, las notificaciones proactivas y la analítica avanzada.

## Principios fundamentales

- La identidad autenticada en el backend gobierna todo acceso a datos.
- Cada usuario solo puede acceder a sus propios perros autorizados y a los datos de su cuenta.
- El modelo de lenguaje nunca accede directamente a Firebase.
- Las acciones solicitadas por el modelo están incluidas en una lista permitida, tipadas, autorizadas y validadas por la aplicación.
- Los cambios en registros de cuidados requieren confirmación explícita del usuario antes de persistirse.
- Las estadísticas de actividad se calculan mediante código determinista de la aplicación.
- El chatbot no proporciona diagnósticos ni tratamientos veterinarios.
- Los logs y la telemetría excluyen secretos, conversaciones sin procesar y contenido sensible de los registros.

## Arquitectura

El servicio se plantea como una API modular en Python con fronteras explícitas entre el transporte HTTP, los casos de uso de aplicación, las políticas de dominio, la persistencia en Firebase, la autenticación, la telemetría y el proveedor del modelo de lenguaje.

```mermaid
%%{init: {"flowchart": {"curve": "stepAfter"}}}%%
flowchart TB
    APP["Aplicación móvil de Dappy Dogs"]
    API["API del chatbot"]
    AUTH["Autenticación"]
    CORE["Casos de uso y orquestación"]
    FB["Firebase / Cloud Firestore"]
    LLM["Proveedor del modelo de lenguaje"]
    METRICS["Métricas de uso"]

    APP -->|HTTPS autenticado| API
    API -->|Verificar identidad| AUTH
    AUTH -->|Principal verificado| CORE
    CORE -->|Datos autorizados| FB
    CORE -->|Contexto mínimo| LLM
    CORE -->|Eventos minimizados| METRICS
```

FastAPI proporciona la frontera HTTP inicial de la aplicación. Los contratos de verificación de Firebase Auth y App Check están implementados. El ejecutable conversacional puede componer opcionalmente el acceso de solo lectura a `Routes` mediante ADC y configuración explícita de Firestore. OpenAI con `gpt-6-luna` es la selección técnica actual, sujeta a la validación final del cliente; el despliegue queda pendiente de su correspondiente tarea de implementación y verificación.

## Documentación

- [Índice de documentación técnica](docs/README.md)

## Desarrollo

La interfaz estándar de comandos de desarrollo es:

```bash
make install-dev
make format
make format-check
make lint
make types
make test
make check
make install-rules
make test-rules
make run
```

En Windows, los comandos utilizan `.venv/Scripts/python.exe`; en sistemas POSIX utilizan `.venv/bin/python`.
Las pruebas de reglas requieren Node.js y Java 21 y se ejecutan contra un proyecto ficticio del emulador, nunca contra Firestore real.

### Configuración del modelo

La configuración local utiliza OpenAI mediante la API Responses. Antes de ejecutar el chat, copia `.env.example` como `.env` si todavía no existe y completa únicamente la credencial local:

```dotenv
OPENAI_API_KEY=tu_clave_de_proyecto
```

La clave no debe incluirse en commits, documentación, capturas ni aplicaciones móviles. El modelo se configura mediante `DAPPYDOGS_MODEL_NAME`. OpenAI es el único proveedor ejecutable de esta versión, mientras que el núcleo conversacional conserva contratos neutrales para evitar acoplar las capacidades de producto al formato de su API.

## Estado

La versión `0.1.0` establece las fundaciones ejecutables del repositorio: paquete modular, configuración tipada, endpoints de salud, fronteras de verificación de Firebase Auth y App Check, una frontera HTTP observable y saneada, acceso defensivo de solo lectura al perfil y los paseos, estadísticas deterministas de actividad, tools conversacionales de perfil y actividad, orquestación neutral al proveedor, integración con OpenAI, seguridad veterinaria determinista, una cuota local configurable y comprobaciones automáticas de calidad. Todavía no se incluyen un endpoint funcional del chatbot, el contador distribuido para despliegue ni la integración desplegada con Firebase.

---

## Licencia

Este software ha sido desarrollado por **COLLYBRIX ACELERADORA, S.L.** por encargo de **DAPPY DOGS, S.L.**

Todos los derechos de propiedad intelectual e industrial sobre el código fuente, la documentación y los materiales asociados pertenecen exclusivamente a **DAPPY DOGS, S.L.**, de conformidad con los términos contractuales acordados por ambas partes.

El uso, la reproducción, la distribución o la modificación de este software, total o parcialmente, quedan estrictamente limitados a las operaciones internas de **DAPPY DOGS, S.L.**

Queda expresamente prohibida su cesión o puesta a disposición de terceros sin autorización previa y por escrito.

Copyright 2026 DAPPY DOGS, S.L.<br>
Desarrollado por **COLLYBRIX ACELERADORA, S.L.**
