// Filtros de varios valores de la tabla del lote: un desplegable abierto se cierra al pulsar fuera o al abrir otro.
(function () {
  const desplegables = Array.from(document.querySelectorAll("details.multi"));
  document.addEventListener("click", (evento) => {
    for (const d of desplegables) {
      if (d.open && !d.contains(evento.target)) d.open = false;
    }
  });
  for (const d of desplegables) {
    d.addEventListener("toggle", () => {
      if (d.open) desplegables.forEach((otro) => { if (otro !== d) otro.open = false; });
    });
  }
  document.addEventListener("keydown", (evento) => {
    if (evento.key === "Escape") desplegables.forEach((d) => { d.open = false; });
  });
})();
