// Reglas del riesgo por operar con un Sujeto Sin Capacidad Operativa (SSCO). Modulo puro (sin DOM, sin red):
// lo usan el Verificador, el Conversor SIRE (todo en el navegador) y las pruebas de node.
//
// Base: D.Leg. 1532 (art. 7, 8, 9 y 10; Primera Disp. Compl. Final) e Informe SUNAT N.° 000010-2026-SUNAT/7T0000.
//  - Aplica a comprobantes emitidos desde el 20/03/2022.
//  - Art. 8: desde el dia calendario SIGUIENTE a la publicacion de la relacion, las operaciones con el SSCO no dan
//    credito fiscal ni sustentan costo o gasto.
//  - Art. 9.1 / 10.1: los comprobantes emitidos hasta el dia de la publicacion tienen el mismo efecto, salvo que el
//    comprador pida la revision dentro de los 30 DIAS HABILES siguientes a la publicacion (se hace una fiscalizacion parcial).
//  - Art. 9.2: no alcanza a los periodos que ya estaban en fiscalizacion antes de que la resolucion quedara firme.
// El plazo de 4 años de publicacion NO figura en el informe citado: es un parametro (ANIOS_PUBLICACION) a confirmar.
export const INICIO_RETROACTIVO = "2022-03-20";
export const PLAZO_DIAS_HABILES = 30;
export const ANIOS_PUBLICACION = 4;
export const AVISO = "Información orientativa, no es asesoría legal; confirma en la relación oficial de SUNAT.";

export const ZONAS = {
  fuera_alcance: { semaforo: "verde", nombre: "Fuera de alcance" },
  retro_vigente: { semaforo: "ambar", nombre: "Retroactivo · revisión vigente" },
  retro_vencido: { semaforo: "rojo", nombre: "Retroactivo · plazo vencido" },
  efectos_plenos: { semaforo: "rojo", nombre: "Efectos plenos" },
  fuera_publicacion: { semaforo: "gris", nombre: "Fuera del plazo de publicación" },
  sin_fecha: { semaforo: "gris", nombre: "Sin fecha de emisión válida" },
};

// --- Fechas (cadenas AAAA-MM-DD, aritmetica en UTC: sin husos ni horario de verano) ----------------
const ISO = /^(\d{4})-(\d{2})-(\d{2})/;
const aMs = (iso) => { const m = ISO.exec(iso || ""); return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : NaN; };
const deMs = (ms) => new Date(ms).toISOString().slice(0, 10);
const DIA = 86400000;

export function aISO(texto) {                              // DD/MM/AAAA o AAAA-MM-DD -> AAAA-MM-DD (o null si no es fecha real)
  const t = String(texto ?? "").trim();
  let iso = null;
  const a = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(t), b = ISO.exec(t);
  if (a) iso = `${a[3]}-${a[2].padStart(2, "0")}-${a[1].padStart(2, "0")}`;
  else if (b && t.length === 10) iso = t;
  return iso && deMs(aMs(iso)) === iso ? iso : null;
}
export const aDMY = (iso) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "—");
export const sumarDias = (iso, n) => deMs(aMs(iso) + n * DIA);
export function sumarAnios(iso, n) {
  const d = new Date(aMs(iso)); d.setUTCFullYear(d.getUTCFullYear() + n);
  return d.toISOString().slice(0, 10);
}

export function feriadosDe(json) {                         // contenido de feriados-pe.json -> Set de AAAA-MM-DD
  return new Set(((json && json.feriados) || []).map((f) => aISO(f.fecha)).filter(Boolean));
}
export function esHabil(iso, feriados) {
  const dow = new Date(aMs(iso)).getUTCDay();
  return dow !== 0 && dow !== 6 && !(feriados && feriados.has(iso));
}
// n-esimo dia habil DESPUES de `iso` (el dia 1 es el primer habil posterior; la fecha base no cuenta).
export function sumarHabiles(iso, n, feriados) {
  let d = iso;
  for (let i = 0; i < n;) { d = sumarDias(d, 1); if (esHabil(d, feriados)) i++; }
  return d;
}
// Dias habiles que faltan desde `desde` hasta `hasta` (cuenta los habiles posteriores a `desde`, hasta `hasta` inclusive).
export function habilesEntre(desde, hasta, feriados) {
  let n = 0;
  for (let d = sumarDias(desde, 1); aMs(d) <= aMs(hasta); d = sumarDias(d, 1)) if (esHabil(d, feriados)) n++;
  return n;
}

// Fechas clave de un SSCO a partir de su detalle (resolucion, emision, firme, publicacion).
export function fechasSsco(d, feriados) {
  const pub = aISO(d && d.publicacion);
  return {
    resolucion: (d && d.resolucion) || "",
    emisionResolucion: aISO(d && d.emision), firme: aISO(d && d.firme), publicacion: pub,
    inicioEfectos: pub ? sumarDias(pub, 1) : null,
    finPublicacion: pub ? sumarAnios(pub, ANIOS_PUBLICACION) : null,
    retroDesde: INICIO_RETROACTIVO,
    limiteRevision: pub ? sumarHabiles(pub, PLAZO_DIAS_HABILES, feriados) : null,
  };
}

export function plazoRevision(f, hoy, feriados) {          // estado del plazo de 30 dias habiles
  if (!f.limiteRevision) return { estado: "sin_dato", limite: null, restantes: null };
  if (aMs(hoy) <= aMs(f.limiteRevision)) return { estado: "vigente", limite: f.limiteRevision, restantes: habilesEntre(hoy, f.limiteRevision, feriados) };
  return { estado: "vencido", limite: f.limiteRevision, restantes: 0 };
}

// Clasifica un comprobante (RUC proveedor + fecha de emision) frente a su SSCO (detalle) -- o null si el RUC no figura.
export function clasificar(detalle, emision, hoy, feriados) {
  const e = aISO(emision);
  if (!e) return { zona: "sin_fecha", ...ZONAS.sin_fecha, motivo: "La fecha de emisión no es válida (usa DD/MM/AAAA).", afecta: false };
  if (!detalle) return { zona: "fuera_alcance", ...ZONAS.fuera_alcance, motivo: "El proveedor no figura en la relación SSCO cargada.", afecta: false, no_figura: true };
  if (aMs(e) < aMs(INICIO_RETROACTIVO))
    return { zona: "fuera_alcance", ...ZONAS.fuera_alcance, motivo: "Comprobante anterior al 20/03/2022: la norma no se le aplica.", afecta: false };
  const f = fechasSsco(detalle, feriados);
  if (!f.publicacion) return { zona: "sin_fecha", ...ZONAS.sin_fecha, motivo: "La relación no trae la fecha de publicación de este SSCO.", afecta: false, fechas: f };
  if (aMs(hoy) > aMs(f.finPublicacion))
    return { zona: "fuera_publicacion", ...ZONAS.fuera_publicacion, fechas: f, afecta: false,
      motivo: `Pasaron más de ${ANIOS_PUBLICACION} años desde la publicación (${aDMY(f.publicacion)}): puede haber salido de la relación. Eso no significa que la operación sea segura: confirma con SUNAT.` };
  if (aMs(e) > aMs(f.publicacion))
    return { zona: "efectos_plenos", ...ZONAS.efectos_plenos, fechas: f, afecta: true,
      motivo: `Emitido después de la publicación (${aDMY(f.publicacion)}): sin crédito fiscal ni costo o gasto desde el ${aDMY(f.inicioEfectos)} (art. 8).` };
  const p = plazoRevision(f, hoy, feriados);
  if (p.estado === "vigente")
    return { zona: "retro_vigente", ...ZONAS.retro_vigente, fechas: f, plazo: p, afecta: true,
      motivo: `Emitido hasta la publicación (${aDMY(f.publicacion)}). Puedes pedir la revisión hasta el ${aDMY(p.limite)} (${p.restantes} días hábiles); si no, aplican los efectos (art. 9.1 y 10.1).` };
  return { zona: "retro_vencido", ...ZONAS.retro_vencido, fechas: f, plazo: p, afecta: true,
    motivo: `Emitido hasta la publicación (${aDMY(f.publicacion)}) y el plazo de revisión venció el ${aDMY(p.limite)}: en una fiscalización pueden aplicarse los efectos (salvo art. 9.2).` };
}

// --- Lista SSCO compacta (la que viaja al navegador) ----------------------------------------------
// formato: { "corte": "2026-11-30", "ssco": { "<ruc>": { "razon_social", "resolucion", "emision", "firme", "publicacion" } } }
export const detalleDe = (lista, ruc) => (lista && lista.ssco && lista.ssco[ruc]) || null;

// Resumen para un lote: filas [{ruc, emision, igv, ...}] -> { filas con clasificacion, totales por zona, igvAfectado }
export function evaluarLote(filas, lista, hoy, feriados) {
  const porZona = {}; let igv = 0, igvAmbar = 0;
  const salida = filas.map((f) => {
    const r = clasificar(detalleDe(lista, String(f.ruc || "").trim()), f.emision, hoy, feriados);
    const z = (porZona[r.zona] ||= { n: 0, igv: 0 });
    z.n++; z.igv += f.igv || 0;
    if (r.zona === "retro_vigente") igvAmbar += f.igv || 0;
    else if (r.afecta) igv += f.igv || 0;
    return { ...f, riesgo: r };
  });
  return { filas: salida, porZona, igvAfectado: igv + igvAmbar, igvVencidoOPleno: igv, igvConPlazo: igvAmbar };
}
