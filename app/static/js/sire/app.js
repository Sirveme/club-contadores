// Conversor SIRE · pantalla (modo local). Lee el archivo EN EL NAVEGADOR: no se sube a ninguna parte.
// Los textos del archivo se pintan siempre con textContent (nunca como HTML).
import * as M from "./motor.js?v=6";
import * as S from "/static/js/riesgo-ssco.js?v=1";

const $ = id => document.getElementById(id);
const CAP = JSON.parse(document.currentScript?.dataset.capacidades || document.querySelector("script[data-capacidades]")?.dataset.capacidades || "{}");
const POR_PAGINA = 200;
let spec = null, estado = null, filtro = "todos", pagina = 0, abierta = null;

function el(tag, props = {}, ...hijos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") e.className = v; else if (k === "texto") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
  }
  for (const h of hijos.flat(Infinity)) if (h !== null && h !== undefined && h !== false && h !== "") e.append(h);
  return e;
}
// --- Modo video: enmascara RUC y razones sociales SOLO a la vista (CSS); el dato real sigue ahi ------
const tapa = (real, puntos) => [el("span", { class: "tapa", texto: real }), el("span", { class: "puntos", "aria-hidden": "true", texto: puntos })];
const R = ruc => !ruc ? "" : el("span", { class: "m" }, ruc.slice(0, 2), tapa(ruc.slice(2), "•".repeat(Math.max(0, ruc.length - 2))));
const N = nom => !nom ? "" : el("span", { class: "m" }, nom.slice(0, 2), tapa(nom.slice(2), "•".repeat(Math.min(12, Math.max(0, nom.length - 2)))));
const conRucs = texto => String(texto).split(/(?<!\d)(\d{11})(?!\d)/).map((x, i) => i % 2 ? R(x) : x);   // RUC dentro de un texto
const CAMPOS_RUC = new Set([1, 13]), CAMPOS_NOMBRE = new Set([2, 14]), CAMPOS_CAR = new Set([4, 37]);
const valorCampo = (n, v) => !v ? "—" : CAMPOS_RUC.has(n) ? R(v) : CAMPOS_NOMBRE.has(n) ? N(v) : CAMPOS_CAR.has(n) && /^\d{11}/.test(v) ? [R(v.slice(0, 11)), v.slice(11)] : v;
const MASC = "sire.mascara";
function mascara(on) {
  document.documentElement.toggleAttribute("data-mascara", on);
  $("bMascara").setAttribute("aria-pressed", String(on));
  try { if (on) localStorage.setItem(MASC, "1"); else localStorage.removeItem(MASC); } catch (_) { /* sin almacenamiento */ }
}
let mascaraInicial = false;
try { mascaraInicial = localStorage.getItem(MASC) === "1"; } catch (_) { /* nada */ }

const msg = (texto, tipo = "info") => $("msg").replaceChildren(el("div", { class: "msg " + tipo, texto }));
const nombreCampo = n => (spec.estructuras.rce_propuesta.campos.find(c => c.n === n) || {}).nombre || `Campo ${n}`;
const montoTxt = v => { const c = M.centimos(v || "0"); return c === null ? (v || "") : M.soles(c); };

async function cargarSpec() {
  if (!spec) spec = await (await fetch("/static/sire/sire-spec.json?v=5", { cache: "no-cache" })).json();
  return spec;
}

// --- Entrada de archivos -------------------------------------------------------------------------
async function leer(archivos) {
  $("estadoTxt").textContent = "Leyendo…";
  try {
    await cargarSpec();
    let propuesta = null, resumen = null;
    const excel = archivos.find(a => /\.xlsx$/i.test(a.name));
    if (excel) {                                      // el Excel del conversor (corregido) o la plantilla llena
      const { leerExcel } = await import("./excel.js?v=7");
      const t = M.filasDeTabla(await leerExcel(await excel.arrayBuffer()), spec);
      return cargarFilas(t.filas, t.avisos, { nombre: excel.name, origen: excel.name, codificacion: "Excel" });
    }
    for (const a of archivos) {
      const bytes = new Uint8Array(await a.arrayBuffer());
      const piezas = /\.zip$/i.test(a.name) || (bytes[0] === 0x50 && bytes[1] === 0x4b) ? await M.descomprimir(bytes) : [{ nombre: a.name, data: bytes }];
      for (const p of piezas) {
        const { texto, codificacion } = M.decodificar(p.data);
        const primera = texto.split(/\r?\n/, 1)[0] || "";
        if (/^tipo de documento\|/i.test(primera)) resumen = { nombre: p.nombre, texto };
        else if (!propuesta) propuesta = { nombre: p.nombre, texto, codificacion, origen: a.name };
      }
    }
    if (!propuesta) throw new Error(resumen ? "Ese es el resumen: sube también la propuesta (el ZIP o el TXT con el detalle)." : "No encontramos una propuesta en lo que subiste.");
    const r = M.procesar(propuesta.texto, spec);
    estado = { ...r, propuesta, resumen, corregidas: 0, editados: new Set(), reubicadas: 0 };
    filtro = "todos"; pagina = 0; abierta = null;
    pintar();
    $("msg").replaceChildren();
  } catch (e) {
    $("resultado").hidden = true;
    zona.classList.add("inicio");
    msg(e.message || "No pudimos leer el archivo.", "err");
  } finally { $("estadoTxt").textContent = "Listo"; }
}
// Filas que no vienen de la propuesta (Excel o tabla pegada): mismo motor, mismas reglas.
function cargarFilas(filas, avisos, propuesta) {
  estado = { ...M.desdeFilas(filas, spec, avisos), propuesta, resumen: null, corregidas: 0, editados: new Set(), reubicadas: 0 };
  filtro = "todos"; pagina = 0; abierta = null;
  pintar();
  $("msg").replaceChildren();
}
$("bPegado").addEventListener("click", async () => {
  try {
    await cargarSpec();
    const t = M.filasDeTabla(M.tablaDePegado($("pegado").value), spec);
    cargarFilas(t.filas, t.avisos, { nombre: "tabla pegada", origen: "tabla pegada", codificacion: "Excel (pegado)" });
  } catch (e) { $("resultado").hidden = true; msg(e.message || "No pudimos leer lo pegado.", "err"); }
});
$("bPlantilla").addEventListener("click", async () => {
  try {
    await cargarSpec();
    const { generarExcel } = await import("./excel.js?v=7");
    const vacio = { filas: [], hallazgos: [], avisos: [], totales: M.totales([], spec), propuesta: { nombre: "plantilla-compras-sire" }, perfil: {} };
    bajar(await generarExcel(vacio, spec, { plantilla: true }), "plantilla-compras-sire.xlsx");
  } catch (e) { msg("No pudimos armar la plantilla: " + (e.message || e), "err"); }
});
function bajar(blob, nombre) {
  const a = el("a", { href: URL.createObjectURL(blob), download: nombre });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}

const zona = $("zona"), entrada = $("archivo");
entrada.addEventListener("change", () => entrada.files.length && leer([...entrada.files]));
zona.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); entrada.click(); } });
["dragenter", "dragover"].forEach(t => zona.addEventListener(t, e => { e.preventDefault(); zona.classList.add("encima"); }));
["dragleave", "drop"].forEach(t => zona.addEventListener(t, e => { e.preventDefault(); zona.classList.remove("encima"); }));
zona.addEventListener("drop", e => e.dataTransfer.files.length && leer([...e.dataTransfer.files]));

// --- Pintar resultado -----------------------------------------------------------------------------
function recalcular() {
  estado.hallazgos = M.validar(estado.filas, spec);
  estado.totales = M.totales(estado.filas, spec);
  estado.comas = M.detectarComas(estado.filas, spec.estructuras.rce_propuesta);
}
function porFila() {
  const m = new Map();
  for (const h of estado.hallazgos) { if (!m.has(h.fila)) m.set(h.fila, []); m.get(h.fila).push(h); }
  return m;
}

// --- Jerarquia: naranja = "aca actuas"; gris = solo lectura -------------------------------------------
function accion(seccion, tag, texto) {
  $(seccion).classList.toggle("sire-actua", !!texto);
  $(seccion).classList.toggle("sire-lee", !texto);
  $(tag).hidden = !texto; $(tag).textContent = texto || "";
}
// Guia: el siguiente paso se resalta un momento, la primera vez que se ve en pantalla (no permanente).
let guiaObs = null;
function guiar(objetivo) {
  guiaObs?.disconnect(); guiaObs = null;
  document.querySelectorAll(".sire-guia").forEach(x => x.classList.remove("sire-guia"));
  if (!objetivo || !("IntersectionObserver" in window)) return;
  guiaObs = new IntersectionObserver(([e]) => {
    if (!e.isIntersecting) return;
    guiaObs.disconnect(); guiaObs = null;
    objetivo.classList.add("sire-guia");
    objetivo.addEventListener("animationend", () => objetivo.classList.remove("sire-guia"), { once: true });
  }, { threshold: 0.6 });
  guiaObs.observe(objetivo);
}

// Repinta todo sin volver a guiar (despues de corregir, editar o reubicar).
const refrescar = () => { recalcular(); pintar({ guia: false }); };
function pintar({ guia = true } = {}) {
  $("resultado").hidden = false;
  zona.classList.remove("inicio");
  const f0 = estado.filas[0]?.c || {};
  const errores = estado.hallazgos.filter(h => h.nivel === "error").length, adv = estado.hallazgos.length - errores;
  $("fxVal").replaceChildren(el("span", { class: "q", texto: "=" }), "SIRE(", conRucs(estado.propuesta.nombre), "; compras)");
  $("resNombre").replaceChildren(...conRucs(estado.propuesta.origen !== estado.propuesta.nombre ? `${estado.propuesta.origen} → ${estado.propuesta.nombre}` : estado.propuesta.nombre));
  const dato = (dt, dd, clase = "") => el("div", {}, el("dt", { texto: dt }), el("dd", { class: clase }, dd));
  $("resDatos").replaceChildren(
    dato("RUC del generador", f0[1] ? R(f0[1]) : "—", "mono"), dato("Periodo", f0[3] ? `${f0[3].slice(4)}/${f0[3].slice(0, 4)}` : "—", "mono"),
    dato("Comprobantes", String(estado.filas.length), "mono"),
    dato("Errores", String(errores), errores ? "rojo" : "verde"), dato("Advertencias", String(adv), adv ? "amarillo" : "verde"),
    dato("Codificación", estado.propuesta.codificacion), dato("Monedas", estado.totales.monedas.join(", ") || "—"));
  pintarCorrecciones();
  pintarActividad(f0[1]);
  pintarTotales();
  pintarSsco();
  pintar621();
  pintarDetalle();
  pintarReemplazo();
  if (guia) guiar(errores ? document.querySelector('.ver-filtros button[data-f="error"]') : perfil.noGravadas == null ? $("perfil") : null);
}

function pintarCorrecciones() {
  const bloques = [];
  const comas = estado.comas.filter(h => h.sugerido != null);
  if (comas.length) {
    const dudosos = comas.filter(h => h.dudoso).length;
    bloques.push(el("div", { class: "msg err" },
      el("b", { texto: `Encontramos ${comas.length} monto${comas.length === 1 ? "" : "s"} con coma (${comas[0].valor} → ${comas[0].sugerido}). ` }),
      "El formato pide punto decimal y sin separador de miles. ",
      dudosos ? `${dudosos} no se pudieron confirmar: revísalos después. ` : "",
      el("button", { type: "button", class: "btn-ver", texto: `Corregir ${comas.length === 1 ? "el monto" : `los ${comas.length} montos`}`, onclick: () => {
        M.aplicarComas(estado.filas, comas); estado.corregidas += comas.length; refrescar(); } }),
      el("ul", {}, comas.slice(0, 5).map(h => el("li", {}, `Fila ${h.fila}, ${nombreCampo(h.campo)}: `, el("code", { texto: h.valor }), " → ", el("code", { texto: h.sugerido }),
        h.razon ? ` (${h.razon})` : "")))));
  }
  const raros = estado.comas.filter(h => h.sugerido == null);
  if (raros.length) bloques.push(el("div", { class: "msg err", texto: `${raros.length} monto(s) con un formato que no reconocemos (por ejemplo «${raros[0].valor}» en la fila ${raros[0].fila}): corrígelos en el Excel.` }));
  if (estado.corregidas) bloques.push(el("div", { class: "msg info", texto: `Corregiste ${estado.corregidas} monto(s) de coma a punto.` }));
  // Avisos contables (p. ej. tipo 30): a la vista. Ajustes tecnicos de lectura: colapsados.
  const TECNICOS = new Set(["limpieza", "generador", "estructura"]);
  for (const a of estado.avisos.filter(a => !TECNICOS.has(a.tipo))) bloques.push(el("div", { class: "msg info" }, conRucs(a.msg)));
  const tec = estado.avisos.filter(a => TECNICOS.has(a.tipo)), s = tec.length === 1 ? "" : "s";
  if (tec.length) bloques.push(el("details", { class: "sire-tecnicos" },
    el("summary", {}, el("span", { class: "chip-sem verde" }, el("s", { class: "sem verde" }), `✓ ${tec.length} ajuste${s} técnico${s} aplicado${s}`),
      el("span", { class: "faint", texto: " · de lectura del archivo, no contables" })),
    el("ol", {}, tec.map(a => el("li", {}, a.tipo === "generador" && a.variantes
      ? [`El nombre del generador aparece de ${a.variantes.length} formas distintas (es normal en la propuesta): `, a.variantes.flatMap((v, i) => i ? [" · ", N(v)] : [N(v)]), "."]
      : a.msg)))));
  accion("pCorr", "tagCorr", comas.length ? `${comas.length} por corregir` : "");
  $("pCorr").hidden = !bloques.length;
  $("corr").replaceChildren(el("div", { class: "sire-corr" }, bloques));
}

function pintarTotales() {
  const t = estado.totales, cols = t.conMonto.length ? t.conMonto : [25];
  const cab = el("tr", {}, el("th", { texto: "Tipo de comprobante" }), t.monedas.length > 1 ? el("th", { texto: "Moneda" }) : null,
    el("th", { class: "num", texto: "Comprobantes" }), cols.map(c => el("th", { class: "num", texto: nombreCampo(c) })));
  const filas = t.porTipo.map(g => el("tr", {}, el("td", { texto: `${g.tipo} · ${g.nombre}` }), t.monedas.length > 1 ? el("td", { class: "mono", texto: g.moneda }) : null,
    el("td", { class: "num", texto: String(g.n) }), cols.map(c => el("td", { class: "num", texto: M.soles(g.montos[c]) }))));
  const tot = el("tr", { class: "total" }, el("td", { texto: "Total" }), t.monedas.length > 1 ? el("td", { texto: "" }) : null,
    el("td", { class: "num", texto: String(t.total.n) }), cols.map(c => el("td", { class: "num", texto: M.soles(t.total.montos[c]) })));
  $("tot").replaceChildren(el("thead", {}, cab), el("tbody", {}, filas, tot));
  $("totNota").textContent = `Solo las columnas con monto · ${t.monedas.length > 1 ? "por moneda, sin convertir" : "en " + (t.monedas[0] || "PEN")}`;
  const caja = $("cuadre");
  if (!estado.resumen) { caja.replaceChildren(el("p", { class: "faint sire-cuadre", texto: "Sube también el TXT del resumen y comprobamos que estos totales cuadren con él." })); return; }
  try {
    const c = M.compararResumen(estado.resumen.texto, t, spec);
    caja.replaceChildren(c.cuadra
      ? el("div", { class: "msg info sire-cuadre" }, el("span", { class: "chip-sem verde" }, el("s", { class: "sem verde" }), "Cuadra con el resumen"), ` · comprobantes y montos iguales (${estado.resumen.nombre}).`)
      : el("div", { class: "msg err sire-cuadre" }, el("b", { texto: "No cuadra con el resumen. " }),
          el("ul", {}, c.diferencias.slice(0, 8).map(d => el("li", { texto: `${d.tipo} · ${d.campo}: resumen ${d.centimos ? M.soles(d.resumen) : d.resumen}, archivo ${d.centimos ? M.soles(d.nuestro) : d.nuestro}` })))));
  } catch (e) { caja.replaceChildren(el("div", { class: "msg err sire-cuadre", texto: e.message })); }
}

// --- Proveedores SSCO (riesgo del IGV) ----------------------------------------------------------------
// La relacion SSCO (publica) viaja AL navegador y el cruce se hace aqui: ningun RUC, fecha ni monto de tus compras sale de tu equipo.
let baseSsco = null;
const cargarBaseSsco = () => baseSsco ||= Promise.all([
  fetch("/api/ssco/lista").then(r => r.json()), fetch("/static/riesgo/feriados-pe.json?v=1").then(r => r.json())])
  .then(([lista, fer]) => lista.ok ? { lista, feriados: S.feriadosDe(fer) } : Promise.reject(new Error(lista.error || "sin lista")))
  .catch(e => { baseSsco = null; throw e; });
const hoyLocal = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

export function cruzarSsco(filas, base, hoy) {
  const marcadas = [];
  for (const f of filas) {
    const c = f.c, ruc = c[12] === "6" ? String(c[13] || "").trim() : "";
    const d = /^\d{11}$/.test(ruc) ? S.detalleDe(base.lista, ruc) : null;
    if (!d) continue;
    const tc = !c[26] || c[26] === "PEN" ? 1 : Number(c[27]) || 0;
    const igv = Math.round(((M.centimos(c[16] || "0") ?? 0) + (M.centimos(c[18] || "0") ?? 0) + (M.centimos(c[20] || "0") ?? 0)) * tc);
    marcadas.push({ n: f.n, ruc, razon: d.razon_social || c[14], emision: c[5], igv, riesgo: S.clasificar(d, c[5], hoy, base.feriados) });
  }
  const afecta = marcadas.filter(m => m.riesgo.afecta);
  return { marcadas, corte: base.lista.corte, hoy, igvEnRiesgo: afecta.reduce((t, m) => t + m.igv, 0),
    igvConPlazo: marcadas.filter(m => m.riesgo.zona === "retro_vigente").reduce((t, m) => t + m.igv, 0),
    porFila: new Map(marcadas.map(m => [m.n, m])) };
}

function pintarSsco() {
  const caja = $("ssco"), pan = $("pSsco");
  const mia = estado;
  if (mia.ssco) { dibujarSsco(); return; }
  cargarBaseSsco().then(base => {
    if (estado !== mia) return;                                   // ya cargaron otro archivo
    mia.ssco = cruzarSsco(mia.filas, base, hoyLocal());
    dibujarSsco(); pintarDetalle();
  }).catch(() => { if (estado === mia) { pan.hidden = false; caja.replaceChildren(el("p", { class: "faint", texto: "No pudimos cargar la relación SSCO ahora; el resto del conversor no se afecta." })); } });
}
function dibujarSsco() {
  const s = estado.ssco, pan = $("pSsco");
  pan.hidden = !s.marcadas.length;
  if (!s.marcadas.length) return;
  $("tagSsco").textContent = `${s.marcadas.length} comprobante${s.marcadas.length === 1 ? "" : "s"}`; $("tagSsco").hidden = false;
  const porProv = new Map();
  for (const m of s.marcadas) { if (!porProv.has(m.ruc)) porProv.set(m.ruc, { razon: m.razon, n: 0, igv: 0, zonas: new Set() }); const g = porProv.get(m.ruc); g.n++; g.igv += m.igv; g.zonas.add(m.riesgo.zona); }
  const sem = z => ({ verde: "verde", ambar: "amarillo", rojo: "rojo", gris: "gris" })[S.ZONAS[z].semaforo];
  const chips = zonas => [...zonas].map(z => el("span", { class: "chip-sem " + sem(z) }, el("s", { class: "sem " + sem(z) }), S.ZONAS[z].nombre));
  $("ssco").replaceChildren(
    el("div", { class: "msg err sire-cuadre" }, el("b", { texto: `IGV en riesgo: S/ ${M.soles(s.igvEnRiesgo)}. ` }),
      `Tus compras incluyen proveedores de la relación SSCO (al ${S.aDMY(s.corte)}).`, s.igvConPlazo ? ` De ese IGV, S/ ${M.soles(s.igvConPlazo)} aún está dentro del plazo de revisión.` : ""),
    el("div", { class: "tabla-wrap" }, el("table", { class: "tabla" },
      el("thead", {}, el("tr", {}, ["Proveedor", "Comprobantes", "IGV", "Zona"].map((t, i) => el("th", { class: i === 1 || i === 2 ? "num" : "", texto: t })))),
      el("tbody", {}, [...porProv.entries()].map(([ruc, g]) => el("tr", {}, el("td", {}, el("span", { class: "mono" }, R(ruc)), " ", N(g.razon)),
        el("td", { class: "num", texto: String(g.n) }), el("td", { class: "num", texto: M.soles(g.igv) }), el("td", {}, chips(g.zonas))))))),
    el("p", { class: "faint", texto: "Zonas: efectos plenos (emitido después de la publicación), retroactivo con plazo de revisión vigente o vencido (30 días hábiles desde la publicación), fuera de alcance (antes del 20/03/2022) y fuera del plazo de publicación. El cruce se hizo en tu equipo." }),
    el("p", { class: "faint", texto: S.AVISO }));
}

// --- Actividad / marcas del generador ---------------------------------------------------------------
// Lo unico que sale del navegador: el RUC del generador (sin montos ni fechas). No se guarda cual fue.
const actividades = new Map();
async function pintarActividad(ruc) {
  const caja = $("actividad");
  if (!ruc || !M.rucValido(ruc)) { caja.replaceChildren(); return; }
  if (!actividades.has(ruc)) {
    caja.replaceChildren(el("span", { class: "faint", texto: "Buscando la actividad del generador…" }));
    actividades.set(ruc, fetch("/api/sire/actividad", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ruc }), cache: "no-store" })
      .then(r => r.json()).catch(() => ({ ok: false })));
  }
  const d = await actividades.get(ruc);
  if (estado?.filas[0]?.c[1] !== ruc) return;                     // ya cargaron otro archivo
  if (!d.ok) { caja.replaceChildren(el("span", { class: "faint", texto: "No pudimos ver la actividad del generador ahora." })); actividades.delete(ruc); return; }
  const vigentes = d.marcas.filter(m => !m.historico);
  const etiquetas = [...d.sectores, ...vigentes.filter(m => !m.sector).map(m => m.nombre)];
  caja.replaceChildren(el("button", { type: "button", class: "sire-chip" + (vigentes.some(m => m.tipo === "riesgo") ? " riesgo" : ""), onclick: () => abrirFicha(d, ruc) },
    el("small", { texto: "Actividad / marcas detectadas" }), el("b", { texto: etiquetas.length ? etiquetas.join(" · ") : "Ninguna marca especial" }),
    el("span", { class: "faint", texto: "Ver ficha →" })));
}
function abrirFicha(d, ruc) {
  const fecha = iso => iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : "";
  const grupo = m => el("div", { class: "sire-marca" + (m.tipo === "riesgo" ? " riesgo" : "") + (m.historico ? " historico" : "") },
    el("div", {}, el("b", { texto: m.nombre }), m.sector ? el("span", { class: "sire-sector", texto: m.sector }) : null,
      m.desde ? el("span", { class: "faint", texto: ` · desde ${fecha(m.desde)}` }) : null, m.historico ? el("span", { class: "faint", texto: " · lista antigua" }) : null),
    m.notas.length ? el("ul", {}, m.notas.map(n => el("li", { texto: n }))) : null);
  $("fichaCuerpo").replaceChildren(
    el("p", { class: "faint" }, "RUC del generador ", el("span", { class: "mono" }, R(ruc)), d.datos_al ? ` · datos al ${d.datos_al}` : ""),
    d.marcas.length ? el("div", { class: "sire-marcas" }, d.marcas.map(grupo)) : el("p", { texto: "No figura en ninguna de las listas que revisamos: sin particularidades especiales que mostrar." }),
    el("div", { class: "sire-pronto" }, el("b", { texto: "Correcciones automáticas de tu sector" }), el("span", { class: "faint", texto: " — pronto" })),
    el("p", { class: "faint", texto: "Texto informativo: no reemplaza tu revisión. Solo consultamos el RUC, sin montos ni fechas; no guardamos qué RUC consultas." }));
  $("ficha").showModal();
}
$("fichaCerrar").addEventListener("click", () => $("ficha").close());
$("ficha").addEventListener("click", e => { if (e.target === $("ficha")) $("ficha").close(); });
$("bMascara").addEventListener("click", () => mascara(!document.documentElement.hasAttribute("data-mascara")));
mascara(mascaraInicial);

// --- Destino de las compras y casillas del 621 ------------------------------------------------------
// El perfil solo vive en este navegador (comodidad): no se envía a ninguna parte.
let perfil = {};
try { perfil = JSON.parse(localStorage.getItem("sire.perfil") || "{}") || {}; } catch (_) { perfil = {}; }
const PREGUNTAS = [
  { k: "noGravadas", q: "¿En los últimos 12 meses tuviste ventas no gravadas (exoneradas o inafectas, sin contar exportaciones)?", op: [["si", "Sí"], ["no", "No"]] },
  { k: "exporta", q: "¿Exportas?", op: [[true, "Sí"], [false, "No"]] },
];
function pintar621() {
  $("perfil").replaceChildren(...PREGUNTAS.map(p => el("div", { class: "ver-filtros sire-perfil" }, el("span", { texto: p.q }),
    p.op.map(([v, t]) => el("button", { type: "button", "data-p": p.k, "aria-pressed": String(perfil[p.k] === v), texto: t, onclick: () => {
      perfil[p.k] = perfil[p.k] === v ? null : v;
      try { localStorage.setItem("sire.perfil", JSON.stringify(perfil)); } catch (_) { /* sin almacenamiento: igual funciona */ }
      pintar621(); } })))));
  const av = M.avisosDestino(estado.filas, spec, perfil);
  $("destino").replaceChildren(...(av.length ? av : [{ nivel: "info", msg: perfil.noGravadas == null
    ? "Responde la primera pregunta y revisamos si el destino de tus compras (casillas 107, 110 o 113) calza con tu caso." : "El destino de tus compras calza con lo que indicaste." }])
    .map(a => el("div", { class: "msg " + (a.nivel === "advertencia" ? "err" : "info") }, el("span", { texto: a.msg }),
      a.fundamento ? el("small", { class: "sire-fund", texto: "Fundamento: " + a.fundamento }) : null)));
  const k = M.casillas621(estado.filas, spec), con = k.casillas.filter(c => c.centimos !== 0);
  $("f621").replaceChildren(el("thead", {}, el("tr", {}, el("th", { class: "num", texto: "Casilla" }), el("th", { texto: "Concepto" }),
    el("th", { texto: "Viene del campo" }), el("th", { class: "num", texto: "Monto" }))),
    el("tbody", {}, (con.length ? con : k.casillas.slice(0, 1)).map(c => el("tr", {}, el("td", { class: "num", texto: String(c.c) }), el("td", { texto: c.nombre }),
      el("td", { class: "mono", texto: `${c.campo}${c.origen === "importaciones" ? " (importaciones)" : ""}` }), el("td", { class: "num", texto: M.soles(c.centimos) })))));
  $("f621Nota").textContent = "El Formulario 621 precarga estas casillas desde tu registro y son editables; el IGV de las casillas 108, 111, 115 y 117 lo recalcula el formulario con la tasa." +
    (k.convertidos ? ` ${k.convertidos} comprobante(s) en otra moneda se convirtieron con su propio tipo de cambio.` : "");
}

function pintarDetalle() {
  const pf = porFila();
  const nivel = n => { const hs = pf.get(n) || []; return hs.some(h => h.nivel === "error") ? "error" : hs.length ? "advertencia" : ""; };
  const todas = estado.filas, conErr = todas.filter(f => nivel(f.n) === "error"), conAdv = todas.filter(f => nivel(f.n) === "advertencia");
  $("nTodos").textContent = todas.length; $("nErr").textContent = conErr.length; $("nAdv").textContent = conAdv.length;
  accion("pDet", "tagDet", conErr.length ? `${conErr.length} por corregir` : "");
  document.querySelectorAll(".ver-filtros button[data-f]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.f === filtro)));
  const lista = filtro === "error" ? conErr : filtro === "advertencia" ? conAdv : todas;
  const paginas = Math.max(1, Math.ceil(lista.length / POR_PAGINA));
  pagina = Math.min(pagina, paginas - 1);
  const vista = lista.slice(pagina * POR_PAGINA, (pagina + 1) * POR_PAGINA);
  const cab = el("tr", {}, ["#", "Tipo", "Serie-Número", "Emisión", "Proveedor", "Base imp.", "IGV", "No gravadas", "Total", "Moneda", "Observaciones"]
    .map((t, i) => el("th", { class: i === 0 ? "n" : i >= 5 && i <= 8 ? "num" : "", texto: t })));
  const cuerpo = [];
  for (const f of vista) {
    const c = f.c, hs = pf.get(f.n) || [], nv = nivel(f.n);
    const bi = (M.centimos(c[15] || "0") ?? 0) + (M.centimos(c[17] || "0") ?? 0) + (M.centimos(c[19] || "0") ?? 0);
    const igv = (M.centimos(c[16] || "0") ?? 0) + (M.centimos(c[18] || "0") ?? 0) + (M.centimos(c[20] || "0") ?? 0);
    const e = hs.filter(h => h.nivel === "error").length, a = hs.length - e, esta = abierta === f.n;
    const marca = esta ? el("span", { class: "sire-estado edicion", texto: "en edición" })
      : filaEditada(f.n) ? el("span", { class: "sire-estado editada", texto: "editada ✓" }) : null;
    cuerpo.push(el("tr", { class: "fila " + nv + (esta ? " abierta" : ""), tabindex: "0", "data-fila": String(f.n), "aria-expanded": String(esta),
        title: esta ? "Cerrar esta fila" : "Ver todos los campos", onclick: () => abrir(f.n),
        onkeydown: ev => { if (ev.key === "Enter") abrir(f.n); } },
      el("td", { class: "n", texto: String(f.n) }), el("td", { class: "mono", texto: c[7] }), el("td", { class: "mono", texto: `${c[8]}-${c[10]}` }),
      el("td", { class: "mono", texto: c[5] }), el("td", {}, el("span", { class: "mono" }, R(c[13])), " ", N(c[14])),
      el("td", { class: "num", texto: M.soles(bi) }), el("td", { class: "num", texto: M.soles(igv) }), el("td", { class: "num", texto: montoTxt(c[21]) }),
      el("td", { class: "num", texto: montoTxt(c[25]) }), el("td", { class: "mono", texto: c[26] }),
      el("td", { class: "obs" }, e ? el("span", { class: "e", texto: `${e} error${e === 1 ? "" : "es"}` }) : null, e && a ? " · " : null,
        a ? el("span", { class: "a", texto: `${a} advertencia${a === 1 ? "" : "s"}` }) : null, !hs.length && !marca && !estado.ssco?.porFila.has(f.n) ? "—" : null, marca,
        estado.ssco?.porFila.has(f.n) ? el("span", { class: "sire-ssco-chip " + estado.ssco.porFila.get(f.n).riesgo.semaforo, title: estado.ssco.porFila.get(f.n).riesgo.motivo,
          texto: `SSCO · ${estado.ssco.porFila.get(f.n).riesgo.nombre}` }) : null)));
    if (esta) cuerpo.push(el("tr", { class: "detalle" }, el("td", { colspan: "11" }, detalleFila(f, hs))));
  }
  $("det").classList.toggle("editando", vista.some(f => f.n === abierta));
  if (!vista.length) cuerpo.push(el("tr", {}, el("td", { colspan: "11", class: "faint", texto: filtro === "todos" ? "El archivo no trae comprobantes." : "Ninguno. ✓" })));
  $("det").replaceChildren(el("thead", {}, cab), el("tbody", {}, cuerpo));
  $("detNota").textContent = "Toca una fila para ver todos sus campos y corregirlos";
  $("pag").replaceChildren(paginas > 1 ? [
    el("button", { type: "button", class: "btn-sec", texto: "← Anteriores", onclick: () => { cerrar(); pagina--; pintarDetalle(); }, ...(pagina === 0 ? { disabled: "" } : {}) }),
    el("span", { texto: `Página ${pagina + 1} de ${paginas}` }),
    el("button", { type: "button", class: "btn-sec", texto: "Siguientes →", onclick: () => { cerrar(); pagina++; pintarDetalle(); }, ...(pagina >= paginas - 1 ? { disabled: "" } : {}) })] : []);
}

// --- Fila en edicion: cual es, siempre a la vista, y como quedo al salir -------------------------------
// "foto" = la fila tal como estaba al entrar: al salir se compara para decir "editada" o "sin cambios".
let foto = null;
const filaN = n => estado.filas.find(f => f.n === n);
const filaEditada = n => [...estado.editados].some(k => k.startsWith(n + ":"));
// Al pasar directo de una fila a otra, un solo aviso con las dos: como quedo la que sale y cual entra.
function abrir(n) {
  const otra = abierta !== n, salio = cerrar(false);
  if (otra) { abierta = n; foto = JSON.stringify(filaN(n).c); }
  avisoFila([salio, otra && [n, "edicion"]].filter(Boolean));
  pintarDetalle();
  if (abierta != null) $("det").querySelector(`tr[data-fila="${abierta}"]`)?.focus({ preventScroll: true });
}
function cerrar(avisar = true) {
  if (abierta == null) return null;
  const f = filaN(abierta), salio = [abierta, f && JSON.stringify(f.c) !== foto ? "editada" : "igual"];
  abierta = null; foto = null;
  if (avisar) avisoFila([salio]);
  return salio;
}
const AVISOS = { edicion: "en edición", editada: "editada ✓", igual: "sin cambios" };
let toastReloj = 0;
function avisoFila(estados) {
  if (!estados.length) return;
  const t = $("toastFila"), ultimo = estados[estados.length - 1][1];
  t.className = "sire-toast " + ultimo;
  t.replaceChildren(...estados.map(([n, cual]) => el("div", { class: cual }, el("b", { texto: `Fila ${n}` }), ` — ${AVISOS[cual]}`)));
  t.hidden = false;
  clearTimeout(toastReloj); toastReloj = setTimeout(() => { t.hidden = true; }, 2600);
  sonar(estados.some(([, c]) => c === "editada") ? "editada" : ultimo);
}
// Sonido: apagado de entrada (oficinas compartidas, grabaciones). Se recuerda solo en este navegador.
let sonido = false, audio = null;
try { sonido = localStorage.getItem("sire.sonido") === "1"; } catch (_) { /* sin almacenamiento */ }
const TONOS = { edicion: [660], editada: [660, 880], igual: [440] };
function sonar(cual) {
  if (!sonido) return;
  try {
    audio ||= new AudioContext();
    TONOS[cual].forEach((hz, i) => {
      const o = audio.createOscillator(), g = audio.createGain(), t0 = audio.currentTime + i * 0.09;
      o.frequency.value = hz; o.type = "sine";
      g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(0.05, t0 + 0.01); g.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.08);
      o.connect(g).connect(audio.destination); o.start(t0); o.stop(t0 + 0.09);
    });
  } catch (_) { /* sin audio: el aviso visual basta */ }
}
function pintarSonido() {
  $("bSonido").setAttribute("aria-pressed", String(sonido));
  $("bSonido").textContent = sonido ? "Sonido: encendido" : "Sonido: apagado";
}
$("bSonido").addEventListener("click", () => {
  sonido = !sonido;
  try { if (sonido) localStorage.setItem("sire.sonido", "1"); else localStorage.removeItem("sire.sonido"); } catch (_) { /* nada */ }
  pintarSonido();
  if (sonido) sonar("edicion");
});
pintarSonido();

// --- Diccionario de errores del SIRE (diccionario-errores.json): se carga al abrirlo o al tocar un código --
let dicc = null;
async function cargarDicc() {
  if (!dicc) dicc = await (await fetch("/static/sire/diccionario-errores.json?v=1", { cache: "no-cache" })).json();
  return dicc;
}
const chipCodigo = codigo => el("button", { type: "button", class: "sire-cod", title: "Ver qué dice SUNAT de este código",
  "aria-label": `Código ${codigo} del SIRE: ver en el diccionario`, texto: codigo, onclick: () => verCodigo(codigo) });
function entradaDicc(x) {
  return el("li", { id: "e-" + x.codigo, "data-texto": [x.codigo, x.sunat, x.en_sencillo, ...x.registros].join(" ").toLowerCase() },
    el("div", { class: "sire-dicc-cab" }, el("b", { class: "mono", texto: x.codigo }),
      el("span", { class: "faint", texto: `${x.registros.join(" y ")} · validación ${x.tipo}` }),
      x.conversor.length ? el("span", { class: "sire-tag", texto: "El conversor lo revisa" }) : null),
    el("p", {}, el("small", { texto: "SUNAT: " }), x.sunat),
    x.en_sencillo ? el("p", { texto: x.en_sencillo }) : null,
    x.vigencia ? el("p", { class: "faint", texto: x.vigencia }) : null,
    x.nota ? el("p", { class: "faint", texto: x.nota }) : null);
}
async function pintarDicc() {
  if ($("diccLista").childElementCount) return;
  try {
    const d = await cargarDicc();
    $("diccLista").replaceChildren(...d.codigos.map(entradaDicc));
  } catch (_) { $("diccLista").replaceChildren(el("li", { class: "faint", texto: "No pudimos cargar el diccionario. Vuelve a intentarlo." })); }
}
async function verCodigo(codigo) {
  $("dicc").open = true;
  await pintarDicc();
  $("diccBuscar").value = ""; filtrarDicc();
  const li = $("e-" + codigo);
  if (!li) return;
  li.classList.add("sire-guia");
  li.addEventListener("animationend", () => li.classList.remove("sire-guia"), { once: true });
  li.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}
function filtrarDicc() {
  const q = $("diccBuscar").value.trim().toLowerCase();
  let n = 0;
  for (const li of $("diccLista").children) { const ok = !q || (li.dataset.texto || "").includes(q); li.hidden = !ok; n += ok; }
  $("diccCuenta").textContent = q ? `${n} código${n === 1 ? "" : "s"}` : "";
}
$("dicc").addEventListener("toggle", () => { if ($("dicc").open) pintarDicc(); });
$("diccBuscar").addEventListener("input", filtrarDicc);

// Campos que el contador corrige en linea. No: generador y periodo (uno solo para todo el TXT: la razon
// social se fija en el panel del TXT), CAR (va vacio en el reemplazo) e informativos 38-41 (no se suben).
const FIJOS = new Set([1, 2, 3, 4, 37]);
const editable = c => !FIJOS.has(c.n) && !c.informativo;
function editar(f, n, valor) {
  const v = valor.trim();
  if ((f.c[n] ?? "") === v) return;
  f.c[n] = v; estado.editados.add(`${f.n}:${n}`);
  setTimeout(() => {                                   // despues de que el foco pase al siguiente campo
    const foco = document.activeElement?.dataset?.n;
    refrescar();
    if (foco) $("det").querySelector(`input[data-n="${foco}"]`)?.focus();
  }, 0);
}
const DEST = [["dg", "Solo gravadas o exportación", "107", "114"], ["dgng", "Gravadas y no gravadas", "110", "116"], ["dng", "Solo no gravadas", "113", "119"]];
function destinoFila(f) {
  const actual = M.destinoDe(f.c);
  if (!actual) return null;                            // sin base ni IGV: no hay nada que reubicar
  const imp = spec.formulario621.importaciones.includes(f.c[7]);
  return el("div", { class: "ver-filtros sire-destino", role: "group", "aria-label": "Destino de la adquisición" },
    el("span", { texto: "Destino de la compra (base e IGV):" }),
    DEST.map(([k, t, ci, cm]) => el("button", { type: "button", "data-d": k, "aria-pressed": String(actual === k), texto: `${t} · casilla ${imp ? cm : ci}`,
      onclick: () => { if (actual === k) return; if (M.reubicar(f, k)) { estado.reubicadas++; for (let n = 15; n <= 20; n++) estado.editados.add(`${f.n}:${n}`); refrescar(); } } })),
    el("small", { class: "faint", texto: actual === "mixto" ? "Hoy está repartido entre destinos: al elegir uno, todo pasa ahí." : "Las sumas de base e IGV no cambian (nota 5 del Anexo 8). Solo se mueve si tú lo eliges." }));
}
function detalleFila(f, hs) {
  const malos = new Map();
  for (const h of hs) for (const n of h.marcas || [h.campo]) if (malos.get(n) !== "error") malos.set(n, h.nivel);
  const est = spec.estructuras.rce_propuesta;
  // Libres: los usados y uno vacio mas (ahi van, p. ej., los importes de una boleta: no dan credito fiscal)
  const libres = est.campos.filter(c => c.libre), usado = libres.reduce((u, c) => f.c[c.n] ? c.n : u, libres[0].n - 1);
  const visibles = est.campos.filter(c => !c.libre || c.n <= usado + 1);
  const sensible = n => CAMPOS_RUC.has(n) || CAMPOS_NOMBRE.has(n);
  const valor = c => {
    if (!editable(c)) return valorCampo(c.n, f.c[c.n]);
    const input = el("input", { type: "text", class: "sire-in" + (sensible(c.n) ? " tapa" : ""), "data-n": String(c.n),
      "aria-label": `${c.n} · ${c.nombre}`, spellcheck: "false", autocomplete: "off", onchange: e => editar(f, c.n, e.target.value) });
    input.value = f.c[c.n] ?? "";
    return sensible(c.n) ? [el("span", { class: "puntos" }, valorCampo(c.n, f.c[c.n])), input] : input;   // modo video: se tapa
  };
  const corregido = n => estado.editados.has(`${f.n}:${n}`);
  const tipo = spec.tablas.t11[f.c[7]] || `Tipo ${f.c[7] || "—"}`, serie = [f.c[8], f.c[10]].filter(Boolean).join("-");
  const errores = hs.filter(h => h.nivel === "error"), avisos = hs.filter(h => h.nivel !== "error");
  const lista = (clase, titulo, xs) => xs.length ? el("div", { class: "sire-obs " + clase }, el("b", { texto: titulo }),
    el("ul", {}, xs.map(h => el("li", {}, h.codigo ? chipCodigo(h.codigo) : null, conRucs(h.msg),
      h.extra ? el("span", { class: "sire-extra", title: "Revisión adicional del conversor: el validador oficial no la hace.", texto: "revisión extra" }) : null)))) : null;
  return el("div", { class: "sire-editando", onkeydown: ev => { if (ev.key === "Escape") { ev.stopPropagation(); abrir(f.n); } } },
    el("div", { class: "sire-editando-cab" },
      el("span", {}, el("b", { texto: `Editando fila ${f.n}` }), ` · ${tipo} `, el("span", { class: "mono", texto: serie })),
      el("button", { type: "button", class: "btn-sec", texto: "Cerrar fila ✕", title: "También con Esc", onclick: () => abrir(f.n) })),
    lista("e", `${errores.length} error${errores.length === 1 ? "" : "es"} · impide${errores.length === 1 ? "" : "n"} generar el TXT`, errores),
    lista("a", `${avisos.length} advertencia${avisos.length === 1 ? "" : "s"} · no impide${avisos.length === 1 ? "" : "n"} generar el TXT: revísala${avisos.length === 1 ? "" : "s"}`, avisos),
    destinoFila(f),
    el("div", { class: "sire-campos" }, visibles.map(c => el("div", { class: [malos.get(c.n) === "error" ? "mal" : malos.get(c.n) ? "ojo" : "", corregido(c.n) ? "editado" : ""].join(" ").trim() },
      el("small", { texto: `${c.n} · ${c.nombre}${corregido(c.n) ? " · corregido" : ""}` }), valor(c)))),
    el("p", { class: "faint", texto: "Corrige aquí mismo: cada cambio se vuelve a validar con las reglas de la norma y pasa al Excel y al TXT de reemplazo." }));
}

document.querySelectorAll(".ver-filtros button[data-f]").forEach(b => b.addEventListener("click", () => { cerrar(); filtro = b.dataset.f; pagina = 0; pintarDetalle(); }));

// --- Excel (ExcelJS se carga recien al descargar) ----------------------------------------------------
async function descargar(imprimir) {
  const b1 = $("bExcel"), b2 = $("bImprimir");
  b1.disabled = b2.disabled = true; $("descMsg").textContent = "Armando el Excel en tu equipo…";
  try {
    const { generarExcel } = await import("./excel.js?v=7");
    const blob = await generarExcel({ ...estado, perfil }, spec, { imprimir });
    const base = estado.propuesta.nombre.replace(/(-imprimir)?\.(txt|zip|xlsx)$/i, "");
    bajar(blob, `${base}${imprimir ? "-imprimir" : ""}.xlsx`);
    $("descMsg").textContent = "Listo: revisa tus descargas.";
  } catch (e) { $("descMsg").textContent = "No pudimos armar el Excel: " + (e.message || e); }
  finally { b1.disabled = b2.disabled = false; }
}
$("bExcel").addEventListener("click", () => descargar(false));

// --- TXT de reemplazo (Anexo 11): se arma en el navegador; nunca pasa por el servidor ---------------
// La razon social del generador vive con cada archivo cargado (estado.razon): de entrada, la mas frecuente.
function txtActual() {
  if (estado.razon == null) estado.razon = M.razonGenerador(estado.filas);
  return M.reemplazo(estado.filas, spec, { razon: estado.razon, moneda: $("monedaLibro").value });
}
function pintarReemplazo() {
  const t = txtActual(), variantes = new Set(estado.filas.map(f => f.c[2]).filter(Boolean));
  if ($("razonGen").value !== t.razon) $("razonGen").value = t.razon;
  $("razonMasc").replaceChildren(N(t.razon));
  $("razonNota").textContent = variantes.size > 1 ? `En el archivo aparece de ${variantes.size} formas; el TXT lleva una sola, la que quede aquí. Debe coincidir con la de la ficha RUC.` : "";
  const sum = ns => ns.reduce((s, n) => s + (t.totales.total.montos[n] || 0), 0);
  const dato = (dt, dd, clase = "mono") => el("div", {}, el("dt", { texto: dt }), el("dd", { class: clase, texto: dd }));
  const e = t.bloqueos.length, a = t.advertencias.length;
  $("txtDatos").replaceChildren(dato("Comprobantes", String(t.n)), dato("Base imponible (15+17+19)", M.soles(sum([15, 17, 19]))),
    dato("IGV (16+18+20)", M.soles(sum([16, 18, 20]))), dato("No gravadas (21)", M.soles(sum([21]))), dato("Importe total (25)", M.soles(sum([25]))),
    dato("Errores", String(e), e ? "rojo" : "verde"), dato("Advertencias", String(a), a ? "amarillo" : "verde"),
    dato("Corregidos por ti", `${estado.editados.size} campo(s)${estado.reubicadas ? ` · ${estado.reubicadas} reubicado(s)` : ""}`, ""));
  const varias = t.totales.monedas.length > 1;
  $("txtEstado").replaceChildren(
    e ? el("div", { class: "msg err" }, el("b", { texto: `${e} error${e === 1 ? "" : "es"} impide${e === 1 ? "" : "n"} armar un TXT válido. ` }),
          "Corrígelos aquí, en Comprobantes, o en tu Excel y vuelve a subirlo. No entregamos un archivo que el SIRE vaya a rechazar. ",
          el("button", { type: "button", class: "btn-sec", texto: "Ver los errores", onclick: verErrores }),
          el("ul", {}, t.bloqueos.filter(h => h.regla === "reemplazo").slice(0, 5).map(h => el("li", {}, conRucs(h.msg)))))
      : a ? el("div", { class: "msg info", texto: `Listo para generar. Hay ${a} advertencia${a === 1 ? "" : "s"}: no impiden subirlo, pero revísala${a === 1 ? "" : "s"} antes (filtro «Con advertencias»).` })
      : el("div", { class: "msg info" }, el("span", { class: "chip-sem verde" }, el("s", { class: "sem verde" }), "Listo para generar"), " · sin errores ni advertencias."),
    ...(varias ? [el("p", { class: "faint", texto: "Los montos se suman tal como están en cada comprobante (varias monedas, sin convertir), igual que el resumen del SIRE." })] : []),
    ...t.ajustes.map(x => el("p", { class: "faint", texto: x })));
  $("bZip").disabled = $("bTxt").disabled = !!e;
  // LE + RUC + ...: el RUC va pegado a otros digitos, se tapa por posicion
  $("txtNombre").replaceChildren("Nombre del archivo: ", el("span", { class: "mono" }, t.archivo.slice(0, 2), R(t.archivo.slice(2, 13)), t.archivo.slice(13)), " (dentro del ZIP del mismo nombre).");
}
function verErrores() {
  cerrar(); filtro = "error"; pagina = 0; pintarDetalle();
  $("pDet").scrollIntoView({ behavior: "smooth", block: "start" });
}
// La razon social elegida pasa a todas las filas: una sola en pantalla, en el Excel y en el TXT.
$("razonGen").addEventListener("change", e => {
  estado.razon = e.target.value.trim();
  for (const f of estado.filas) f.c[2] = estado.razon;
  refrescar();
});
$("monedaLibro").addEventListener("change", () => pintarReemplazo());
function bajarTxt(comoZip) {
  const t = txtActual();
  if (!t.texto) { pintarReemplazo(); return; }
  const datos = new TextEncoder().encode(t.texto);                       // UTF-8, como la propuesta del portal
  bajar(comoZip ? new Blob([M.zipear(t.archivo, datos)], { type: "application/zip" }) : new Blob([datos], { type: "text/plain" }), comoZip ? t.zip : t.archivo);
  $("txtMsg").textContent = comoZip ? "Listo: sube ese ZIP en «Reemplazar propuesta»." : "Listo: es el TXT suelto (para revisarlo o pasarlo por el PVSIRE).";
}
$("bZip").addEventListener("click", () => bajarTxt(true));
$("bTxt").addEventListener("click", () => bajarTxt(false));
$("bImprimir").addEventListener("click", () => descargar(true));
window.__sireCapacidades = CAP;                    // riesgo / servidor: se encienden desde el servidor (suscripcion)
