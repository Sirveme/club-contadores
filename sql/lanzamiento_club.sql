-- ============================================================================
-- LANZAMIENTO DEL CLUB — planes visibles, herramientas por plan, control de acceso, textos y oferta.
-- Se ejecuta A MANO (PGAdmin, esquema public) DESPUES de alter_v18..alter_v22 y con el codigo nuevo ya desplegado.
-- Idempotente. Deja una copia de lo que habia en bak_lanz_* (solo la primera vez): sql/lanzamiento_club_reversa.sql la repone.
--
-- Decisiones (Duilio):
--   GRATIS = Nuevos Negocios (1 distrito) + Ficha RUC + verificar UN RUC suelto sin cuenta.
--   S/ 5   = 2 distritos + Verificador por lista + SSCO por lote + Conversor SIRE + buzon de 10 clientes.
--   S/ 15  = 3 distritos + buzon de 20 clientes.   S/ 55 = 6 distritos + buzon de 50 clientes.
--   (Los numeros de clientes y distritos salen de club_plan_limite: los textos usan {buzon_clientes} y {nn_distritos}.)
--   acceso_por_plan = 1. Oferta hasta el 31/12/2026 ("A solo S/ {precio}" en cada plan de pago; quien entra en ese plazo congela su precio). Gracia de 7 dias.
-- Los textos no prometen nada que no exista (sin "pronto" ni "mas adelante").
-- ============================================================================
BEGIN;

-- 0) Copia de seguridad (solo si aun no existe)
CREATE TABLE IF NOT EXISTS bak_lanz_club_plan        AS SELECT * FROM club_plan;
CREATE TABLE IF NOT EXISTS bak_lanz_club_plan_herr   AS SELECT * FROM club_plan_herramienta;
CREATE TABLE IF NOT EXISTS bak_lanz_club_config      AS SELECT * FROM club_config;

-- 1) Planes visibles
UPDATE club_plan SET activo = true, actualizado_en = now() WHERE codigo IN ('gratis', 'p5', 'p15', 'p55');

-- 2) Textos de los planes
UPDATE club_plan SET linea = 'Descarga la lista de empresas que recién sacaron su RUC en tu distrito.',
       boton = 'Descargar tus próximos clientes', actualizado_en = now() WHERE codigo = 'gratis';
UPDATE club_plan SET para_que = 'Tus herramientas del día', titular = 'Tus herramientas del día',
       linea = 'Verifica listas de RUC, mira cuánto IGV te afectan tus proveedores SSCO, pasa a Excel la propuesta de compras del SIRE y vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes.',
       boton = 'Activar por S/ {precio} al mes', actualizado_en = now() WHERE codigo = 'p5';
UPDATE club_plan SET para_que = 'Haz crecer tu estudio', titular = 'Haz crecer tu estudio',
       linea = 'Todo el plan de S/ 5 + {nn_distritos} distritos + buzón SUNAT/SUNAFIL de {buzon_clientes} clientes',
       boton = 'Activar por S/ {precio} al mes', actualizado_en = now() WHERE codigo = 'p15';
UPDATE club_plan SET para_que = 'Tu cartera bajo control', titular = 'Tu cartera bajo control',
       linea = 'Todo el plan de S/ 15 + {nn_distritos} distritos + buzón SUNAT/SUNAFIL de {buzon_clientes} clientes',
       boton = 'Activar por S/ {precio} al mes', actualizado_en = now() WHERE codigo = 'p55';

-- 3) Limites por plan (distritos y clientes del buzon)
INSERT INTO club_plan_limite (plan_codigo, clave, valor) VALUES
    ('gratis', 'nn_distritos', 1), ('p5', 'nn_distritos', 2), ('p15', 'nn_distritos', 3), ('p55', 'nn_distritos', 6),
    ('p5', 'buzon_clientes', 10), ('p15', 'buzon_clientes', 20), ('p55', 'buzon_clientes', 50)
ON CONFLICT (plan_codigo, clave) DO UPDATE SET valor = EXCLUDED.valor, actualizado_en = now();

-- 4) Herramientas por plan: el Verificador por lista, SSCO por lote y el Conversor SIRE son del plan de S/ 5
DELETE FROM club_plan_herramienta WHERE plan_codigo = 'gratis' AND herramienta IN ('verificador', 'ssco_lote', 'sire');
INSERT INTO club_plan_herramienta (plan_codigo, herramienta, orden, activo, titulo, beneficio, nota, boton) VALUES
    ('gratis', 'ruc_suelto', 25, true, 'Verificar un RUC',
        'Escribe un RUC y mira su estado, su condición de domicilio y si es SSCO. Sin crear cuenta.',
        'Las listas de RUC son del plan de S/ 5.', 'Verificar un RUC'),
    ('p5', 'nn_distritos', 15, true, 'Nuevos Negocios en {nn_distritos} distritos',
        'Tu distrito y {nn_adicionales} más de tu provincia. Un Excel por cada uno.', '', 'Elegir mis distritos'),
    ('p5', 'verificador', 30, true, 'Verificador por lista',
        'Pega hasta 50 RUC y mira de una vez quién es SSCO, no habido o está de baja.',
        'Un RUC suelto sigue siendo gratis.', 'Verificar ahora'),
    ('p5', 'ssco_lote', 35, true, 'SSCO por lote: cuánto IGV está en riesgo',
        'Sube tus compras en Excel y mira, por proveedor SSCO, la zona de riesgo y el IGV afectado. El cálculo se hace en tu navegador.',
        'Información orientativa, no es asesoría legal.', 'Calcular ahora'),
    ('p5', 'sire', 40, true, 'Conversor SIRE',
        'La propuesta de compras del SIRE en un Excel legible: columnas con nombre, errores marcados, totales y tus proveedores SSCO señalados.',
        '', 'Convertir ahora'),
    ('p5', 'buzon', 50, true, 'Buzón SUNAT y SUNAFIL',
        'Vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes. Úsalo para cuidar a los que ya tienes o para ganar uno nuevo.',
        'Lo activamos contigo por WhatsApp: cada cliente te da un usuario secundario de SUNAT.', ''),
    ('p15', 'nn_distritos', 15, true, 'Nuevos Negocios en {nn_distritos} distritos',
        'Tu distrito y {nn_adicionales} más de tu provincia. Un Excel por cada uno.', '', 'Elegir mis distritos'),
    ('p15', 'buzon', 50, true, 'Buzón SUNAT y SUNAFIL',
        'Vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes: más cartera bajo control.',
        'Lo activamos contigo por WhatsApp: cada cliente te da un usuario secundario de SUNAT.', ''),
    ('p55', 'nn_distritos', 15, true, 'Nuevos Negocios en {nn_distritos} distritos',
        'Tu distrito y {nn_adicionales} más de tu provincia. Un Excel por cada uno.', '', 'Elegir mis distritos'),
    ('p55', 'buzon', 50, true, 'Buzón SUNAT y SUNAFIL',
        'Vigila el buzón SUNAT/SUNAFIL de {buzon_clientes} clientes: toda tu cartera en un solo lugar.',
        'Lo activamos contigo por WhatsApp: cada cliente te da un usuario secundario de SUNAT.', '')
ON CONFLICT (plan_codigo, herramienta) DO UPDATE SET orden = EXCLUDED.orden, activo = true, titulo = EXCLUDED.titulo,
    beneficio = EXCLUDED.beneficio, nota = EXCLUDED.nota, boton = EXCLUDED.boton, actualizado_en = now();

-- 5) Parametros: control de acceso por plan, oferta y gracia (sin seccion de "lo que viene": no se promete nada futuro)
INSERT INTO club_config (clave, valor, descripcion) VALUES
    ('acceso_por_plan', '1', '1 = el Verificador por lista, SSCO por lote y el Conversor SIRE exigen plan vigente.'),
    ('oferta_texto', 'A solo S/ {precio} si entras hasta el 31 de diciembre', 'Línea bajo la pestaña de cada plan de pago. {precio} = precio de ese plan.'),
    ('oferta_hasta', '2026-12-31', 'Último día de la oferta (AAAA-MM-DD, hora de Lima).'),
    ('gracia_dias', '7', 'Días de gracia tras el vencimiento.'),
    ('futuro_titulo', '', 'Vacío = sin sección de lo que viene.'),
    ('futuro_linea', '', 'Vacío = sin sección de lo que viene.')
ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor, actualizado_en = now();

-- Titular de las billeteras: el mismo nombre completo para Yape y Plin; Yape lo muestra abreviado.
INSERT INTO club_config (clave, valor, descripcion) VALUES
    ('pago_titular', 'Duilio César Restuccia Eslava', 'Nombre completo del titular que ve el socio al pagar (Yape y Plin).'),
    ('plin_titular', 'Duilio César Restuccia Eslava', 'Nombre que ve el socio en Plin antes de confirmar el pago.'),
    ('yape_titular', 'Duilio C. Restuccia E.', 'Como lo abrevia Yape antes de confirmar el pago.')
ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor, actualizado_en = now();

-- Franja del Colegio: nace APAGADA (0) y se enciende a mano. DO NOTHING: volver a correr este script
-- no la apaga si ya la encendiste. Encender: UPDATE club_config SET valor = '1', actualizado_en = now()
-- WHERE clave = 'mostrar_cliente_ccpl';
INSERT INTO club_config (clave, valor, descripcion) VALUES
    ('mostrar_cliente_ccpl', '0', '1 = la portada muestra la franja del Colegio de Contadores Públicos de Loreto (cliente de Facturalo.pro). 0 = la oculta.')
ON CONFLICT (clave) DO NOTHING;

COMMIT;

-- VERIFICACION (solo lectura). Esperado:
--   planes activos: gratis, p5, p15, p55
--   gratis: nn, ficha_ruc, ruc_suelto | p5: nn_distritos, verificador, ssco_lote, sire, buzon | p15: nn_distritos, buzon | p55: nn_distritos, buzon
--   buzon_clientes: p5 10, p15 20, p55 50
--   acceso_por_plan = 1, oferta_hasta = 2026-12-31, gracia_dias = 7, mostrar_cliente_ccpl = 0 (o 1 si ya la encendiste)
SELECT codigo, activo FROM club_plan ORDER BY orden;
SELECT plan_codigo, herramienta, orden, activo FROM club_plan_herramienta ORDER BY plan_codigo, orden;
SELECT plan_codigo, valor FROM club_plan_limite WHERE clave = 'buzon_clientes' ORDER BY plan_codigo;
SELECT clave, valor FROM club_config WHERE clave IN ('pago_titular', 'yape_titular', 'plin_titular', 'acceso_por_plan', 'oferta_hasta', 'oferta_texto', 'gracia_dias', 'futuro_titulo', 'mostrar_cliente_ccpl') ORDER BY clave;
