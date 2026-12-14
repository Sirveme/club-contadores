# Cobro automático del Club con PagoOK (diagnóstico, qué está hecho y qué falta aprobar)

Estado: **el lado del Club está construido y probado en local contra un PagoOK simulado** (`app/pagook.py`, `app/pagos.py`,
`sql/alter_v22_pagook.sql`, `tests/test_pagook.py`). **Nada de PagoOK ni de Facturalo se ha tocado** (parada obligatoria).

## 1. Diagnóstico de PagoOK (leído del código de `C:\pagook`, sin cambiar nada)

API pública v1 (`app/api/publica_v1.py`), autenticada con `X-API-Key`:

| Endpoint | Qué hace |
|---|---|
| `GET /api/v1/pagos?monto=&desde=&hasta=&limit=&offset=` | Pagos de la **empresa de la llave**: ingresos, no dudosos, no de prueba, no reclamados por otra cuenta. Devuelve `id`, `nombre`, `monto`, `hora`, `banco` (`yape`/`plin`/banco). |
| `POST /api/v1/pagos/{id}/reclamar` | Reclamo atómico: `200` si lo gana (o si **la misma cuenta lo repite**), `409` si lo tiene otra cuenta, `404` si no existe. |

Hallazgos que condicionan el diseño:

1. **El reclamo es idempotente para la misma cuenta.** Si el Club (llave A) reclama dos veces el mismo pago, PagoOK responde `200` las dos.
   Por eso la regla «un pago, una sola activación» **no puede apoyarse solo en PagoOK**: el Club reserva el id con un **índice único**
   (`club_pago_solicitud.pagook_pago_id` y `club_suscripcion.pagook_pago_id`) *antes* de reclamar.
2. **La llave del Club debe ser propia** (una `CuentaApi` distinta de la de alerta.pe). Si comparten llave, un pago que alerta.pe ya reclamó
   le parecería «reclamado por mí» al Club. Crearla es una escritura en producción de PagoOK → **parada (a)**.
3. **El pago llega a la empresa a la que está vinculado el celular.** La llave de la empresa «perusistemas» solo ve pagos de celulares
   vinculados a «perusistemas». Hoy tu celular está vinculado a «duilio»: el Club **no vería nada** hasta vincularlo (sección 3).
4. **Horas:** `hora` es UTC **sin zona** (`2026-12-10T14:03:21`) y es la **hora real del pago según el celular**, no la de llegada al servidor:
   PagoOK guarda en `pago_detectado.recibido_en` el `timestamp_celular` del aviso cuando es razonable (no adelantado más de 2 minutos ni más
   viejo que 6 horas respecto de la llegada); si no lo es, guarda la hora del servidor (`app/api/notificaciones.py`, `recibido_en_para`).
   `desde`/`hasta` filtran por **esa misma hora**. El Club pide `desde`/`hasta` en UTC sin zona y lee `hora` como UTC: ya usa la hora real.
5. **Nombre:** `nombre` es el texto del aviso (Yape: «Duilio Restuccia»; Plin: «Duilio César Restuccia Eslava»). El emparejamiento es tolerante
   (sin tildes ni mayúsculas, orden indistinto, iniciales y truncados, partículas «de/del/la» ignoradas) y exige al menos dos palabras.
6. **Límite:** 120 solicitudes por minuto por llave. El Club hace 1 al pulsar «Ya pagué» y, si el pago no aparece, 1 cada 6 s mientras dura
   la espera (10 por minuto por socio que espera): alcanza para 12 socios esperando a la vez. Pasado el límite PagoOK responde `429`; el Club lo
   trata como «todavía no» y la pantalla sigue preguntando.
7. **Latencia real del aviso** (tu `registro-Ocurrencias-pagoOK.txt` y lo que confirma PagoOK): la mayoría llega en segundos; el Xiaomi puede
   entregar un pago 1 a 2 minutos tarde, y con el celular apagado o dormido, mucho más. **Hasta 3 minutos de demora lo cubre la espera**
   (sección 2); un pago que llega después va a la cola manual. Es el caso borde normal, no un error.
8. **No hay código de operación.** Un pago se identifica por nombre del pagador, monto exacto y hora. Yape puede enmascarar el apellido
   («Maria Tor*»); Plin trae el nombre completo.

## 2. Lo que hace el Club al pulsar «Ya pagué» (implementado)

1. El servidor valida plan, billetera y titular, y **calcula él mismo el monto** (con el precio congelado que corresponda); ignora el que mande el navegador.
2. **Guarda el aviso** (`club_pago_solicitud`, pendiente, con sus complementos). Su hora (`creado_en`) es el **primer «Ya pagué»**: de ahí se cuenta todo.
3. Pide a PagoOK los pagos de **ese monto exacto** cuya **hora real** (la del celular) esté en la ventana del aviso:
   desde 120 s antes del primer «Ya pagué» (`PAGOOK_VENTANA_SEG`) hasta el final de la espera, con 60 s de holgura a cada lado por relojes
   distintos (`PAGOOK_DESFASE_SEG`). La ventana **no** depende de cuándo llegó el pago al servidor ni de en qué intento se lo encuentra.
4. Filtra: monto exacto, dentro de la ventana, billetera Yape/Plin, **nombre emparejado**, y descarta los pagos que el Club ya usó en otro aviso o periodo.
5. **Una** coincidencia → liga el id al aviso (un aviso, un pago; índice único: un pago, un aviso) → reclama en PagoOK → activa el plan
   (`origen = 'automatico'`, `nota = 'Cobro automático con PagoOK'`) → cierra el aviso (`via = 'pagook'`). El socio pasa a «Mi plan» con la bienvenida.
6. **Si el pago todavía no aparece** (o hay dos o más, o PagoOK no responde, o el reclamo da `409`): la pantalla muestra **«Estamos confirmando tu pago…»**
   y vuelve a preguntar cada 6 s (`POST /api/club/pago/estado`, un intento por pregunta) durante **3 minutos** (`PAGOOK_CONFIRMA_SEG`, 180).
   En ese rato el aviso **no** aparece en «Pagos por verificar».
7. **Pasados los 3 minutos** (o sin llave / con `CLUB_PAGOOK_ABIERTO=0`): el aviso queda en la **cola manual**, como siempre. Si el pago ya se reclamó
   pero falló la activación, el aviso queda pendiente **con el id del pago** y el panel lo avisa.
8. **Volver a pulsar «Ya pagué» no duplica nada:** durante la espera se suma a la misma búsqueda (mismo aviso); justo después de activado responde
   «activado» sin crear otro aviso; en la cola manual responde «Ya tenemos un aviso tuyo en verificación». Un pago ya usado por otra persona
   (aunque PagoOK diga `200`) **no** activa a nadie más: la base lo impide.

Variables en Railway (servicio del Club): `PAGOOK_API_KEY` (obligatoria; si falta, todo va a la cola manual), `PAGOOK_BASE_URL` (por defecto `https://pagook.pro/api/v1`),
`PAGOOK_VENTANA_SEG` (120), `PAGOOK_CONFIRMA_SEG` (180; `0` = sin espera: una sola búsqueda y a la cola), `PAGOOK_DESFASE_SEG` (60), `PAGOOK_TIMEOUT` (8),
`CLUB_PAGOOK_ABIERTO` (1; `0` = todo a la cola manual). **Ninguna de las nuevas es obligatoria.** `PAGOOK_REINTENTOS` y `PAGOOK_ESPERA_SEG` ya no tienen efecto
(los reintentos los hace la pantalla de espera).

Montos de prueba: el Club solo le pregunta a PagoOK por el **monto del aviso** (el de un plan, o plan + complementos, calculado por el servidor). Con los precios
de hoy el menor es S/ 5: un pago de S/ 1.06 a S/ 1.20 no coincide con nada y no activa nada.

## 3. Cómo vincular tu celular a «perusistemas» (según el código; verifica los textos en tu pantalla)

El código de la app 1.6+ exige un **código de vinculación del panel** (el registro sin código ya no existe para esas versiones).

1. Entra al panel de PagoOK (`pagook.pro/panel`) con un usuario con permiso **administrar** de la empresa **PERU SISTEMAS PRO EIRL** (`/panel/elegir-empresa` → elige esa empresa, no «duilio»).
2. **Dispositivos → Vincular celular** (genera `POST /api/v1/panel/dispositivos/codigo`): muestra un **código de 6 caracteres, válido 10 minutos y de un solo uso** (y un QR `pagook://vincular?c=…`).
3. En el celular, abre PagoOK → **Vincular** → escribe el código (o escanea el QR) y acepta el consentimiento. Se crea un dispositivo **nuevo** en «perusistemas» con su propio token.
4. En el panel de **«duilio»**, desactiva o archiva el dispositivo viejo de ese mismo celular (para no recibir dos copias de cada aviso).
5. Confirma que el celular quedó en verde (heartbeat reciente) en Dispositivos de «perusistemas».

**Prueba de S/ 1 antes y después** (con otro celular que pague a 967 317 946):
- *Antes de vincular:* paga S/ 1. Debe aparecer en el panel de **«duilio»** y **no** en el de «perusistemas». Con la llave del Club, `GET /api/v1/pagos?monto=1.00` debe devolver `count: 0`.
- *Después de vincular:* paga otro S/ 1. Debe aparecer en el panel de **«perusistemas»**; `GET /api/v1/pagos?monto=1.00` con la llave del Club debe listarlo con el nombre del pagador; y **no** en «duilio».
- Anota la hora de pago y la hora en que aparece: es tu latencia real.
  Esos S/ 1 no activan nada en el Club: son solo para validar el canal.

## 4. Lo que necesita tu OK antes de hacerse (parada a)

**PagoOK (producción):**
1. Crear una `CuentaApi` nueva «Club de Contadores» ligada a la empresa «perusistemas» y entregarte su llave **una sola vez** (se guarda solo el hash). Esa llave va a `PAGOOK_API_KEY` en Railway.
2. Vincular tu celular a «perusistemas» (sección 3).
3. Ningún cambio de código en PagoOK: la API actual alcanza.

**Facturalo (producción)** — *no implementado*: emitir el comprobante del pago.
- Disparador: justo después de activar (`origen = 'automatico'` o desde el panel), con `club_suscripcion.id` como referencia; el número queda en `club_suscripcion.comprobante` (la columna ya existe).
- Datos: monto, fecha, medio, `pagook_pago_id`, DNI o RUC del socio (boleta o factura según lo que elija; hoy el Club no pregunta eso).
- Hace falta que decidas: ¿boleta con DNI para todos, o factura si el socio da RUC? ¿serie? ¿qué pasa si Facturalo falla (el plan se activa igual y el comprobante queda pendiente de reintento)?

## 5. Avisos tardíos: qué cubre la espera y qué no

Implementado (deploy-planes-22): la espera de 3 minutos de la sección 2, con la ventana medida desde el primer «Ya pagué» y la hora real del pago.
Cubre el pago que el celular entrega 1 a 2 minutos tarde, mientras el socio tenga la pantalla abierta (si la cierra y vuelve dentro de los 3 minutos, la espera sigue).

No implementado: seguir buscando **después** de los 3 minutos o con la pantalla cerrada (un proceso del servidor que revise los avisos pendientes).
Esos casos van a la cola manual. Si se quiere, se aplica la misma regla (monto exacto, nombre, un solo pago, misma ventana); solo amplía el tiempo.
