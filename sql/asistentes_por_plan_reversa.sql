-- ============================================================================
-- Reversa de asistentes_por_plan.sql.  Se corre a mano en PGAdmin.
-- El Club deja de mandar `asistentes` y alerta.pe vuelve a no tener límite de asistentes
-- para los estudios conectados (en el siguiente aviso diario, o al activar/renovar).
-- Si algún texto de plan usa {buzon_asistentes}, quítalo antes (quedaría sin número).
-- ============================================================================
DELETE FROM club_plan_limite WHERE clave = 'buzon_asistentes';

SELECT count(*) AS filas_que_quedan FROM club_plan_limite WHERE clave = 'buzon_asistentes';
