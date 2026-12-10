-- ============================================================================
-- alter_v23 — De donde vino quien se registra con DNI (?ref= de afuera, p. ej. ?ref=ccpl de la web
-- del Colegio de Contadores Publicos de Loreto). Se ejecuta A MANO (PGAdmin, esquema public).
-- Idempotente. El codigo funciona sin esta columna (solo no guarda el origen).
-- Nuevos Negocios (suscriptores) y /entrar (club_socios) ya tenian su columna origen.
-- ============================================================================
ALTER TABLE personas ADD COLUMN IF NOT EXISTS origen text;
COMMENT ON COLUMN personas.origen IS 'ref de campana externa con el que llego (cookie club_ref, 60 dias, gana el primero). NULL = directo.';
CREATE INDEX IF NOT EXISTS ix_personas_origen ON personas (origen) WHERE origen IS NOT NULL;

-- Conteo por via (solo lectura):
-- SELECT origen, count(*) FROM personas WHERE origen IS NOT NULL GROUP BY 1 ORDER BY 2 DESC;
-- SELECT origen, count(*) FROM suscriptores WHERE origen = 'ccpl' GROUP BY 1;   -- registros de Nuevos Negocios
-- SELECT origen, count(*) FROM club_socios  WHERE origen = 'ccpl' GROUP BY 1;   -- registros por /entrar (RUC)
