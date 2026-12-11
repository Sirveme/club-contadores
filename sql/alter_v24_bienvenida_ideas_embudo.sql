-- ============================================================================
-- alter_v24 — Bienvenida (recordatorio de pago), Ideas ("Pide una herramienta") y embudo de la compra.
-- Se ejecuta A MANO (PGAdmin, esquema public). Idempotente. Sin estas tablas el codigo sigue andando:
-- no guarda la preferencia, /ideas avisa que no esta lista y los eventos del embudo no se registran.
-- ============================================================================

-- 1) Preferencia de recordatorio de pago (pagina de bienvenida). Una fila por persona.
--    Hoy solo funciona WhatsApp (el panel arma el mensaje y el administrador lo envia); email queda
--    guardado en false hasta que exista un envio real de correos a los socios.
CREATE TABLE IF NOT EXISTS club_recordatorio (
    persona_id      uuid PRIMARY KEY REFERENCES personas (id) ON DELETE CASCADE,
    whatsapp        boolean NOT NULL DEFAULT true,
    email           boolean NOT NULL DEFAULT false,
    actualizado_en  timestamptz NOT NULL DEFAULT now()
);

-- 2) Ideas: cualquier cuenta sugiere; cada persona vota una vez por idea; el admin cambia el estado.
--    'oculta' = retirada por el administrador (spam, repetida o fuera de lugar): no se muestra.
CREATE TABLE IF NOT EXISTS club_sugerencias (
    id              bigserial PRIMARY KEY,
    persona_id      uuid NOT NULL REFERENCES personas (id) ON DELETE CASCADE,
    titulo          text NOT NULL CHECK (char_length(titulo) BETWEEN 5 AND 120),
    detalle         text CHECK (detalle IS NULL OR char_length(detalle) <= 600),
    estado          text NOT NULL DEFAULT 'nueva' CHECK (estado IN ('nueva', 'en_desarrollo', 'disponible', 'oculta')),
    creado_en       timestamptz NOT NULL DEFAULT now(),
    estado_en       timestamptz,
    estado_por      uuid REFERENCES personas (id)
);
CREATE INDEX IF NOT EXISTS ix_sugerencias_persona_dia ON club_sugerencias (persona_id, creado_en);

CREATE TABLE IF NOT EXISTS club_votos (
    sugerencia_id   bigint NOT NULL REFERENCES club_sugerencias (id) ON DELETE CASCADE,
    persona_id      uuid NOT NULL REFERENCES personas (id) ON DELETE CASCADE,
    creado_en       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (sugerencia_id, persona_id)                 -- un voto por persona por idea
);

-- 3) Embudo de compra. visitante = id aleatorio de la cookie club_vid (no es un dato personal);
--    persona_id solo si habia sesion.
CREATE TABLE IF NOT EXISTS club_embudo (
    id              bigserial PRIMARY KEY,
    visitante       text NOT NULL CHECK (char_length(visitante) <= 40),
    persona_id      uuid REFERENCES personas (id) ON DELETE SET NULL,
    evento          text NOT NULL CHECK (evento IN ('ver_plan', 'click_activar', 'ver_pago', 'ya_pague')),
    plan            text CHECK (plan IS NULL OR char_length(plan) <= 20),
    creado_en       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_embudo_fecha ON club_embudo (creado_en);
CREATE INDEX IF NOT EXISTS ix_embudo_visitante ON club_embudo (visitante, evento, plan, creado_en);

-- 4) Cuadro al salir de la pagina de pago: una fila por respuesta (cada pregunta se puede saltar).
CREATE TABLE IF NOT EXISTS club_encuesta_salida (
    id              bigserial PRIMARY KEY,
    visitante       text NOT NULL CHECK (char_length(visitante) <= 40),
    persona_id      uuid REFERENCES personas (id) ON DELETE SET NULL,
    plan            text CHECK (plan IS NULL OR char_length(plan) <= 20),
    pregunta        text NOT NULL CHECK (pregunta IN ('frena', 'clientes', 'paga_otras')),
    respuesta       text NOT NULL CHECK (respuesta IN ('caro', 'no_se', 'otra', 'mirando', '1-10', '11-30', '31+', 'si', 'no')),
    creado_en       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_encuesta_plan ON club_encuesta_salida (plan, pregunta);

-- ============================================================================
-- RESUMEN (solo lectura)
-- ============================================================================
-- Embudo por plan (visitantes distintos en cada paso, ultimos 30 dias):
-- SELECT plan,
--        count(DISTINCT visitante) FILTER (WHERE evento = 'ver_plan')      AS ver_plan,
--        count(DISTINCT visitante) FILTER (WHERE evento = 'click_activar') AS click_activar,
--        count(DISTINCT visitante) FILTER (WHERE evento = 'ver_pago')      AS ver_pago,
--        count(DISTINCT visitante) FILTER (WHERE evento = 'ya_pague')      AS ya_pague
--   FROM club_embudo WHERE creado_en >= now() - interval '30 days'
--  GROUP BY plan ORDER BY plan;
--
-- Respuestas del cuadro de salida por plan (con % dentro de cada pregunta):
-- SELECT plan, pregunta, respuesta, count(*) AS n,
--        round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY plan, pregunta), 1) AS pct
--   FROM club_encuesta_salida
--  GROUP BY plan, pregunta, respuesta
--  ORDER BY plan, pregunta, n DESC;
--
-- Ideas mas pedidas:
-- SELECT s.id, s.titulo, s.estado, count(v.persona_id) AS votos
--   FROM club_sugerencias s LEFT JOIN club_votos v ON v.sugerencia_id = s.id
--  GROUP BY s.id ORDER BY votos DESC, s.creado_en;
