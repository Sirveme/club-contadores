/* Mis distritos: elegir o cambiar los distritos adicionales. El servidor valida todo otra vez
   (provincia, limite del plan y un cambio al mes); aqui solo se cuenta, se avisa y se envia. */
(function () {
  const caja = document.getElementById("distOpciones");
  if (!caja) return;
  const cupo = +caja.dataset.cupo, tx = caja.dataset;
  const casillas = [...caja.querySelectorAll("input")];
  const btn = document.getElementById("distGuardar"), cuenta = document.getElementById("distCuenta");
  const msg = document.getElementById("distMsg"), regla = document.getElementById("distRegla");

  const pintar = () => {
    const n = casillas.filter(c => c.checked).length;
    cuenta.textContent = tx.txContador.replace("{n}", n).replace("{cupo}", cupo);
    cuenta.classList.toggle("pasa", n > cupo);
    casillas.forEach(c => {
      if (!c.hasAttribute("data-fijo")) c.disabled = !c.checked && n >= cupo;   // lleno: no se marcan mas
      c.closest("label").classList.toggle("on", c.checked);
    });
    const quita = casillas.some(c => c.hasAttribute("data-era") && !c.checked);
    const agrega = casillas.some(c => !c.hasAttribute("data-era") && c.checked);
    btn.disabled = !(quita || agrega) || n > cupo;
    btn.textContent = quita ? tx.txCambio : tx.txGuardar;                       // quitar o reemplazar gasta el cambio
    regla.classList.toggle("alerta", quita);
  };
  caja.addEventListener("change", () => { msg.textContent = ""; pintar(); });
  pintar();

  btn.addEventListener("click", async () => {
    btn.disabled = true;
    btn.textContent = tx.txGuardando;
    msg.textContent = "";
    try {
      const r = await fetch("/api/club/distritos", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ distritos: casillas.filter(c => c.checked).map(c => c.value) }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || !d.ok) throw new Error(d.error || tx.txFalla);
      location.assign("/mis-distritos");
    } catch (e) {
      msg.textContent = e.message || tx.txFalla;
      pintar();
    }
  });
})();
