-- ============================================================================
-- alter_v20 — Distritos adicionales de Nuevos Negocios (planes de pago).
-- Se ejecuta A MANO (PGAdmin) en el esquema public, DESPUES de alter_v19. Idempotente:
-- no pisa valores que ya hayas editado. La app NO lo ejecuta al arrancar.
--
-- Al existir la tabla club_distrito, la herramienta "Nuevos Negocios en N distritos" se
-- abre sola en los planes que la traen (en menos de un minuto). Para cerrarla sin tocar
-- la base: variable CLUB_DISTRITOS_ABIERTO=0 en Railway.
-- ============================================================================

-- --- 1. Distritos adicionales que eligio cada socio ---------------------------
-- El distrito PROPIO del socio no va aqui: sale de su RUC (accesos.ubigeo).
-- Una fila por eleccion. Quitar un distrito no borra la fila: le pone retirado_en, y esa
-- fecha es la que cuenta para "un cambio al mes".
-- Cuantos puede tener: limite nn_distritos de su plan (club_plan_limite) menos el propio.
-- Si el plan baja o vence, las filas se quedan: la app solo muestra las mas antiguas que
-- quepan en el plan vigente, y vuelven todas si el socio recupera su plan.
CREATE TABLE IF NOT EXISTS club_distrito (
    id          bigserial PRIMARY KEY,
    persona_id  uuid NOT NULL REFERENCES personas (id),
    ubigeo      text NOT NULL CHECK (ubigeo ~ '^[0-9]{6}$'),
    elegido_en  timestamptz NOT NULL DEFAULT now(),
    retirado_en timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_club_distrito_vigente ON club_distrito (persona_id, ubigeo) WHERE retirado_en IS NULL;
CREATE INDEX IF NOT EXISTS ix_club_distrito_persona ON club_distrito (persona_id, elegido_en);

-- --- 2. Parametros -----------------------------------------------------------
INSERT INTO club_config (clave, valor, descripcion) VALUES
    ('distritos_cambio_dias', '30',
        'Cada cuántos días el socio puede quitar o reemplazar sus distritos adicionales. Agregar uno en un cupo libre no cuenta.')
ON CONFLICT (clave) DO NOTHING;

-- --- 3. Boton de la tarjeta "Nuevos Negocios en N distritos" (solo si sigue vacio) ---
UPDATE club_plan_herramienta SET boton = 'Elegir mis distritos', actualizado_en = now()
 WHERE herramienta = 'nn_distritos' AND boton = '';

-- --- 4. Yape para cobrar los planes: el mismo numero del Plin (solo si sigue vacio) ---
-- Lo usara la pantalla de pago. El titular (pago_titular) sigue pendiente.
UPDATE club_config SET valor = '967317946', actualizado_en = now() WHERE clave = 'yape_numero' AND valor = '';
