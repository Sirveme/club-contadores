-- ============================================================================
-- asistentes_por_plan.sql — Cuántos asistentes del buzón (alerta.pe) incluye cada plan.
-- Se corre a mano en PGAdmin.  Reversa: sql/asistentes_por_plan_reversa.sql
--
-- ES EL INTERRUPTOR del límite de asistentes: mientras estas filas no existan, el Club no
-- manda `asistentes` a alerta.pe y allá no hay límite (como siempre). Al correrlo, el
-- siguiente aviso (en menos de un día, o al activar/renovar) lleva el número y alerta.pe
-- empieza a bloquear invitaciones nuevas por encima del límite. A los asistentes que ya
-- están no se les toca.
--
-- Gratis 0 · S/ 5: 2 · S/ 15: 4 · S/ 55: 7.  Los textos de los planes pueden usar {buzon_asistentes}.
-- ============================================================================
INSERT INTO club_plan_limite (plan_codigo, clave, valor) VALUES
    ('gratis', 'buzon_asistentes', 0), ('p5', 'buzon_asistentes', 2),
    ('p15', 'buzon_asistentes', 4), ('p55', 'buzon_asistentes', 7)
ON CONFLICT (plan_codigo, clave) DO UPDATE SET valor = EXCLUDED.valor, actualizado_en = now();

-- Comprobación: gratis 0, p15 4, p5 2, p55 7.
SELECT plan_codigo, valor FROM club_plan_limite WHERE clave = 'buzon_asistentes' ORDER BY plan_codigo;
