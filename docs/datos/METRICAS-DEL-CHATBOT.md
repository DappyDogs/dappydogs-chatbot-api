# Métricas del chatbot

El backend registra métricas de los turnos del chatbot. No lee conversaciones ni registros de salud para calcularlas. No genera indicadores entre cuentas ni implementa el panel visual.

## Datos y fórmulas

| Métrica por cuenta y día UTC | Definición |
|---|---|
| Turnos y resultado | Un evento por ejecución del orquestador. Se distinguen turnos completados, fuera de alcance, rechazados por seguridad, rechazados por cuota y fallidos. Una llamada adicional al modelo no cuenta como otro turno. |
| Capacidades | Un turno puede contar una vez en cada familia ejecutada: perfil, actividad, salud o aclaración. Las categorías no son excluyentes. |
| Tokens de entrada y salida | Suma de las cantidades reportadas por el modelo, separadas por dirección. Los totales son parcializados si falta el consumo de alguna llamada. Un turno sin llamadas tiene consumo cero conocido. |
| Tokens medios por turno | Dividir los tokens de turnos completos en esa dirección por el número de esos turnos. Si el denominador es cero, la media no está disponible. |
| Turnos medios al día | Dividir los turnos del periodo por el número de días naturales del periodo, incluidos los días sin actividad. Solo se puede interpretar como ausencia de actividad cuando se sabe que hubo cobertura de recogida y agregación. |
| Escrituras de salud confirmadas | Cuenta las confirmaciones que guardaron un registro desde la conversación; no cuenta las repeticiones idempotentes. |

`chatbotTelemetryEvents` conserva eventos con versión, identificador técnico, cuenta seudonimizada y fecha de expiración. `chatbotMetricsDaily` conserva un documento por cuenta y día. El reproceso reemplaza los resúmenes para las cuentas con eventos del día, en vez de incrementar sus contadores. Debe ejecutarse con un único escritor por día y antes de que caduquen sus eventos; puede repetirse para incluir eventos tardíos.

El resumen incluye `usage_by_model`: llamadas, tokens reportados de entrada y salida y número de turnos con consumo completo por cada pareja de proveedor y modelo. La identidad procede de la configuración del adaptador, no del usuario ni de la respuesta generada. Los turnos sin llamadas no se atribuyen a ningún modelo. Los eventos anteriores sin identidad siguen contribuyendo a los totales generales, pero no al desglose.

## Acceso y operación

La lectura `POST /v1/metrics/daily/query` se registra solo si la aplicación recibe el almacén y una lista explícita de operadores. Requiere Firebase Auth y App Check. Acepta un seudónimo y un periodo de hasta 31 días, con inicio incluido y fin excluido. Devuelve únicamente resúmenes existentes, sin eventos, identificadores ni contenido. No devuelve filas sintéticas para días sin resumen.

La recogida está deshabilitada por defecto. El indicador `--emulator-metrics` del chat solo se admite con el proyecto de demostración y el emulador local en `127.0.0.1:8180`. Requiere `CHATBOT_METRICS_KEY` de al menos 32 bytes. La cola de entrega está acotada; si se llena o el almacén no responde, se registra el fallo técnico sin interrumpir el chat. Por ello, estos contadores no son un registro de facturación ni una auditoría exhaustiva.

La caducidad registrada no borra documentos por sí sola. Antes de activar la recogida fuera del emulador deben configurarse la retención efectiva de eventos y resúmenes, el bloqueo de acceso directo desde clientes, la clave de seudonimización y el proceso periódico de agregación. Una cuenta seudonimizada no es una cuenta anónima. No se debe registrar la clave ni usar datos reales en pruebas de emulación.
