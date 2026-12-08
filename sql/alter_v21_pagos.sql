-- ============================================================================
-- alter_v21 — Pantalla de pago de los planes: avisos "Ya pagué" y datos de Yape y Plin.
-- Se ejecuta A MANO (PGAdmin) en el esquema public, DESPUES de alter_v20. Idempotente:
-- no pisa valores que ya hayas editado. La app NO lo ejecuta al arrancar.
--
-- Al existir la tabla club_pago_solicitud (y un numero de Yape o de Plin en club_config),
-- los botones "Activar por S/ ..." del portal dejan de abrir WhatsApp y llevan a la pantalla
-- de pago (en menos de un minuto). Para volver al WhatsApp sin tocar la base: variable
-- CLUB_PAGO_ABIERTO=0 en Railway.
-- ============================================================================

-- --- 1. Avisos de pago de los socios -----------------------------------------
-- El socio paga por Yape o Plin y avisa con el formulario "Ya pagué". Eso crea una fila
-- 'pendiente'. NADIE consulta el pago solo: el administrador lo verifica en su billetera y,
-- desde /panel/suscripciones, activa el plan (la fila pasa a 'activado') o la rechaza.
-- Un socio solo puede tener un aviso pendiente a la vez.
CREATE TABLE IF NOT EXISTS club_pago_solicitud (
    id             bigserial PRIMARY KEY,
    persona_id     uuid NOT NULL REFERENCES personas (id),
    plan_codigo    text NOT NULL REFERENCES club_plan (codigo),
    meses          int  NOT NULL DEFAULT 1 CHECK (meses BETWEEN 1 AND 36),
    monto          numeric(8,2) NOT NULL CHECK (monto >= 0),    -- lo que la pantalla le pidio pagar
    canal          text NOT NULL CHECK (canal IN ('yape', 'plin')),
    pagador        text NOT NULL,                               -- titular de la billetera, como sale en la app del socio
    pagado_aprox   timestamptz NOT NULL,                        -- dia y hora aproximada que declaro
    estado         text NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'activado', 'rechazado')),
    creado_en      timestamptz NOT NULL DEFAULT now(),
    resuelto_en    timestamptz,
    resuelto_por   uuid REFERENCES personas (id),
    suscripcion_id bigint REFERENCES club_suscripcion (id),     -- el periodo que se activo con este aviso
    motivo         text                                         -- por que se rechazo (lo ve el socio)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_club_pago_solicitud_pendiente ON club_pago_solicitud (persona_id) WHERE estado = 'pendiente';
CREATE INDEX IF NOT EXISTS ix_club_pago_solicitud_persona ON club_pago_solicitud (persona_id, creado_en DESC);

-- --- 2. Datos de pago y mensajes ---------------------------------------------
-- El titular se muestra tal como lo ve el socio en cada billetera antes de confirmar.
-- {nombre} {plan} {fecha} {monto} {medio} se reemplazan al armar el mensaje.
INSERT INTO club_config (clave, valor, descripcion) VALUES
    ('yape_titular', 'Duilio C. Restuccia E.',
        'Nombre que ve el socio en Yape antes de confirmar el pago.'),
    ('plin_titular', 'Duilio Cesar Restuccia Eslava',
        'Nombre que ve el socio en Plin antes de confirmar el pago.'),
    ('pago_activado_msg', 'Hola {nombre}, te escribimos del Club de Contadores. Verificamos tu pago: tu plan {plan} ya está activo hasta el {fecha}.',
        'Mensaje de WhatsApp para avisar al socio que su plan quedó activo.'),
    ('pago_consulta_msg', 'Hola {nombre}, te escribimos del Club de Contadores. Todavía no ubicamos tu pago de S/ {monto} por {medio}. ¿Nos envías la captura?',
        'Mensaje de WhatsApp para pedir la captura cuando un pago avisado no aparece.')
ON CONFLICT (clave) DO NOTHING;

-- Yape y Plin van al mismo numero (solo se cargan si siguen vacios).
UPDATE club_config SET valor = '967317946', actualizado_en = now() WHERE clave IN ('yape_numero', 'plin_numero') AND valor = '';
