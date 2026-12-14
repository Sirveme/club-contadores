/* Pantalla de pago: copiar el numero y enviar "Ya pagué". El servidor busca el pago en PagoOK y, si lo encuentra,
   activa el plan; si no aparece todavia, la pagina muestra "Estamos confirmando tu pago…" y vuelve a preguntar sola
   unos minutos; al final, el aviso queda para verificarlo a mano. Aqui no se decide nada: solo se envia y se muestra. */
(function () {
  // Espera: cada `cada` segundos se le pregunta al servidor como va (el hace un intento mas de ubicar el pago).
  const esp = document.getElementById("pagoEspera");
  if (esp) {
    window.__clubPagando = true;
    const cada = (Number(esp.dataset.cada) || 6) * 1000;
    const fin = Date.now() + ((Number(esp.dataset.falta) || 0) + 4) * 1000;   // pasado esto, la pagina muestra el aviso recibido
    const preguntar = async () => {
      let j = null;
      try {
        const r = await fetch("/api/club/pago/estado", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        j = await r.json().catch(() => null);
      } catch (e) { /* sin red por un momento: se vuelve a preguntar */ }
      if (j && j.estado === "activado") { location.assign("/mi-plan?activado=1"); return; }
      if ((j && j.estado !== "esperando") || Date.now() >= fin) { location.assign(location.pathname); return; }
      setTimeout(preguntar, cada);
    };
    setTimeout(preguntar, cada);
  }

  document.querySelectorAll(".pago-copiar").forEach(b => b.addEventListener("click", async () => {
    const texto = b.textContent;
    try {
      await navigator.clipboard.writeText(b.dataset.copiar);
      b.textContent = b.dataset.ok;
      setTimeout(() => { b.textContent = texto; }, 1800);
    } catch (e) { /* sin permiso para el portapapeles: el numero ya esta a la vista */ }
  }));

  // Complementos: al cambiar una cantidad se vuelve a pedir la página y el servidor recalcula el total.
  const fx = document.getElementById("extras");
  if (fx) fx.addEventListener("change", () => { fx.requestSubmit ? fx.requestSubmit() : fx.submit(); });

  const f = document.getElementById("pagoForm");
  if (!f) return;
  const msg = document.getElementById("pagoMsg"), btn = f.querySelector(".pago-enviar"), texto = btn.textContent;
  f.addEventListener("input", () => { msg.textContent = ""; });
  f.addEventListener("submit", async e => {
    e.preventDefault();
    const d = new FormData(f);
    btn.disabled = true;
    window.__clubPagando = true;                  // ya pago: el cuadro de salida no vuelve a aparecer
    btn.textContent = f.dataset.enviando;
    msg.textContent = "";
    try {
      const r = await fetch("/api/club/pago", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan: f.dataset.plan, periodo: f.dataset.periodo || "mensual", medio: d.get("medio") || "", titular: d.get("titular") || "",
          // complementos pagados con el plan: las cantidades con las que el servidor calculó el total de esta página
          extras: { clientes: f.dataset.clientes || "0", asistentes: f.dataset.asistentes || "0" } }) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.ok) throw new Error(j.error || f.dataset.falla);
      // Activado: a "Mi plan" con la celebracion. Si no, la misma pagina muestra la espera o el aviso recibido.
      location.assign(j.activado ? "/mi-plan?activado=1" : location.pathname);
    } catch (err) {
      msg.textContent = err.message || f.dataset.falla;
      btn.disabled = false;
      btn.textContent = texto;
    }
  });
})();

/* Cuadro al intentar salir de la pagina de pago: UNA vez por visita (sessionStorage), cerrable, hasta 3 toques y
   cada pregunta se salta. Se abre al sacar el mouse por arriba (PC), con el boton Atras o al tocar un enlace que
   sale de la pagina (luego sigue a ese enlace). Cada respuesta se guarda sola. Respuesta a medida al final:
   "Es caro" -> el anual; "31 o mas" clientes -> el plan mas grande. */
(function () {
  const dlg = document.getElementById("salida");
  if (!dlg || !dlg.showModal) return;
  const plan = dlg.dataset.plan, CLAVE = "club_salida_" + plan;
  let destino = null, siguio = false;
  const resp = {};
  const yaVisto = () => { try { return sessionStorage.getItem(CLAVE) === "1"; } catch (x) { return true; } };
  const abrir = () => {
    if (yaVisto() || window.__clubPagando || dlg.open) return false;
    try { sessionStorage.setItem(CLAVE, "1"); } catch (x) { /* sin almacenamiento: igual una vez por carga */ }
    dlg.showModal();
    return true;
  };
  const pasos = [...dlg.querySelectorAll(".paso")], fin = dlg.querySelector(".final");
  const avanzar = (paso) => {
    paso.hidden = true;
    const sig = pasos[pasos.indexOf(paso) + 1];
    if (sig) { sig.hidden = false; return; }
    fin.hidden = false;
    fin.querySelectorAll("[data-si]").forEach(p => { p.hidden = !Object.values(resp).includes(p.dataset.si); });
  };
  dlg.addEventListener("click", e => {
    if (e.target === dlg) { dlg.close(); return; }                       // tocar afuera cierra
    const b = e.target.closest("[data-respuesta]"), saltar = e.target.closest(".saltar");
    const paso = (b || saltar) && (b || saltar).closest(".paso");
    if (b) {
      resp[paso.dataset.pregunta] = b.dataset.respuesta;
      fetch("/api/embudo/encuesta", { method: "POST", headers: { "Content-Type": "application/json" }, keepalive: true,
        body: JSON.stringify({ plan, pregunta: paso.dataset.pregunta, respuesta: b.dataset.respuesta }) }).catch(() => {});
    }
    if (paso) avanzar(paso);
    const a = e.target.closest(".final a");
    if (a) siguio = true;                                               // eligio la sugerencia: va ahi
  });
  dlg.addEventListener("close", () => { if (destino && !siguio) location.assign(destino); });

  // PC: el mouse sale por arriba (hacia la barra de pestañas o el boton Atras)
  document.addEventListener("mouseout", e => { if (!e.relatedTarget && e.clientY <= 0) abrir(); });
  // Boton Atras (movil y PC): una entrada extra en el historial; al volver, el cuadro (una vez)
  if (!yaVisto()) {
    history.pushState({ salida: 1 }, "", location.href);
    addEventListener("popstate", () => { if (!abrir()) history.back(); }, { once: true });
  }
  // Enlaces que salen de la pagina (no los del cuadro, ni los que abren otra pestaña)
  document.addEventListener("click", e => {
    const a = e.target.closest("a[href]");
    if (!a || dlg.contains(a) || a.target === "_blank" || e.defaultPrevented || e.ctrlKey || e.metaKey) return;
    const u = new URL(a.href, location.href);
    if (u.pathname === location.pathname) return;                       // Mensual / Anual: misma pantalla
    if (abrir()) { e.preventDefault(); destino = a.href; }
  });
})();
