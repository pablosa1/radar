// Importar un CSV desde la página de lotes: el archivo va tal cual en el cuerpo (sin multipart), y el panel
// detecta su codificación y separador como `radar importar`.
(function () {
  "use strict";
  const formulario = document.getElementById("importar");
  if (!formulario) return;
  formulario.addEventListener("submit", async (evento) => {
    evento.preventDefault();
    const archivo = document.getElementById("archivo").files[0];
    const boton = formulario.querySelector("button");
    if (!archivo) return;
    const consulta = new URLSearchParams({
      cliente: document.getElementById("cliente").value,
      lote: document.getElementById("nombre-lote").value,
      archivo: archivo.name,
    });
    boton.disabled = true;
    boton.textContent = "Importando…";
    try {
      const r = await fetch("/lotes/importar?" + consulta, { method: "POST", body: archivo,
                                                            headers: { "Content-Type": "application/octet-stream" } });
      const datos = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(datos.error || `El panel respondió ${r.status}`);
      window.location = datos.destino;
    } catch (error) {
      alert("No se pudo importar: " + error.message);
      boton.disabled = false;
      boton.textContent = "Importar";
    }
  });
})();
