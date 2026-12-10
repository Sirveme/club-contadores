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
