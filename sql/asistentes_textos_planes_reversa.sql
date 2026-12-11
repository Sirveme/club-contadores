-- ============================================================================
-- Reversa de asistentes_textos_planes.sql: la tarjeta del buzón vuelve a su frase anterior
-- (la de sql/lanzamiento_club.sql).  Córrela ANTES de sql/asistentes_por_plan_reversa.sql.
-- ============================================================================
UPDATE club_plan_herramienta SET actualizado_en = now(),
       beneficio = 'Vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes. Úsalo para cuidar a los que ya tienes o para ganar uno nuevo.'
 WHERE plan_codigo = 'p5' AND herramienta = 'buzon';
UPDATE club_plan_herramienta SET actualizado_en = now(),
       beneficio = 'Vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes: más cartera bajo control.'
 WHERE plan_codigo = 'p15' AND herramienta = 'buzon';
UPDATE club_plan_herramienta SET actualizado_en = now(),
       beneficio = 'Vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes: toda tu cartera en un solo lugar.'
 WHERE plan_codigo = 'p55' AND herramienta = 'buzon';

SELECT plan_codigo, beneficio FROM club_plan_herramienta WHERE herramienta = 'buzon' ORDER BY plan_codigo;
