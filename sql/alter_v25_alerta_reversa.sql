-- ============================================================================
-- REVERSA de alter_v25 (integración con alerta.pe). Se ejecuta A MANO, y solo DESPUÉS de quitar
-- la variable CLUB_ALERTA_KEY del servicio del Club (así el código ya no usa estas tablas).
-- Borra los vínculos, los códigos y la cola. El buzón vuelve a anotarse a mano en el panel
-- (la tabla club_buzon no se tocó nunca).
-- OJO: en alerta.pe los estudios siguen con el último cupo recibido hasta revertir allá
-- (python migrar_club_cupo.py --revertir).
-- ============================================================================
BEGIN;
DROP TABLE IF EXISTS club_alerta_cola;
DROP TABLE IF EXISTS club_alerta_codigo;
DROP TABLE IF EXISTS club_alerta_vinculo;
DROP TABLE IF EXISTS club_alerta_estado;
DROP SEQUENCE IF EXISTS club_alerta_version_seq;
COMMIT;
