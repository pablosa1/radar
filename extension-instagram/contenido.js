// Radar · Instagram — corre en instagram.com (mundo aislado). Guarda en memoria los JSON que pasa gancho.js
// y, solo cuando background.js lo pide para la pestaña de Radar, lee con RadarParser el perfil de la cola.
// No hace clic, no se desplaza por la página y no escribe nada en Instagram.
(function () {
  "use strict";

  const MAX_GUARDADOS = 60;
  const ESPERA_MAXIMA = 15000;  // ms esperando a que la página cargue los datos del perfil
  const ESPERA_MINIMA = 4000;   // ms antes de dar por buenas las publicaciones (llegan después de la cuenta)
  const guardados = [];
  const scriptsLeidos = new WeakSet();

  window.addEventListener("message", (evento) => {
    if (evento.source !== window || !evento.data || evento.data.fuente !== "radar-ig") return;
    guardados.push(evento.data.datos);
    if (guardados.length > MAX_GUARDADOS) guardados.shift();
  });

  function scriptsDeLaPagina() {
    const salida = [];
    for (const s of document.querySelectorAll('script[type="application/json"]')) {
      if (scriptsLeidos.has(s)) continue;
      scriptsLeidos.add(s);
      const t = s.textContent || "";
      if (t.length > 8 * 1024 * 1024 || !/username/.test(t)) continue;
      try { salida.push(JSON.parse(t)); } catch (_) { /* no es JSON */ }
    }
    return salida;
  }

  /** Lo que la página dice de sí misma: login, verificación o perfil que no existe. */
  function estadoDeLaPagina() {
    const ruta = location.pathname;
    if (ruta.startsWith("/accounts/login") || ruta.startsWith("/accounts/emailsignup")) return "login";
    if (ruta.startsWith("/challenge") || ruta.includes("/suspended") || ruta.startsWith("/accounts/disabled")) {
      return "verificacion";
    }
    const titulo = document.title || "";
    const cuerpo = (document.body && document.body.innerText) || "";
    if (/Page not found|Página no encontrada/i.test(titulo) ||
        /Sorry, this page isn't available|esta página no está disponible/i.test(cuerpo)) return "no_existe";
    if (document.querySelector('input[name="password"]') && !/\/[A-Za-z0-9._]+\/?$/.test(ruta)) return "login";
    return null;
  }

  function descripcion() {
    const meta = document.querySelector('meta[property="og:description"]');
    return meta ? meta.getAttribute("content") : "";
  }

  async function leer(usuario) {
    const inicio = Date.now();
    const deLaPagina = [];
    let acumulado = RadarParser.nuevo();
    while (Date.now() - inicio < ESPERA_MAXIMA) {
      const estado = estadoDeLaPagina();
      if (estado) return { estado };
      deLaPagina.push(...scriptsDeLaPagina());
      acumulado = RadarParser.nuevo();
      for (const json of [...deLaPagina, ...guardados]) RadarParser.recorrer(json, usuario, acumulado);
      const r = RadarParser.resultado(acumulado);
      const listo = r && (r.estado === "privada" || r.datos.medios.length > 0 || r.datos.publicaciones === 0);
      if (listo && Date.now() - inicio >= ESPERA_MINIMA) return r;
      await new Promise((ok) => setTimeout(ok, 500));
    }
    const r = RadarParser.resultado(acumulado);
    if (r && (r.estado === "privada" || r.datos.medios.length > 0 || r.datos.publicaciones === 0)) return r;
    // Sin publicaciones legibles: no se manda nada (sería decir que no publica). Se anota como error.
    const cifras = RadarParser.deDescripcion(descripcion());
    return {
      estado: "error",
      motivo: r ? "se leyó la cuenta pero no sus publicaciones (¿ha cambiado Instagram?)"
        : cifras.seguidores !== null ? "solo se ven las cifras de la cabecera (¿ha cambiado Instagram?)"
        : "no se encontraron los datos del perfil",
    };
  }

  chrome.runtime.onMessage.addListener((mensaje, _remitente, responder) => {
    if (!mensaje || mensaje.tipo !== "leer") return false;
    leer(String(mensaje.usuario || "")).then(responder, (error) => responder({ estado: "error", motivo: String(error) }));
    return true;  // respuesta asíncrona
  });
})();
