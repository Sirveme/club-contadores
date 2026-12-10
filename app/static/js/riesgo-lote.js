// Verificador · riesgo SSCO: fechas por RUC y «RUC + fecha de emision» (uno o por lote desde Excel).
// Todo ocurre en el navegador: el servidor solo entrega la relacion SSCO (publica) y los feriados; las fechas y los
// montos del usuario no se envian.
import * as R from "/static/js/riesgo-ssco.js?v=1";

const $ = (id) => document.getElementById(id);
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const SEM = { verde: "verde", ambar: "amarillo", rojo: "rojo", gris: "gris" };
const soles = (n) => (n || 0).toLocaleString("es-PE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const hoyISO = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

let feriadosP = null, listaP = null;
export const cargarFeriados = () => (feriadosP ||= fetch("/static/riesgo/feriados-pe.json?v=1").then((r) => r.json()).then(R.feriadosDe).catch(() => new Set()));
// Un RUC suelto va por su endpoint libre; la relacion completa (varios RUC) es del plan y responde 402 sin el.
const respuestaLista = (r) => r.json().then((d) => {
  if (!d.ok) { const e = new Error(d.error || "sin lista"); if (d.accion === "plan") { e.plan = { url: d.url, boton: d.boton }; } throw e; }
  return d;
});
export const cargarLista = (rucs = []) => {
  const unicos = [...new Set(rucs.filter(Boolean))];
  if (unicos.length <= 1) return fetch(`/api/ssco/ruc/${encodeURIComponent(unicos[0] || "00000000000")}`).then(respuestaLista);
  return (listaP ||= fetch("/api/ssco/lista").then(respuestaLista).catch((e) => { listaP = null; throw e; }));
};
export const mensajeError = (e, fallback) => e && e.plan
  ? `${esc(e.message)}${e.plan.url ? ` <a href="${esc(e.plan.url)}"><b>${esc(e.plan.boton || "Ver el plan")}</b></a>` : ""}`
  : esc((e && e.message) || fallback);

const chip = (zona, texto) => { const s = SEM[R.ZONAS[zona].semaforo]; return `<span class="chip-sem ${s}"><s class="sem ${s}"></s>${esc(texto || R.ZONAS[zona].nombre)}</span>`; };

// Fechas clave de un SSCO (para el detalle de una fila del Verificador).
export function bloqueFechas(detalle, feriados, hoy = hoyISO()) {
  const f = R.fechasSsco(detalle, feriados);
  if (!f.publicacion) return "";
  const p = R.plazoRevision(f, hoy, feriados);
  const plazo = p.estado === "vigente" ? `<b>${R.aDMY(p.limite)}</b> · quedan ${p.restantes} días hábiles`
    : p.estado === "vencido" ? `venció el <b>${R.aDMY(p.limite)}</b>` : "—";
  const fila = (t, v, cl = "") => `<div class="${cl}"><dt>${t}</dt><dd>${v}</dd></div>`;
  return `<dl class="ssco-fechas">
    ${fila("Publicación en la relación", `<b>${R.aDMY(f.publicacion)}</b>`)}
    ${fila("Resolución", esc(f.resolucion || "—") + (f.emisionResolucion ? ` · del ${R.aDMY(f.emisionResolucion)}` : ""))}
    ${fila("Quedó firme", `<b>${R.aDMY(f.firme)}</b>`)}
    ${fila("Inicio de efectos (art. 8)", `${R.aDMY(f.inicioEfectos)} <small>(día siguiente a la publicación)</small>`)}
    ${fila("Retroactivo desde", `${R.aDMY(f.retroDesde)} <small>(comprobantes emitidos hasta la publicación)</small>`)}
    ${fila(`Plazo de revisión (${R.PLAZO_DIAS_HABILES} días hábiles)`, plazo, p.estado === "vigente" ? "ambar" : "")}
    ${fila(`Fin de publicación (${R.ANIOS_PUBLICACION} años)`, R.aDMY(f.finPublicacion))}
  </dl><p class="faint ssco-aviso">${esc(R.AVISO)}</p>`;
}

// --- Lectura de lo pegado / del Excel ---------------------------------------------------------------
const num = (v) => {
  if (typeof v === "number") return v;
  let t = String(v ?? "").replace(/[^\d.,-]/g, "");
  if (!t) return 0;
  const c = t.lastIndexOf(","), p = t.lastIndexOf(".");
  if (c > -1 && p > -1) t = c > p ? t.replace(/\./g, "").replace(",", ".") : t.replace(/,/g, "");
  else if (c > -1) t = /,\d{1,2}$/.test(t) ? t.replace(",", ".") : t.replace(/,/g, "");
  const n = Number(t);
  return Number.isFinite(n) ? n : 0;
};
const fechaDe = (v) => v instanceof Date ? v.toISOString().slice(0, 10) : R.aISO(v);

export function filasDeMatriz(m) {                                  // [[celdas]] -> [{ruc, emision, igv}]
  const n = (x) => String(x ?? "").toLowerCase();
  let col = { ruc: 0, fecha: 1, igv: 2 }, ini = 0;
  const cab = m.findIndex((r) => r.some((c) => /ruc|document/.test(n(c))) && r.some((c) => /fecha|emisi/.test(n(c))));
  if (cab > -1) {
    const r = m[cab];
    const i = (re) => r.findIndex((c) => re.test(n(c)));
    col = { ruc: i(/ruc|document/), fecha: i(/fecha|emisi/), igv: i(/igv|impuesto/) };
    ini = cab + 1;
  }
  return m.slice(ini).map((r) => ({ ruc: String(r[col.ruc] ?? "").replace(/\D/g, ""), emision: fechaDe(r[col.fecha]) || String(r[col.fecha] ?? "").trim(),
    igv: col.igv > -1 ? num(r[col.igv]) : 0 })).filter((f) => f.ruc || f.emision);
}
export const matrizDeTexto = (t) => t.split(/\r?\n/).filter((l) => l.trim()).map((l) => l.includes("\t") ? l.split("\t") : l.includes(";") ? l.split(";") : l.trim().split(/[\s,]+/));

let exceljs = null;
function cargarExcelJS() {
  if (window.ExcelJS) return Promise.resolve(window.ExcelJS);
  return (exceljs ||= new Promise((ok, mal) => {
    const s = document.createElement("script");
    s.src = "/static/vendor/exceljs/4.4.0/exceljs.min.js"; s.onload = () => ok(window.ExcelJS); s.onerror = () => mal(new Error("No se pudo cargar el lector de Excel."));
    document.head.append(s);
  }));
}
const plano = (v) => v === null || v === undefined ? "" : v instanceof Date ? v
  : typeof v === "object" ? (v.result !== undefined ? plano(v.result) : v.richText ? v.richText.map((x) => x.text).join("") : v.text ?? "") : v;
async function matrizDeExcel(buffer) {
  const wb = new (await cargarExcelJS()).Workbook();
  try { await wb.xlsx.load(buffer); } catch (_) { throw new Error("No pudimos abrir ese Excel (¿está dañado o con clave?)."); }
  const ws = wb.worksheets[0]; if (!ws) throw new Error("El Excel no tiene hojas.");
  const m = [];
  ws.eachRow({ includeEmpty: false }, (row) => { const v = []; row.eachCell({ includeEmpty: true }, (c, i) => { v[i - 1] = plano(c.value); }); m.push(v); });
  return m;
}

async function excelResultado(res) {
  const wb = new (await cargarExcelJS()).Workbook();
  const ws = wb.addWorksheet("Riesgo SSCO");
  ws.addRow(["RUC", "Razón social (SSCO)", "Fecha de emisión", "IGV", "Semáforo", "Zona", "Qué significa", "Publicación", "Límite de revisión"]);
  const COL = { verde: "FFD7EFD2", ambar: "FFF7EBC8", rojo: "FFF6D5D1", gris: "FFE3E0DB" };
  for (const f of res.filas) {
    const r = f.riesgo, d = (res.lista.ssco || {})[f.ruc];
    const row = ws.addRow([f.ruc, d ? d.razon_social : "", R.aISO(f.emision) ? R.aDMY(R.aISO(f.emision)) : f.emision, f.igv, r.semaforo.toUpperCase(), r.nombre, r.motivo,
      r.fechas ? R.aDMY(r.fechas.publicacion) : "", r.fechas && r.plazo ? R.aDMY(r.plazo.limite) : ""]);
    row.getCell(5).fill = { type: "pattern", pattern: "solid", fgColor: { argb: COL[r.semaforo] } };
    row.getCell(4).numFmt = "#,##0.00";
  }
  ws.getRow(1).font = { bold: true }; ws.views = [{ state: "frozen", ySplit: 1 }];
  [14, 36, 14, 12, 11, 30, 90, 13, 15].forEach((w, i) => { ws.getColumn(i + 1).width = w; });
  ws.autoFilter = { from: "A1", to: "I1" };
  const wr = wb.addWorksheet("Resumen");
  wr.addRow(["IGV afectado (efectos plenos + retroactivo vencido)", res.igvVencidoOPleno]);
  wr.addRow(["IGV con plazo de revisión vigente (si no pides la revisión)", res.igvConPlazo]);
  wr.addRow(["IGV total afectado", res.igvAfectado]);
  wr.addRow([]); wr.addRow([`Relación SSCO al ${R.aDMY(res.lista.corte)} · cálculo al ${R.aDMY(res.hoy)}`]); wr.addRow([R.AVISO]);
  wr.getColumn(1).width = 70; wr.getColumn(2).width = 16; wr.getColumn(2).numFmt = "#,##0.00";
  return new Blob([await wb.xlsx.writeBuffer()], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
}

async function evaluar(filas) {
  const [lista, fer] = await Promise.all([cargarLista(filas.map((f) => f.ruc)), cargarFeriados()]);
  const hoy = hoyISO();
  return { ...R.evaluarLote(filas, lista, hoy, fer), lista, hoy };
}

function pintar(res) {
  const caja = $("rRiesgo");
  const orden = { rojo: 0, ambar: 1, gris: 2, verde: 3 };
  const filas = res.filas.slice().sort((a, b) => orden[a.riesgo.semaforo] - orden[b.riesgo.semaforo]);
  const zonas = Object.entries(res.porZona).map(([z, v]) => `<li>${chip(z)} <b>${v.n}</b>${v.igv ? ` · IGV ${soles(v.igv)}` : ""}</li>`).join("");
  const unica = res.filas.length === 1;
  const tope = 300;
  caja.innerHTML = `
    <div class="ssco-resumen">
      <div class="ssco-total"><small>IGV total afectado</small><b>S/ ${soles(res.igvAfectado)}</b>
        <span>${soles(res.igvVencidoOPleno)} ya sin crédito fiscal (efectos plenos o plazo vencido) · ${soles(res.igvConPlazo)} aún con plazo de revisión</span></div>
      <ul class="ssco-zonas">${zonas}</ul>
    </div>
    <div class="tabla-wrap"><table class="tabla ssco-tabla"><thead><tr><th>Semáforo</th><th>RUC</th><th>Emisión</th><th class="num">IGV</th><th>Qué significa</th></tr></thead><tbody>
      ${filas.slice(0, tope).map((f) => `<tr><td data-l="Semáforo">${chip(f.riesgo.zona)}</td><td data-l="RUC" class="mono">${esc(f.ruc)}</td>
        <td data-l="Emisión" class="mono">${esc(R.aISO(f.emision) ? R.aDMY(R.aISO(f.emision)) : f.emision)}</td><td data-l="IGV" class="num">${f.igv ? soles(f.igv) : "—"}</td>
        <td data-l="Qué significa">${esc(f.riesgo.motivo)}</td></tr>`).join("")}</tbody></table></div>
    ${filas.length > tope ? `<p class="faint">Mostramos ${tope} de ${filas.length}; el Excel trae todas.</p>` : ""}
    <p class="faint ssco-aviso">Relación SSCO al ${esc(R.aDMY(res.lista.corte))} · ${esc(R.AVISO)}</p>
    ${unica ? "" : `<button type="button" class="btn-sec" id="bRiesgoXlsx">Descargar el resultado en Excel</button>`}`;
  const b = $("bRiesgoXlsx");
  if (b) b.addEventListener("click", async () => {
    const blob = await excelResultado(res);
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `riesgo-ssco-${res.hoy}.xlsx`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  });
}

async function correr(filas) {
  const caja = $("rRiesgo");
  if (!filas.length) { caja.innerHTML = `<div class="msg err">No encontramos filas. Usa columnas RUC, fecha de emisión (DD/MM/AAAA) e IGV.</div>`; return; }
  caja.innerHTML = `<div class="msg">Revisando ${filas.length} fila${filas.length === 1 ? "" : "s"} en tu equipo…</div>`;
  try { pintar(await evaluar(filas)); }
  catch (e) { caja.innerHTML = `<div class="msg err">${mensajeError(e, "No pudimos cargar la relación SSCO.")}</div>`; }
}

export function montar() {
  const f = $("fRiesgo"); if (!f) return;
  f.addEventListener("submit", (e) => {
    e.preventDefault();
    const ruc = $("rgRuc").value.replace(/\D/g, ""), emision = R.aISO($("rgFecha").value) || $("rgFecha").value.trim();
    correr([{ ruc, emision, igv: num($("rgIgv").value) }]);
  });
  $("rgArchivo").addEventListener("change", async (e) => {
    const a = e.target.files[0]; if (!a) return;
    try { await correr(filasDeMatriz(await matrizDeExcel(await a.arrayBuffer()))); }
    catch (x) { $("rRiesgo").innerHTML = `<div class="msg err">${mensajeError(x, "No pudimos evaluar la lista.")}</div>`; }
    e.target.value = "";
  });
  $("rgPegar").addEventListener("click", () => correr(filasDeMatriz(matrizDeTexto($("rgTexto").value))));
}
