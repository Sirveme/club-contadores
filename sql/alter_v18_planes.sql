-- ============================================================================
-- alter_v18 — Planes del Club: precios, limites, herramientas por plan, parametros
-- y suscripciones. Se ejecuta A MANO (PGAdmin) en el esquema public, el mismo de
-- club_socios y personas, despues de alter_v11. La app NO lo ejecuta al arrancar.
--
-- Idempotente: crea lo que falta y NO pisa lo que ya editaste (la carga inicial
-- usa ON CONFLICT DO NOTHING). Para cambiar un precio, un limite o un texto se
-- edita la fila; el portal lo toma en menos de un minuto (cache de 60 s).
--
-- Que vive aqui y que no:
--   AQUI   precios, limites, textos de los planes y de la oferta, numeros de pago.
--   CODIGO si una herramienta esta construida y abierta (app/planes.py: HERRAMIENTAS).
--          Una fila de club_plan_herramienta cuya herramienta no esta lista NO se
--          muestra en el portal: lo no listo no aparece.
-- ============================================================================

-- --- 1. Planes (la escalera) -------------------------------------------------
-- Cada plan incluye todo lo de los planes de `orden` menor.
CREATE TABLE IF NOT EXISTS club_plan (
    codigo          text PRIMARY KEY,                 -- 'gratis', 'p5', 'p15', 'p55' (no cambiar: lo usan suscripciones y estilos)
    orden           int  NOT NULL UNIQUE,             -- posicion en la escalera (menor = mas basico)
    activo          boolean NOT NULL DEFAULT true,    -- false = no se muestra ni se vende
    nombre          text NOT NULL,                    -- 'Gratis', 'S/ {precio} al mes'
    para_que        text NOT NULL,                    -- 'Conoce tu zona'
    precio_mensual  numeric(8,2) NOT NULL DEFAULT 0 CHECK (precio_mensual >= 0),
    precio_anual    numeric(8,2) CHECK (precio_anual >= 0),   -- NULL = no se ofrece pago anual
    titular         text NOT NULL,                    -- titular grande de la pantalla del plan
    linea           text NOT NULL,                    -- una linea bajo el titular
    boton           text NOT NULL,                    -- boton principal: verbo y precio
    actualizado_en  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE club_plan IS 'Planes del Club. En los textos, {precio} se reemplaza por precio_mensual y {clave} por el limite de club_plan_limite.';

-- --- 2. Limites por plan -----------------------------------------------------
-- Un plan sin fila propia para una clave hereda la del plan anterior de la escalera.
CREATE TABLE IF NOT EXISTS club_plan_limite (
    plan_codigo     text NOT NULL REFERENCES club_plan (codigo),
    clave           text NOT NULL,                    -- 'nn_distritos', 'buzon_clientes'
    valor           numeric(10,2) NOT NULL CHECK (valor >= 0),
    actualizado_en  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (plan_codigo, clave)
);

-- --- 3. Herramientas de cada plan (la tarjeta del portal) --------------------
-- Una fila = "desde ESTE plan se tiene esta herramienta". Los planes superiores la
-- heredan; si un plan superior trae su propia fila de la misma herramienta, su
-- tarjeta reemplaza a la heredada (p. ej. el buzon de p55 reemplaza al de p15).
CREATE TABLE IF NOT EXISTS club_plan_herramienta (
    id              serial PRIMARY KEY,
    plan_codigo     text NOT NULL REFERENCES club_plan (codigo),
    herramienta     text NOT NULL,                    -- clave que conoce el codigo: nn, ficha_ruc, verificador, sire, buzon, nn_distritos
    orden           int  NOT NULL DEFAULT 0,          -- orden de la tarjeta dentro del plan
    activo          boolean NOT NULL DEFAULT true,
    titulo          text NOT NULL,
    beneficio       text NOT NULL,                    -- lo que hace por el contador
    nota            text NOT NULL DEFAULT '',         -- condicion o requisito (opcional)
    boton           text NOT NULL DEFAULT '',         -- texto del boton de la tarjeta (opcional)
    imagen          text NOT NULL DEFAULT '',         -- ruta /static/... o https://... (opcional: vacio = sin espacio)
    video           text NOT NULL DEFAULT '',         -- ruta /static/....mp4 o enlace https://... (opcional)
    actualizado_en  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (plan_codigo, herramienta)
);

-- --- 4. Parametros sueltos ---------------------------------------------------
CREATE TABLE IF NOT EXISTS club_config (
    clave           text PRIMARY KEY,
    valor           text NOT NULL DEFAULT '',
    descripcion     text NOT NULL DEFAULT '',
    actualizado_en  timestamptz NOT NULL DEFAULT now()
);

-- --- 5. Suscripciones: una fila por periodo pagado ---------------------------
-- El acceso se calcula al leer: vigente si vence >= hoy (mas los dias de gracia de
-- club_config). Renovar = otra fila cuyo inicio es el vence de la anterior.
CREATE TABLE IF NOT EXISTS club_suscripcion (
    id                bigserial PRIMARY KEY,
    persona_id        uuid NOT NULL REFERENCES personas (id),
    plan_codigo       text NOT NULL REFERENCES club_plan (codigo),
    inicio            date NOT NULL,
    vence             date NOT NULL,
    precio_cobrado    numeric(8,2) NOT NULL CHECK (precio_cobrado >= 0),   -- lo pagado por este periodo
    precio_congelado  numeric(8,2) CHECK (precio_congelado >= 0),          -- precio mensual de entrada (oferta); NULL = sin congelar
    origen            text NOT NULL DEFAULT 'manual' CHECK (origen IN ('manual', 'automatico')),
    canal             text,                             -- 'yape', 'plin'...
    pagado_en         timestamptz,                      -- cuando pago (segun lo verificado)
    pagador           text,                             -- titular de la billetera
    nota              text,
    pagook_pago_id    text,                             -- referencia del pago verificado
    comprobante       text,                             -- serie-numero del comprobante emitido
    activado_por      uuid REFERENCES personas (id),    -- administrador que activo
    creado_en         timestamptz NOT NULL DEFAULT now(),
    anulado_en        timestamptz,
    anulado_por       uuid REFERENCES personas (id),
    anulado_motivo    text,
    CHECK (vence >= inicio)
);
CREATE INDEX IF NOT EXISTS ix_club_suscripcion_persona ON club_suscripcion (persona_id, vence DESC) WHERE anulado_en IS NULL;
CREATE INDEX IF NOT EXISTS ix_club_suscripcion_vence   ON club_suscripcion (vence) WHERE anulado_en IS NULL;

-- ============================================================================
-- CARGA INICIAL (no pisa filas existentes)
-- ============================================================================
INSERT INTO club_plan (codigo, orden, nombre, para_que, precio_mensual, titular, linea, boton) VALUES
    ('gratis', 10, 'Gratis',              'Conoce tu zona',            0,
        'NUEVOS NEGOCIOS GRATIS',
        'Los negocios nuevos de tu distrito, cada mes. Descarga el Excel.',
        'Quiero mis nuevos negocios'),
    ('p5',     20, 'S/ {precio} al mes',  'Tus herramientas del día',  5,
        'Tus herramientas del día',
        'Revisa una lista entera de RUC de una vez y pasa a Excel la propuesta de compras del SIRE.',
        'Activar por S/ {precio} al mes'),
    ('p15',    30, 'S/ {precio} al mes',  'Haz crecer tu estudio',     15,
        'Haz crecer tu estudio',
        'Vigila el buzón SUNAT de {buzon_clientes} clientes y entérate de cada notificación antes que ellos.',
        'Activar por S/ {precio} al mes'),
    ('p55',    40, 'S/ {precio} al mes',  'Tu cartera bajo control',   55,
        'Tu cartera bajo control',
        'El buzón SUNAT y SUNAFIL de {buzon_clientes} clientes en un solo lugar.',
        'Activar por S/ {precio} al mes')
ON CONFLICT (codigo) DO NOTHING;

INSERT INTO club_plan_limite (plan_codigo, clave, valor) VALUES
    ('gratis', 'nn_distritos', 1),
    ('p5',     'nn_distritos', 2),
    ('p15',    'nn_distritos', 3),
    ('p55',    'nn_distritos', 6),
    ('p15',    'buzon_clientes', 3),
    ('p55',    'buzon_clientes', 15)
ON CONFLICT (plan_codigo, clave) DO NOTHING;

-- {nn_distritos} = total de distritos del plan; {nn_adicionales} = total menos el propio.
INSERT INTO club_plan_herramienta (plan_codigo, herramienta, orden, titulo, beneficio, nota, boton) VALUES
    ('gratis', 'nn',           10, 'Nuevos Negocios',
        'Quiénes se inscribieron en tu distrito este mes, con su actividad y su fecha de inscripción.',
        '', 'Ver mi distrito'),
    ('gratis', 'ficha_ruc',    20, 'Ficha RUC',
        'Sombrea un RUC en cualquier página y mira su ficha al instante',
        'Es una extensión para tu navegador Chrome.', 'Instalar'),
    ('p5',     'nn_distritos', 15, 'Nuevos Negocios en {nn_distritos} distritos',
        'Tu distrito y {nn_adicionales} más de tu provincia. Un Excel por cada uno.',
        '', ''),
    ('p5',     'verificador',  30, 'Verificador masivo de RUC',
        'Pega tu lista de RUC y mira de una vez quién es SSCO, no habido o está de baja.',
        '', 'Verificar ahora'),
    ('p5',     'sire',         40, 'Conversor SIRE',
        'La propuesta de compras del SIRE, en un Excel legible: columnas con nombre, errores marcados y totales.',
        '', 'Convertir ahora'),
    ('p15',    'nn_distritos', 15, 'Nuevos Negocios en {nn_distritos} distritos',
        'Tu distrito y {nn_adicionales} más de tu provincia. Un Excel por cada uno.',
        '', ''),
    ('p15',    'buzon',        50, 'Buzón SUNAT y SUNAFIL',
        'Vigila el buzón SUNAT de {buzon_clientes} clientes. Úsalo para cuidar a los que ya tienes o para ganar uno nuevo.',
        'Para activarlo, tu cliente te da un usuario secundario de SUNAT.', ''),
    ('p55',    'nn_distritos', 15, 'Nuevos Negocios en {nn_distritos} distritos',
        'Tu distrito y {nn_adicionales} más de tu provincia. Un Excel por cada uno.',
        '', ''),
    ('p55',    'buzon',        50, 'Buzón SUNAT y SUNAFIL',
        'Vigila el buzón SUNAT de {buzon_clientes} clientes: toda tu cartera en un solo lugar.',
        'Para activarlo, cada cliente te da un usuario secundario de SUNAT.', '')
ON CONFLICT (plan_codigo, herramienta) DO NOTHING;

INSERT INTO club_config (clave, valor, descripcion) VALUES
    ('oferta_texto',    'Precio congelado mientras mantengas tu suscripción, si entras hasta el 25 de diciembre',
                        'Franja de oferta del portal. Vacío = sin franja.'),
    ('oferta_hasta',    '2026-12-25', 'Último día de la oferta (AAAA-MM-DD, hora de Lima). Pasada la fecha, la franja se oculta sola.'),
    ('gracia_dias',     '7',          'Días de gracia tras el vencimiento: se conserva el acceso y el precio congelado.'),
    ('aviso_dias',      '7',          'Con cuántos días de anticipación se avisa el vencimiento.'),
    ('whatsapp_club',   '967317946',  'WhatsApp del Club (9 dígitos) al que escriben los botones del portal.'),
    ('yape_numero',     '',           'Número de Yape para cobrar los planes. COMPLETAR antes de abrir la pantalla de pago.'),
    ('plin_numero',     '',           'Número de Plin para cobrar los planes. COMPLETAR antes de abrir la pantalla de pago.'),
    ('pago_titular',    '',           'Nombre del titular que verá el socio al pagar por Yape o Plin. COMPLETAR.'),
    ('ficha_ruc_url',   '',           'Enlace de instalación de la extensión Ficha RUC (https://...). Vacío = la tarjeta no aparece.'),
    ('futuro_titulo',   'Sumaremos más beneficios en cada plan, sin subir el precio',
                        'Sección de lo que viene: titular. Vacío = sin sección.'),
    ('futuro_linea',    'Cuando cambien las reglas tributarias, tus herramientas se actualizan sin costo.',
                        'Sección de lo que viene: una línea.')
ON CONFLICT (clave) DO NOTHING;
