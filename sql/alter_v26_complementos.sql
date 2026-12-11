-- ============================================================================
-- alter_v26_complementos.sql — Complementos del plan: clientes extra y asistentes extra
-- del buzón (alerta.pe).  Código: app/complementos.py.  Se corre a mano en PGAdmin.
--
-- ADITIVO e IDEMPOTENTE: crea dos tablas y agrega UNA columna vacía a club_pago_solicitud.
-- No cambia ninguna fila existente. Sin este archivo el Club se comporta como siempre
-- (la pantalla de pago no ofrece complementos y el aviso a alerta.pe no los lleva).
-- Reversa: sql/alter_v26_complementos_reversa.sql
--
-- Los asistentes que INCLUYE cada plan van aparte: sql/asistentes_por_plan.sql
-- ============================================================================
BEGIN;

-- 1) Catálogo: qué se puede sumar al plan y cuánto cuesta (anual = 10 meses por 12).
CREATE TABLE IF NOT EXISTS club_complemento (
    codigo          text PRIMARY KEY,                  -- 'cliente_extra', 'asistente_extra' (no cambiar: lo usa el código)
    tipo            text NOT NULL CHECK (tipo IN ('cliente', 'asistente')),   -- qué suma en alerta.pe
    nombre          text NOT NULL,                     -- 'cliente extra' (en singular y minúscula: va dentro de frases)
    nombre_plural   text NOT NULL,                     -- 'clientes extra'
    precio_mensual  numeric(8,2) NOT NULL CHECK (precio_mensual >= 0),        -- por unidad y por mes
    precio_anual    numeric(8,2) CHECK (precio_anual >= 0),                   -- por unidad y por 12 meses; NULL = sin anual
    orden           int  NOT NULL DEFAULT 0,
    activo          boolean NOT NULL DEFAULT true,     -- false = no se ofrece (lo ya comprado sigue valiendo)
    actualizado_en  timestamptz NOT NULL DEFAULT now()
);
INSERT INTO club_complemento (codigo, tipo, nombre, nombre_plural, precio_mensual, precio_anual, orden) VALUES
    ('cliente_extra',   'cliente',   'cliente extra',   'clientes extra',   1, 10, 10),
    ('asistente_extra', 'asistente', 'asistente extra', 'asistentes extra', 5, 50, 20)
ON CONFLICT (codigo) DO NOTHING;

-- 2) Lo comprado: una fila por complemento y periodo. Cada fila vence con SU periodo (sin prorrata).
--    Vale de `inicio` a `vence` (más los días de gracia del Club), y solo mientras el socio tenga
--    un plan con buzón vigente o en gracia.
CREATE TABLE IF NOT EXISTS club_suscripcion_complemento (
    id              bigserial PRIMARY KEY,
    persona_id      uuid NOT NULL REFERENCES personas (id),
    complemento     text NOT NULL REFERENCES club_complemento (codigo),
    cantidad        int  NOT NULL CHECK (cantidad BETWEEN 1 AND 1000),
    inicio          date NOT NULL,
    vence           date NOT NULL,
    meses           int,                               -- NULL en los manuales con fecha a mano
    precio_cobrado  numeric(8,2) NOT NULL DEFAULT 0 CHECK (precio_cobrado >= 0),
    origen          text NOT NULL DEFAULT 'manual' CHECK (origen IN ('manual', 'con_plan')),
    suscripcion_id  bigint REFERENCES club_suscripcion (id),   -- el periodo del plan con el que se pagó (con_plan)
    canal           text,
    pagado_en       timestamptz,
    pagador         text,
    nota            text,
    pagook_pago_id  text,                              -- el mismo pago del plan (no es único aquí)
    activado_por    uuid REFERENCES personas (id),
    creado_en       timestamptz NOT NULL DEFAULT now(),
    anulado_en      timestamptz,
    anulado_por     uuid REFERENCES personas (id),
    anulado_motivo  text,
    CHECK (vence >= inicio)
);
CREATE INDEX IF NOT EXISTS ix_club_susc_compl_persona ON club_suscripcion_complemento (persona_id, vence DESC) WHERE anulado_en IS NULL;

-- 3) El aviso "Ya pagué" recuerda qué complementos se pagaron junto con el plan: {"cliente_extra": 3}.
ALTER TABLE club_pago_solicitud ADD COLUMN IF NOT EXISTS complementos jsonb;

COMMIT;

-- Comprobación: 2 complementos en el catálogo, 0 comprados.
SELECT (SELECT count(*) FROM club_complemento) AS catalogo,
       (SELECT count(*) FROM club_suscripcion_complemento) AS comprados,
       (SELECT count(*) FROM club_pago_solicitud WHERE complementos IS NOT NULL) AS avisos_con_complementos;
