/* Pantalla de pago: copiar el numero y enviar el aviso "Ya pagué". El servidor valida todo otra vez;
   aqui no se verifica ningun pago. */
(function () {
  document.querySelectorAll(".pago-copiar").forEach(b => b.addEventListener("click", async () => {
    const texto = b.textContent;
    try {
      await navigator.clipboard.writeText(b.dataset.copiar);
      b.textContent = b.dataset.ok;
      setTimeout(() => { b.textContent = texto; }, 1800);
    } catch (e) { /* sin permiso para el portapapeles: el numero ya esta a la vista */ }
  }));

  const f = document.getElementById("pagoForm");
  if (!f) return;
  const msg = document.getElementById("pagoMsg"), btn = f.querySelector(".pago-enviar"), texto = btn.textContent;
  f.addEventListener("input", () => { msg.textContent = ""; });
  f.addEventListener("submit", async e => {
    e.preventDefault();
    const d = new FormData(f);
    btn.disabled = true;
    btn.textContent = f.dataset.enviando;
    msg.textContent = "";
    try {
      const r = await fetch("/api/club/pago", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan: f.dataset.plan, medio: d.get("medio") || "", titular: d.get("titular") || "",
                               dia: d.get("dia") || "", hora: d.get("hora") || "" }) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.ok) throw new Error(j.error || f.dataset.falla);
      location.assign(location.pathname);          // la misma pagina ya muestra el aviso recibido
    } catch (err) {
      msg.textContent = err.message || f.dataset.falla;
      btn.disabled = false;
      btn.textContent = texto;
    }
  });
})();
