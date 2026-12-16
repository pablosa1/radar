// Radar · Maps — corre en google.com/maps (mundo aislado). Solo cuando background.js lo pide para la pestaña de
// Radar, lee con RadarMaps la ficha abierta o la lista de una búsqueda. Para la lista se desplaza por ella, como
// una persona, hasta el final (o hasta que deja de crecer). No pulsa nada, no escribe y no abre reseñas ni fotos.
(function () {
  "use strict";

  const ESPERA_FICHA = 20000;      // ms esperando a que cargue la ficha
  const ASENTAR = 2500;            // ms tras ver el nombre, para que carguen dirección, web y teléfono
  const ESPERA_LISTA = 20000;      // ms esperando a que salga la lista de resultados
  const MAX_DESPLAZAR = 120000;    // ms desplazándose por la lista como mucho
  const MAX_NEGOCIOS = 250;
  const QUIETA = 3;                // vueltas seguidas sin resultados nuevos: la lista ya no crece

  // La espera la cuenta background.js: en una pestaña que no se ve, Edge y Chrome retrasan los setTimeout de la
  // página hasta un minuto, y la lectura de una lista pasaba del plazo («no se pudo leer a tiempo»).
  const esperaLocal = (ms) => new Promise((ok) => setTimeout(ok, ms));
  const espera = (ms) => chrome.runtime.sendMessage({ tipo: "esperar", ms }).catch(() => esperaLocal(ms));
  // Avisa a background.js de que sigue trabajando (así Chrome no lo duerme durante una lista larga).
  const latido = () => chrome.runtime.sendMessage({ tipo: "latido" }).catch(() => {});

  async function ficha(urlTarea) {
    const inicio = Date.now();
    let visto = null;
    while (Date.now() - inicio < ESPERA_FICHA) {
      const estado = RadarMaps.estadoPagina(document, location);
      if (estado !== "normal") return { estado };
      const negocio = RadarMaps.leerFicha(document, location, urlTarea);
      if (negocio) {
        visto = visto || Date.now();
        if (Date.now() - visto >= ASENTAR) return { estado: "ficha", negocio: RadarMaps.leerFicha(document, location, urlTarea) };
      } else if (Date.now() - inicio > 6000 && RadarMaps.sinResultados(document)) {
        return { estado: "no_existe" };
      }
      await espera(500);
    }
    return { estado: "error", motivo: "la ficha no cargó (¿ha cambiado Google Maps?)" };
  }

  async function buscar() {
    const inicio = Date.now();
    let feed = null;
    while (Date.now() - inicio < ESPERA_LISTA) {
      const estado = RadarMaps.estadoPagina(document, location);
      if (estado !== "normal") return { estado };
      feed = document.querySelector('[role="feed"]');
      if (feed && feed.querySelector('[role="article"]')) break;
      // Con un solo resultado, Maps abre directamente su ficha.
      if (!feed && location.pathname.startsWith("/maps/place/")) {
        const r = await ficha(location.href);
        if (r.estado === "ficha") return { estado: "resultados", negocios: [r.negocio], completa: true };
        return r.estado === "no_existe" ? { estado: "resultados", negocios: [], completa: true } : r;
      }
      if (Date.now() - inicio > 6000 && RadarMaps.sinResultados(document)) {
        return { estado: "resultados", negocios: [], completa: true };
      }
      await espera(500);
    }
    if (!feed) return { estado: "error", motivo: "no salió la lista de resultados (¿ha cambiado Google Maps?)" };
    let antes = 0, quieta = 0;
    while (Date.now() - inicio < MAX_DESPLAZAR && !RadarMaps.finDeLista(document)) {
      feed.scrollTop = feed.scrollHeight;
      // En una pestaña que no se ve el navegador no avisa del desplazamiento (va con los fotogramas, que se paran):
      // se avisa a mano para que Maps cargue la tanda siguiente. Si aun así no llega al final, la rejilla se divide.
      feed.dispatchEvent(new Event("scroll"));
      await espera(1200 + Math.random() * 800);  // 1,2–2 s por tanda (antes 1,8–3 s; 2026-12-10)
      latido();
      const ahora = feed.querySelectorAll('[role="article"]').length;
      quieta = ahora > antes ? 0 : quieta + 1;
      antes = ahora;
      if (quieta >= QUIETA || ahora >= MAX_NEGOCIOS) break;
    }
    const negocios = RadarMaps.leerLista(document).slice(0, MAX_NEGOCIOS);
    if (!negocios.length) return { estado: "error", motivo: "la lista no tenía negocios que leer (¿ha cambiado Google Maps?)" };
    return { estado: "resultados", negocios, completa: RadarMaps.finDeLista(document) };
  }

  chrome.runtime.onMessage.addListener((mensaje, _remitente, responder) => {
    if (!mensaje || (mensaje.tipo !== "ficha" && mensaje.tipo !== "buscar")) return false;
    const trabajo = mensaje.tipo === "ficha" ? ficha(String(mensaje.url || "")) : buscar();
    trabajo.then(responder, (error) => responder({ estado: "error", motivo: String(error) }));
    return true;  // respuesta asíncrona
  });
})();
