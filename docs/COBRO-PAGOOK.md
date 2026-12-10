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
4. **Horas:** `hora` es UTC **sin zona** (`2026-12-10T14:03:21`) y es la hora del pago según el celular, no la de llegada del aviso.
   El Club pide `desde`/`hasta` en UTC sin zona y lee `hora` como UTC.
5. **Nombre:** `nombre` es el texto del aviso (Yape: «Duilio Restuccia»; Plin: «Duilio César Restuccia Eslava»). El emparejamiento es tolerante
   (sin tildes ni mayúsculas, orden indistinto, iniciales y truncados, partículas «de/del/la» ignoradas) y exige al menos dos palabras.
6. **Límite:** 120 solicitudes por minuto por llave. El Club hace ≤ 3 por «Ya pagué»: sobra.
7. **Latencia real del aviso** (tu `registro-Ocurrencias-pagoOK.txt`): de ~16 pagos de prueba, la mayoría llegó en segundos, pero varios tardaron
   2 min, 14 min, 30 min y hasta 41 min (celular apagado o con la pantalla apagada). **Un pago con aviso tardío no se ubica en la ventana de
   120 s y va a la cola manual.** Es el caso borde normal, no un error. Ver «Propuesta» al final.

## 2. Lo que hace el Club al pulsar «Ya pagué» (implementado)

1. El servidor valida plan, billetera y titular, y **calcula él mismo el monto** (con el precio congelado que corresponda); ignora el que mande el navegador.
2. Pide a PagoOK los pagos de **ese monto exacto** en la ventana (`PAGOOK_VENTANA_SEG`, 120 s) y reintenta hasta 3 veces con 3 s de espera (el aviso puede tardar unos segundos).
3. Filtra: monto exacto, dentro de la ventana, billetera Yape/Plin, **nombre emparejado**.
4. **Una** coincidencia → reserva el id (índice único) → reclama en PagoOK → activa el plan (`origen = 'automatico'`, `nota = 'Cobro automático con PagoOK'`)
   → cierra el aviso (`via = 'pagook'`). El socio entra directo a «Mi plan» con «¡Listo!».
5. **Cero o dos o más coincidencias**, PagoOK caído, sin llave, `409` al reclamar o cualquier error → el aviso queda **pendiente** en «Pagos por verificar» como siempre
   (y si se había reservado un pago, se libera). Si el pago ya se reclamó pero falló la activación, el aviso queda pendiente **con el id del pago** y el panel lo avisa.
6. Un pago ya usado por otra persona (aunque PagoOK diga `200`) **no** activa a nadie más: la base lo impide.

Variables en Railway (servicio del Club): `PAGOOK_API_KEY` (obligatoria; si falta, todo va a la cola manual), `PAGOOK_BASE_URL` (por defecto `https://pagook.pro/api/v1`),
`PAGOOK_VENTANA_SEG` (120), `PAGOOK_REINTENTOS` (3), `CLUB_PAGOOK_ABIERTO` (1; `0` = todo a la cola manual).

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

## 5. Propuesta (no implementada): re-chequeo de avisos tardíos

Si el aviso del banco llega después de los 120 s, el socio queda en la cola manual aunque pagó. Un proceso que cada minuto revise los avisos `pendiente / manual` de los últimos 30 minutos
y les aplique **la misma regla (monto exacto, nombre, un solo pago)** con la ventana medida desde el instante del aviso, activaría solos a quienes pagaron con aviso lento.
Mantiene los mismos candados; solo amplía el tiempo. No lo hice porque cambia tu regla de 90–120 s: dime si lo quieres.
