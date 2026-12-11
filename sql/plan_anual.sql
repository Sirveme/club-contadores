-- ============================================================================
-- PLAN ANUAL — 12 meses por 10 veces el mensual ("ahorras 2 meses"). Se ejecuta A MANO (PGAdmin).
-- Idempotente. Sin precio_anual (NULL) un plan no ofrece el anual: el portal y el pago siguen solo mensuales.
--
-- Reglas (las aplica el codigo, app/suscripciones.py):
--   - Anual = un periodo de 12 meses; mismas reglas de gracia, aviso y precio congelado que el mensual.
--   - Con precio congelado, el anual se cobra en la misma proporcion: precio_anual × congelado / mensual.
--   - "Completa tu año" (pagina de bienvenida): quien acaba de pagar UN mes puede pasar a 12 pagando
--     anual − lo ya pagado, durante anual_completar_horas desde la activacion (por defecto 24).
--   - El cobro es el mismo de siempre: PagoOK busca el pago por el MONTO EXACTO y el nombre del titular.
-- ============================================================================
BEGIN;

UPDATE club_plan SET precio_anual = precio_mensual * 10, actualizado_en = now()
 WHERE codigo IN ('p5', 'p15', 'p55') AND precio_mensual > 0;

INSERT INTO club_config (clave, valor, descripcion) VALUES
    ('anual_completar_horas', '24', 'Horas desde la activación de un mes en que se ofrece "Completa tu año" (0 = no se ofrece).')
ON CONFLICT (clave) DO NOTHING;

COMMIT;

-- VERIFICACION (solo lectura). Esperado: p5 50, p15 150, p55 550; anual_completar_horas 24.
SELECT codigo, precio_mensual, precio_anual FROM club_plan WHERE codigo IN ('p5', 'p15', 'p55') ORDER BY orden;
SELECT clave, valor FROM club_config WHERE clave = 'anual_completar_horas';

-- REVERSA (quitar el anual): UPDATE club_plan SET precio_anual = NULL, actualizado_en = now() WHERE codigo IN ('p5','p15','p55');
