// Radar · Instagram — corre en la página de instagram.com (mundo de la página, al empezar a cargar).
// Copia las respuestas JSON que Instagram pide para pintar el perfil y se las pasa a contenido.js, que
// solo se queda con las cifras de la cuenta que se está leyendo. No cambia ninguna petición ni respuesta.
(function () {
  "use strict";

  const RUTAS = /\/(api\/v1|graphql|api\/graphql)\b/;
  const MAX_TEXTO = 8 * 1024 * 1024;

  function avisar(texto) {
    if (!texto || texto.length > MAX_TEXTO) return;
    try {
      const limpio = texto.replace(/^for \(;;\);/, "");
      const datos = JSON.parse(limpio);
      window.postMessage({ fuente: "radar-ig", datos }, window.location.origin);
    } catch (_) {
      // Algunas respuestas traen varios JSON seguidos (una línea cada uno).
      for (const linea of String(texto).split("\n")) {
        try {
          window.postMessage({ fuente: "radar-ig", datos: JSON.parse(linea) }, window.location.origin);
        } catch (_) { /* no es JSON: se ignora */ }
      }
    }
  }

  const fetchOriginal = window.fetch;
  window.fetch = function (...args) {
    const promesa = fetchOriginal.apply(this, args);
    try {
      const url = String((args[0] && args[0].url) || args[0] || "");
      if (RUTAS.test(url)) {
        promesa.then((r) => r.clone().text().then(avisar)).catch(() => {});
      }
    } catch (_) { /* nunca romper la página */ }
    return promesa;
  };

  const abrir = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (metodo, url, ...resto) {
    try {
      if (RUTAS.test(String(url))) {
        this.addEventListener("load", function () {
          try {
            if (this.responseType === "" || this.responseType === "text") avisar(this.responseText);
          } catch (_) { /* nada */ }
        });
      }
    } catch (_) { /* nada */ }
    return abrir.call(this, metodo, url, ...resto);
  };
})();
