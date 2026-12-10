-- ============================================================================
-- REVERSA DEL LANZAMIENTO — repone planes, herramientas por plan, limites y parametros a lo que habia justo antes de
-- correr sql/lanzamiento_club.sql (copia en bak_lanz_*). Se ejecuta A MANO en PGAdmin. Se puede repetir.
-- No toca suscripciones ni avisos de pago: si ya hubo cobros reales, quedan (anularlos es otra decision).
-- Efecto: vuelve a "planes de pago ocultos, Verificador y SIRE en el plan gratis" si asi estaba antes.
-- ============================================================================
BEGIN;
DO $$ BEGIN
    IF to_regclass('bak_lanz_club_plan') IS NULL THEN
        RAISE EXCEPTION 'No hay copia de seguridad (bak_lanz_*): el lanzamiento no se ejecuto o ya se limpio.';
    END IF;
END $$;

UPDATE club_plan p SET activo = b.activo, para_que = b.para_que, titular = b.titular, linea = b.linea, boton = b.boton,
       nombre = b.nombre, precio_mensual = b.precio_mensual, actualizado_en = now()
  FROM bak_lanz_club_plan b WHERE b.codigo = p.codigo;

DELETE FROM club_plan_herramienta;
INSERT INTO club_plan_herramienta SELECT * FROM bak_lanz_club_plan_herr;
SELECT setval(pg_get_serial_sequence('club_plan_herramienta', 'id'), GREATEST((SELECT max(id) FROM club_plan_herramienta), 1));

-- Parametros: se reponen los que existian y se quitan los que el lanzamiento creo.
UPDATE club_config c SET valor = b.valor, actualizado_en = now() FROM bak_lanz_club_config b WHERE b.clave = c.clave;
DELETE FROM club_config WHERE clave NOT IN (SELECT clave FROM bak_lanz_club_config);

COMMIT;

-- Para dejar de ofrecer los planes de pago SIN esperar a la copia (equivale al "ocultar" de siempre):
--   UPDATE club_plan SET activo = false WHERE codigo IN ('p5','p15','p55');
--   UPDATE club_plan_herramienta SET plan_codigo = 'gratis' WHERE plan_codigo = 'p5' AND herramienta IN ('verificador','sire','ssco_lote');
--   UPDATE club_config SET valor = '0' WHERE clave = 'acceso_por_plan';
-- Cuando todo este revisado y ya no se necesite volver atras:  DROP TABLE bak_lanz_club_plan, bak_lanz_club_plan_herr, bak_lanz_club_config;

-- VERIFICACION
SELECT codigo, activo FROM club_plan ORDER BY orden;
SELECT plan_codigo, herramienta, orden FROM club_plan_herramienta ORDER BY plan_codigo, orden;
SELECT clave, valor FROM club_config WHERE clave IN ('acceso_por_plan', 'oferta_hasta', 'oferta_texto', 'futuro_titulo') ORDER BY clave;
