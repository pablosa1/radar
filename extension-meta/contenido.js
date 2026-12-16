// Radar · Meta — corre en facebook.com/ads/library (mundo aislado). Solo cuando background.js lo pide para la
// pestaña de Radar:
// - leer: espera a que salgan los resultados, baja por la lista hasta que no cargan más y devuelve el texto;
// - cifras: abre «Ver detalles del anuncio» de los anuncios que pide el panel (uno cada 10 s), despliega
//   «Transparencia por ubicación» y devuelve el texto de cada detalle. Cierra cada detalle al acabar.
// No escribe nada, no da a «Me gusta» ni toca la cuenta. Quien lee las tarjetas y las cifras es el panel.
(function () {
  "use strict";

  const ESPERA_RESULTADOS = 30000;  // ms esperando a que salgan los anuncios (o el aviso de que no hay)
  const VUELTAS = 8;                // veces que baja por la lista como mucho (como el navegador invisible)
  const PAUSA_CIFRAS = 10000;       // ms entre un detalle y el siguiente (docs/05)
  const MAX_DETALLES = 60;          // botones de detalle que se miran como mucho (también de otros anunciantes)
  const MAX_TEXTO = 300000;          // caracteres de una página de resultados
  const MAX_DETALLE = 20000;         // caracteres de un detalle
  const ID = /Identificador de la biblioteca:\s*(\d+)/;
  const SIN_RESULTADOS = /No hay ningún anuncio que coincida/;

  // La espera la cuenta background.js: en una pestaña que no se ve, el navegador retrasa los setTimeout de la página.
  const esperaLocal = (ms) => new Promise((ok) => setTimeout(ok, ms));
  async function espera(ms) {
    for (let falta = ms; falta > 0; falta -= 5000) {  // background.js espera 5 s como mucho por mensaje
      await chrome.runtime.sendMessage({ tipo: "esperar", ms: Math.min(falta, 5000) }).catch(() => esperaLocal(Math.min(falta, 5000)));
    }
  }
  const latido = () => chrome.runtime.sendMessage({ tipo: "latido" }).catch(() => {});
  const texto = (nodo) => (nodo && nodo.innerText) || "";
  const tarjetas = () => (texto(document.body).match(/Identificador de la biblioteca/g) || []).length;

  async function leer(q) {
    // Solo contesta la página de la búsqueda pedida: la anterior puede seguir viva un momento al cambiar de dirección.
    if (typeof q === "string" && new URL(location.href).searchParams.get("q") !== q) return { estado: "otra" };
    const inicio = Date.now();
    let salio = false;
    while (Date.now() - inicio < ESPERA_RESULTADOS) {
      if (tarjetas() || SIN_RESULTADOS.test(texto(document.body))) {
        salio = true;
        break;
      }
      await espera(1000);
    }
    // Sin anuncios ni el aviso de que no hay: la lista no cargó. No es «sin anuncios»: se reintenta más tarde.
    if (!salio) return { estado: "error", motivo: "la Biblioteca no enseñó la lista de anuncios" };
    let antes = -1;
    for (let i = 0; i < VUELTAS; i++) {
      const ahora = tarjetas();
      if (ahora === antes) break;
      antes = ahora;
      window.scrollTo(0, document.documentElement.scrollHeight);
      window.dispatchEvent(new Event("scroll"));  // en una pestaña que no se ve, el navegador no lo avisa solo
      await espera(2000);
      latido();
    }
    return { estado: "pagina", texto: texto(document.body).slice(0, MAX_TEXTO) };
  }

  /** Botones «Ver detalles del anuncio», en el orden de la página. */
  function botonesDetalle() {
    return [...document.querySelectorAll('[role="button"], button, a')].filter((b) =>
      (b.getAttribute("aria-label") || "").trim() === "Ver detalles del anuncio"
      || (b.innerText || "").trim() === "Ver detalles del anuncio");
  }

  function dialogoAbierto() {
    return [...document.querySelectorAll('[role="dialog"]')].find((d) => texto(d).includes("Detalles del anuncio")) || null;
  }

  async function cerrar(dialogo) {
    const boton = dialogo && dialogo.querySelector('[aria-label="Cerrar"]');
    if (boton) boton.click();
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", keyCode: 27, bubbles: true }));
    await espera(500);
  }

  async function cifras(ids) {
    const pendientes = new Set(ids.map(String));
    const detalles = [];
    const botones = botonesDetalle().slice(0, MAX_DETALLES);
    for (const boton of botones) {
      if (!pendientes.size) break;
      boton.click();
      await espera(2000);
      const dialogo = dialogoAbierto();
      const id = dialogo && (texto(dialogo).match(ID) || [])[1];
      if (id && pendientes.has(id)) {
        await espera(PAUSA_CIFRAS);  // un detalle con cifras cada 10 s, como el resto
        const seccion = [...dialogo.querySelectorAll("*")].find((n) => (n.innerText || "").trim() === "Transparencia por ubicación"
          && !n.querySelector("*:not(span)"));
        if (seccion) {
          (seccion.closest('[role="button"]') || seccion).click();
          await espera(2000);
        }
        let leido = texto(dialogo);
        if (!leido.includes("Alcance por ubicación, edad y sexo")) {  // el desglose a veces se pinta fuera del diálogo
          const cuerpo = texto(document.body);
          const desde = cuerpo.indexOf("Alcance por ubicación, edad y sexo");
          if (desde >= 0) leido += "\n" + cuerpo.slice(desde, desde + MAX_DETALLE);
        }
        detalles.push({ id, texto: leido.slice(0, MAX_DETALLE) });  // 20 detalles caben en lo que acepta el panel
        pendientes.delete(id);
        latido();
      }
      await cerrar(dialogo);
    }
    return { estado: "cifras", detalles };
  }

  chrome.runtime.onMessage.addListener((mensaje, _remitente, responder) => {
    if (!mensaje || (mensaje.tipo !== "leer" && mensaje.tipo !== "cifras")) return false;
    const trabajo = mensaje.tipo === "leer" ? leer(mensaje.q) : cifras(Array.isArray(mensaje.ids) ? mensaje.ids : []);
    trabajo.then(responder, (error) => responder({ estado: "error", motivo: String(error) }));
    return true;  // respuesta asíncrona
  });
})();
