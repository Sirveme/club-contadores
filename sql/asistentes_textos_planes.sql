-- ============================================================================
-- asistentes_textos_planes.sql — La portada dice cuántos asistentes trae cada plan.
-- Se corre a mano en PGAdmin, DESPUÉS de sql/asistentes_por_plan.sql (usa {buzon_asistentes})
-- y solo cuando Duilio apruebe estos textos.  Reversa: sql/asistentes_textos_planes_reversa.sql
-- Solo cambia la frase de la tarjeta «Buzón SUNAT y SUNAFIL» de los tres planes de pago.
-- ============================================================================
UPDATE club_plan_herramienta SET actualizado_en = now(),
       beneficio = 'Vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes, con {buzon_asistentes} asistentes. Úsalo para cuidar a los que ya tienes o para ganar uno nuevo.'
 WHERE plan_codigo = 'p5' AND herramienta = 'buzon';
UPDATE club_plan_herramienta SET actualizado_en = now(),
       beneficio = 'Vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes, con {buzon_asistentes} asistentes: más cartera bajo control.'
 WHERE plan_codigo = 'p15' AND herramienta = 'buzon';
UPDATE club_plan_herramienta SET actualizado_en = now(),
       beneficio = 'Vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes, con {buzon_asistentes} asistentes: toda tu cartera en un solo lugar.'
 WHERE plan_codigo = 'p55' AND herramienta = 'buzon';

-- Comprobación: las tres frases con «con {buzon_asistentes} asistentes».
SELECT plan_codigo, beneficio FROM club_plan_herramienta WHERE herramienta = 'buzon' ORDER BY plan_codigo;
