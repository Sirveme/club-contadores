-- ============================================================================
-- alter_v22 — Cobro automatico con PagoOK. Se ejecuta A MANO (PGAdmin) en el esquema public, DESPUES de
-- alter_v21 y ANTES de desplegar el codigo que lo usa. Idempotente. La app NO lo ejecuta al arrancar.
--
-- Que agrega: el pago de PagoOK con el que se activo un plan queda ligado al aviso, y UN MISMO PAGO NO PUEDE
-- USARSE DOS VECES (indice unico). PagoOK responde 200 si el mismo reclamante repite un reclamo, asi que esta
-- unicidad es la que impide que un pago active dos cuentas.
-- ============================================================================
ALTER TABLE club_pago_solicitud ADD COLUMN IF NOT EXISTS pagook_pago_id text;           -- id del pago en PagoOK
ALTER TABLE club_pago_solicitud ADD COLUMN IF NOT EXISTS pagook_nombre  text;           -- nombre que mostro Yape/Plin
ALTER TABLE club_pago_solicitud ADD COLUMN IF NOT EXISTS via            text NOT NULL DEFAULT 'manual';
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_club_pago_solicitud_via') THEN
        ALTER TABLE club_pago_solicitud ADD CONSTRAINT ck_club_pago_solicitud_via CHECK (via IN ('manual', 'pagook'));
    END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS ux_club_pago_solicitud_pagook ON club_pago_solicitud (pagook_pago_id) WHERE pagook_pago_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_club_suscripcion_pagook    ON club_suscripcion   (pagook_pago_id) WHERE pagook_pago_id IS NOT NULL;
COMMENT ON COLUMN club_pago_solicitud.via IS 'manual = lo activa el administrador desde /panel/suscripciones; pagook = lo activo el cobro automatico.';
