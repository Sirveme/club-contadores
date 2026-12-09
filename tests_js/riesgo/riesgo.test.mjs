// node --test tests_js/riesgo/riesgo.test.mjs — reglas del riesgo SSCO (D.Leg. 1532, Informe SUNAT 000010-2026-SUNAT/7T0000).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as R from "../../app/static/js/riesgo-ssco.js";

const fer = R.feriadosDe(JSON.parse(readFileSync(new URL("../../app/static/riesgo/feriados-pe.json", import.meta.url), "utf8")));
const D = { razon_social: "EMPRESA X", resolucion: "RI 094-024-0000001", emision: "2026-09-01", firme: "2026-10-20", publicacion: "2026-11-30" };

test("fechas: formatos y fechas imposibles", () => {
  assert.equal(R.aISO("05/03/2023"), "2023-03-05");
  assert.equal(R.aISO("31/02/2023"), null);
  assert.equal(R.aISO("2023-03-05"), "2023-03-05");
  assert.equal(R.aISO("hola"), null);
  assert.equal(R.aDMY("2026-11-30"), "30/11/2026");
});
test("feriados: 16 de 2026 y Semana Santa", () => {
  const de = (y) => [...fer].filter((f) => f.startsWith(y));
  assert.equal(de("2026").length, 16);
  assert.ok(fer.has("2026-04-02") && fer.has("2026-04-03") && fer.has("2026-12-08") && fer.has("2026-12-09"));
  assert.ok(fer.has("2027-03-25") && fer.has("2027-03-26"));
});
test("dias habiles: no cuenta el dia base, sabados, domingos ni feriados", () => {
  assert.equal(R.sumarHabiles("2026-11-30", 1, fer), "2026-12-01");
  assert.equal(R.sumarHabiles("2026-12-04", 1, fer), "2026-12-07");           // viernes -> lunes
  assert.equal(R.sumarHabiles("2026-12-07", 1, fer), "2026-12-10");           // 8 y 9 de diciembre son feriados
  assert.equal(R.sumarHabiles("2026-11-30", 30, fer), "2027-01-15");          // 25/12 y 1/01 tambien se descuentan
  assert.equal(R.habilesEntre("2026-12-09", "2027-01-15", fer), 25);
});
test("fechas clave del SSCO", () => {
  const f = R.fechasSsco(D, fer);
  assert.equal(f.inicioEfectos, "2026-12-01");
  assert.equal(f.finPublicacion, "2030-11-30");
  assert.equal(f.limiteRevision, "2027-01-15");
  assert.equal(f.retroDesde, "2022-03-20");
});
test("clasificar: las cuatro zonas", () => {
  const hoy = "2026-12-09";
  assert.equal(R.clasificar(null, "10/10/2025", hoy, fer).zona, "fuera_alcance");
  assert.equal(R.clasificar(D, "19/03/2022", hoy, fer).zona, "fuera_alcance");
  assert.equal(R.clasificar(D, "19/03/2022", hoy, fer).no_figura, undefined);
  const retro = R.clasificar(D, "20/03/2022", hoy, fer);
  assert.equal(retro.zona, "retro_vigente"); assert.equal(retro.plazo.restantes, 25); assert.equal(retro.semaforo, "ambar");
  assert.equal(R.clasificar(D, "30/11/2026", hoy, fer).zona, "retro_vigente");   // el dia de la publicacion aun es retroactivo
  assert.equal(R.clasificar(D, "30/11/2026", "2027-01-15", fer).zona, "retro_vigente");   // ultimo dia del plazo
  assert.equal(R.clasificar(D, "30/11/2026", "2027-01-16", fer).zona, "retro_vencido");
  const plenos = R.clasificar(D, "01/12/2026", hoy, fer);
  assert.equal(plenos.zona, "efectos_plenos"); assert.equal(plenos.semaforo, "rojo"); assert.equal(plenos.afecta, true);
  const viejo = { ...D, publicacion: "2022-04-30" };
  const fp = R.clasificar(viejo, "01/06/2022", "2026-12-09", fer);
  assert.equal(fp.zona, "fuera_publicacion"); assert.equal(fp.semaforo, "gris"); assert.equal(fp.afecta, false);
  assert.match(fp.motivo, /no significa que la operación sea segura/);
  assert.equal(R.clasificar(D, "basura", hoy, fer).zona, "sin_fecha");
});
test("lote: IGV afectado separa plazo vigente de ya perdido", () => {
  const lista = { corte: "2026-11-30", ssco: { 20111111111: D } };
  const r = R.evaluarLote([
    { ruc: "20111111111", emision: "05/12/2026", igv: 180 },     // plenos
    { ruc: "20111111111", emision: "01/01/2024", igv: 90 },      // retro vigente
    { ruc: "20222222222", emision: "01/01/2024", igv: 1000 },    // no figura
  ], lista, "2026-12-09", fer);
  assert.equal(r.igvVencidoOPleno, 180); assert.equal(r.igvConPlazo, 90); assert.equal(r.igvAfectado, 270);
  assert.equal(r.porZona.fuera_alcance.n, 1);
});
