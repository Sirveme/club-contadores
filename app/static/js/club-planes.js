/* Portal por planes: una pestana por plan (vienen de la base). Muestra un solo plan, marca la
   pestana y la franja fija, y tine el fondo (body[data-plan]). Sin JS se ven los 4 planes
   seguidos y las pestanas saltan a cada uno. El plan queda en la URL (#plan-p15). */
(function () {
  const portal = document.querySelector(".portal");
  const lista = document.querySelector(".pl-tabs");
  if (!portal) return;
  portal.classList.add("js");            // el boton principal del plan pasa a ir fijo abajo

  // La barra fija de abajo repite el boton de la cabecera del plan: solo aparece cuando ese boton
  // sale de pantalla (queda detras de la cabecera fija o mas arriba). La clase va en la seccion del plan.
  const botones = [...portal.querySelectorAll(".plan .cta-cab a")];
  if (botones.length && "IntersectionObserver" in window) {
    const top = document.querySelector(".top");
    let obs, ancho = 0, espera;
    const vigilar = () => {
      if (innerWidth === ancho) return;  // el alto de la cabecera solo cambia con el ancho
      ancho = innerWidth;
      if (obs) obs.disconnect();
      obs = new IntersectionObserver(es => es.forEach(e =>
        e.target.closest(".plan").classList.toggle("cta-fuera", !e.isIntersecting)),
        { rootMargin: `-${top ? top.offsetHeight : 0}px 0px 0px 0px` });
      botones.forEach(a => obs.observe(a));
    };
    vigilar();
    addEventListener("resize", () => { clearTimeout(espera); espera = setTimeout(vigilar, 150); });
  }

  if (!lista) return;                    // un solo plan: no hay pestanas que cambiar
  const tabs = [...lista.querySelectorAll('[role="tab"]')];
  const ids = tabs.map(a => a.dataset.plan);
  const desdeHash = () => (location.hash.match(/^#plan-([\w-]+)$/) || [])[1];

  function mostrar(id, subir) {
    if (!ids.includes(id)) id = ids[0];
    document.body.dataset.plan = id;
    tabs.forEach(a => {
      const on = a.dataset.plan === id;
      a.setAttribute("aria-selected", on ? "true" : "false");
      a.tabIndex = on ? 0 : -1;
    });
    document.querySelectorAll(".pl-franja [data-plan], .portal .plan").forEach(el => { el.hidden = el.dataset.plan !== id; });
    if (subir) window.scrollTo({ top: 0 });
  }

  function ir(id) {
    history.replaceState(null, "", id === ids[0] ? location.pathname + location.search : "#plan-" + id);
    mostrar(id, true);
  }

  mostrar(desdeHash() || portal.dataset.inicial, false);   // sin # en la URL: el plan del socio, o el primero
  if (desdeHash()) window.scrollTo({ top: 0 });

  document.addEventListener("click", e => {
    const a = e.target.closest('.pl-tabs [role="tab"], .portal [data-ir]');
    if (!a) return;
    e.preventDefault();
    ir(a.dataset.plan || a.dataset.ir);
  });
  lista.addEventListener("keydown", e => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const i = ids.indexOf(document.body.dataset.plan);
    const n = ids[(i + (e.key === "ArrowRight" ? 1 : ids.length - 1)) % ids.length];
    ir(n);
    document.getElementById("tab-" + n).focus();
  });
  window.addEventListener("hashchange", () => mostrar(desdeHash() || portal.dataset.inicial, false));
})();

/* "Quién soy": el chip bajo la foto abre el modal (<dialog>); se cierra con ×, Esc o tocando afuera. */
(() => {
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-abre]");
    if (b) {
      const d = document.getElementById(b.dataset.abre);
      if (d && d.showModal) { d.showModal(); }
      return;
    }
    if (e.target.matches("dialog.quien")) e.target.close();      // clic en el fondo (fuera de la caja)
  });
})();

/* Mensual / Anual en la cabecera de cada plan de pago: cambia el precio a la vista y a donde llevan los botones
   del plan (cabecera y barra fija). El monto real lo calcula SIEMPRE el servidor en la pantalla de pago. */
(() => {
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-periodo-elegir]");
    if (!b) return;
    const cab = b.closest(".plan-cab"), sec = b.closest(".plan"), per = b.dataset.periodoElegir;
    cab.dataset.periodo = per;
    cab.querySelectorAll("[data-periodo-elegir]").forEach(x => x.setAttribute("aria-pressed", String(x === b)));
    cab.querySelector(".p-mensual").hidden = per !== "mensual";
    cab.querySelector(".p-anual").hidden = per !== "anual";
    sec.querySelectorAll("a[data-anual-href]").forEach(a => {
      a.href = a.dataset[per + "Href"];
      a.textContent = a.dataset[per + "Txt"];
    });
  });
})();

/* Embudo: el navegador avisa cuando se ve un plan de pago (una vez por plan y por pagina) y cuando se pulsa su
   boton de activar. Sin datos personales: el servidor usa el id aleatorio de la cookie club_vid. */
(() => {
  const enviar = (evento, plan) => {
    try {
      fetch("/api/embudo", { method: "POST", headers: { "Content-Type": "application/json" }, keepalive: true,
        body: JSON.stringify({ evento, plan }) }).catch(() => {});
    } catch (x) { /* nada: medir nunca rompe la pagina */ }
  };
  const vistos = new Set();
  const revisar = () => {
    const id = document.body.dataset.plan;
    const sec = id && document.getElementById("plan-" + id);
    if (!sec || vistos.has(id) || !sec.querySelector("a[data-activar]")) return;   // solo planes de pago
    vistos.add(id);
    enviar("ver_plan", id);
  };
  if (document.querySelector(".pl-tabs")) {
    new MutationObserver(revisar).observe(document.body, { attributes: true, attributeFilter: ["data-plan"] });
    revisar();
  }
  document.addEventListener("click", e => {
    const a = e.target.closest("a[data-activar]");
    if (a) enviar("click_activar", a.dataset.activar);
  });
})();
