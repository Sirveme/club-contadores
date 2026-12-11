-- ============================================================================
-- alter_v25 — Integración con alerta.pe: el plan del Club fija el cupo del buzón (app/alerta.py).
-- Se ejecuta A MANO (PGAdmin, esquema public). Idempotente. Solo crea tablas NUEVAS y una
-- secuencia: no toca ninguna tabla existente. Sin estas tablas el código sigue andando como
-- hoy (buzón anotado a mano); con ellas y SIN la variable CLUB_ALERTA_KEY, tampoco cambia nada.
-- REVERSA: sql/alter_v25_alerta_reversa.sql.
-- ============================================================================

-- Numero de version de cada aviso a alerta.pe (creciente: allá se ignoran los más viejos).
CREATE SEQUENCE IF NOT EXISTS club_alerta_version_seq;

-- 1) Vínculo persona del Club <-> estudio de alerta.pe. Nace al canjear el código de un solo uso.
CREATE TABLE IF NOT EXISTS club_alerta_vinculo (
    persona_id       uuid PRIMARY KEY REFERENCES personas (id) ON DELETE CASCADE,
    vinculado_en     timestamptz NOT NULL DEFAULT now(),
    version          bigint NOT NULL DEFAULT 0,      -- última versión generada para esta persona
    enviado_version  bigint,                         -- última versión que alerta.pe confirmó
    enviado_en       timestamptz,
    uso              jsonb,                          -- último uso real leído de alerta.pe (conteos; sin datos de clientes)
    uso_en           timestamptz
);

-- 2) Códigos de un solo uso («Abrir mi buzón en alerta.pe»). Se guarda el HASH, nunca el código.
CREATE TABLE IF NOT EXISTS club_alerta_codigo (
    id           bigserial PRIMARY KEY,
    persona_id   uuid NOT NULL REFERENCES personas (id) ON DELETE CASCADE,
    codigo_hash  text NOT NULL UNIQUE,
    creado_en    timestamptz NOT NULL DEFAULT now(),
    expira_en    timestamptz NOT NULL,
    usado_en     timestamptz,
    intentos     int NOT NULL DEFAULT 0              -- canjes fallidos (DNI que no coincide): tope 5
);
CREATE INDEX IF NOT EXISTS ix_alerta_codigo_persona ON club_alerta_codigo (persona_id);

-- 3) Cola de avisos a alerta.pe. Una fila = "esta persona cambió: hay que avisar". Al enviar se
--    manda el estado de ESE momento (no un mensaje viejo). Reintentos con espera creciente.
CREATE TABLE IF NOT EXISTS club_alerta_cola (
    id               bigserial PRIMARY KEY,
    persona_id       uuid NOT NULL REFERENCES personas (id) ON DELETE CASCADE,
    motivo           text NOT NULL,                  -- activar | anular | diario | manual
    creado_en        timestamptz NOT NULL DEFAULT now(),
    intentos         int NOT NULL DEFAULT 0,
    proximo_intento  timestamptz NOT NULL DEFAULT now(),
    enviado_en       timestamptz,
    ultimo_error     text                            -- código corto (red, 401, no_vinculado, dni); sin datos personales
);
CREATE INDEX IF NOT EXISTS ix_alerta_cola_pendiente ON club_alerta_cola (proximo_intento) WHERE enviado_en IS NULL;

-- 4) Marcas del proceso (p. ej. último día en que corrió la reconciliación diaria).
CREATE TABLE IF NOT EXISTS club_alerta_estado (
    clave           text PRIMARY KEY,
    valor           text,
    actualizado_en  timestamptz NOT NULL DEFAULT now()
);

-- VERIFICACION (solo lectura). Recién creado: todo en 0.
SELECT (SELECT count(*) FROM club_alerta_vinculo) AS vinculos,
       (SELECT count(*) FROM club_alerta_codigo)  AS codigos,
       (SELECT count(*) FROM club_alerta_cola WHERE enviado_en IS NULL) AS avisos_pendientes;

-- Consultas útiles:
-- Avisos que no logran salir (revisar):
--   SELECT c.id, p.dni, c.motivo, c.intentos, c.ultimo_error, c.proximo_intento
--     FROM club_alerta_cola c JOIN personas p ON p.id = c.persona_id
--    WHERE c.enviado_en IS NULL ORDER BY c.id;
-- Vinculados y su uso real:
--   SELECT p.dni, v.vinculado_en, v.version, v.enviado_version, v.uso, v.uso_en
--     FROM club_alerta_vinculo v JOIN personas p ON p.id = v.persona_id ORDER BY v.vinculado_en;
