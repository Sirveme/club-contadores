-- ============================================================================
-- alter_v19 — Suscripciones del Club: control de acceso, buzon por activar y avisos.
-- Se ejecuta A MANO (PGAdmin) en el esquema public, DESPUES de alter_v18. Idempotente:
-- no pisa valores que ya hayas editado. La app NO lo ejecuta al arrancar.
-- ============================================================================

-- --- 1. Cuantos meses cubre cada periodo pagado (para el historial) ----------
ALTER TABLE club_suscripcion ADD COLUMN IF NOT EXISTS meses int;

-- --- 2. Buzon SUNAT y SUNAFIL: lo que YA esta activado a mano en alerta.pe ---
-- Una fila por socio. El panel compara `clientes` con el limite buzon_clientes de su
-- plan vigente: si el plan da mas, sale en "Buzón por activar"; si da menos (el plan
-- vencio o bajo), sale en "Buzón por retirar".
CREATE TABLE IF NOT EXISTS club_buzon (
    persona_id      uuid PRIMARY KEY REFERENCES personas (id),
    clientes        int  NOT NULL DEFAULT 0 CHECK (clientes >= 0),   -- clientes activados en alerta.pe
    actualizado_en  timestamptz NOT NULL DEFAULT now(),
    actualizado_por uuid REFERENCES personas (id),
    nota            text
);

-- --- 3. Parametros nuevos ----------------------------------------------------
-- {nombre} {plan} {fecha} {precio} se reemplazan al armar el mensaje.
INSERT INTO club_config (clave, valor, descripcion) VALUES
    ('acceso_por_plan',  '0',
        '1 = el Verificador masivo y el Conversor SIRE exigen plan vigente. 0 = siguen abiertos como hoy. Encenderlo cuando el registro con DNI y el cobro ya estén en marcha.'),
    ('aviso_vence_msg',  'Hola {nombre}, te escribimos del Club de Contadores. Tu plan {plan} vence el {fecha}. Para renovarlo son S/ {precio}. ¿Te pasamos los datos de pago?',
        'Mensaje de WhatsApp para avisar un vencimiento desde el panel.'),
    ('aviso_gracia_msg', 'Hola {nombre}, te escribimos del Club de Contadores. Tu plan {plan} venció el {fecha}. Si lo renuevas en estos días conservas tu precio de S/ {precio}. ¿Te pasamos los datos de pago?',
        'Mensaje de WhatsApp para quien ya venció y sigue en días de gracia.')
ON CONFLICT (clave) DO NOTHING;

-- Plin para cobrar los planes (solo si sigue vacio; el Yape y el titular se cargan despues).
UPDATE club_config SET valor = '967317946', actualizado_en = now() WHERE clave = 'plin_numero' AND valor = '';
