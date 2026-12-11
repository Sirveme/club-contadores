-- ============================================================================
-- Reversa de alter_v26_complementos.sql.  Se corre a mano en PGAdmin.
-- BORRA los complementos comprados (club_suscripcion_complemento). Antes de correrla, mira
-- cuántos hay:   SELECT count(*) FROM club_suscripcion_complemento WHERE anulado_en IS NULL;
-- Los planes (club_suscripcion) no se tocan. Se puede correr más de una vez.
-- Después de correrla, alerta.pe deja de recibir complementos en el siguiente aviso diario.
-- ============================================================================

BEGIN;
ALTER TABLE club_pago_solicitud DROP COLUMN IF EXISTS complementos;
DROP TABLE IF EXISTS club_suscripcion_complemento;
DROP TABLE IF EXISTS club_complemento;
COMMIT;

SELECT to_regclass('club_complemento') IS NULL AND to_regclass('club_suscripcion_complemento') IS NULL AS reversa_completa;
