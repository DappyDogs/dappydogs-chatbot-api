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

`chatbotTelemetryEvents` conserva eventos con versión, identificador técnico y cuenta seudonimizada. `chatbotMetricsDaily` conserva un documento por cuenta y día. El servicio no asigna caducidad automática a los eventos ni a los resúmenes: el historial se conserva desde que se activa la recogida. El reproceso reemplaza los resúmenes para las cuentas con eventos del día, en vez de incrementar sus contadores. Debe ejecutarse con un único escritor por día y puede repetirse para incluir eventos tardíos.

El resumen incluye `usage_by_model`: llamadas, tokens reportados de entrada y salida y número de turnos con consumo completo por cada pareja de proveedor y modelo. La identidad procede de la configuración del adaptador, no del usuario ni de la respuesta generada. Los turnos sin llamadas no se atribuyen a ningún modelo. Los eventos anteriores sin identidad siguen contribuyendo a los totales generales, pero no al desglose.

## Acceso y operación

La lectura `POST /v1/metrics/daily/query` se registra solo si la aplicación recibe el almacén, la clave de seudonimización y una lista explícita de operadores. Requiere Firebase Auth y App Check. El operador envía el UID de la cuenta consultada en `user_id`, dentro del cuerpo, y un periodo de hasta 31 días con inicio incluido y fin excluido. El servidor comprueba primero los permisos del operador y deriva internamente el seudónimo que utiliza Firestore. No se guarda el UID en claro en las colecciones de métricas, no se registra el cuerpo de la consulta y no se devuelve el UID ni el seudónimo. No se generan filas sintéticas para días sin resumen.

`POST /v1/metrics/period/query` recibe el mismo cuerpo (`user_id`, `start`, `end`) y permite hasta 3.660 días. Devuelve un resumen del periodo, incluyendo `calendar_days` y `days_with_summary`, los totales y los denominadores. No se debe interpretar un día sin resumen como ausencia de actividad si no se ha verificado la cobertura. La vista global debe contar cuentas distintas en el periodo, no sumar recuentos diarios; tampoco debe promediar medias. Los dos endpoints se habilitan con la lista de identidades operativas en `DAPPYDOGS_API_METRICS_OPERATORS` (array JSON) y la misma `DAPPYDOGS_API_METRICS_KEY` utilizada al registrar los turnos.

La autenticación HTTP se observa en el log estructurado del servidor con `authentication_result`: `verified`, `missing`, `rejected` o `unavailable`. Este dato no incluye credenciales, UID ni tokens de modelo. Una petición rechazada antes del orquestador no se imputa a una cuenta ni genera un evento de turno en Firestore.

La recogida está deshabilitada por defecto. El indicador `--emulator-metrics` del chat solo se admite con el proyecto de demostración y el emulador local en `127.0.0.1:8180`. Requiere `CHATBOT_METRICS_KEY` de al menos 32 bytes. La cola de entrega está acotada; si se llena o el almacén no responde, se registra el fallo técnico sin interrumpir el chat. Por ello, estos contadores no son un registro de facturación ni una auditoría exhaustiva.

El proceso de agregación puede ejecutarse con `python -m dappydogs_chatbot_api.aggregate_metrics --project demo-dappydogs --day AAAA-MM-DD` dentro del emulador local. En la nube requiere autorización explícita y un programador externo; el arranque de la API no programa el trabajo. Antes de activar la recogida real se debe verificar el bloqueo del acceso directo de las apps y configurar la clave estable de seudonimización. Una cuenta seudonimizada no es una cuenta anónima. No registrar la clave ni usar datos reales en pruebas de emulación.

Firebase Analytics no escribe automáticamente en estas colecciones. Las apps producen los eventos exclusivos de interfaz; una integración separada deberá leer y combinar sus agregados sin duplicar los turnos del servidor. Esa importación no está habilitada.
