// Radar · Instagram — corre en instagram.com (mundo aislado). Guarda en memoria los JSON que pasa gancho.js
// y, solo cuando background.js lo pide para la pestaña de Radar, lee con RadarParser el perfil de la cola o
// busca una empresa por su nombre.
// Para leer un perfil no hace clic ni se desplaza. Para buscar hace lo que haría una persona: pulsa el botón de
// búsqueda, escribe el nombre en la barra y mira las cuentas que salen (solo las 3 primeras: decidido por el
// usuario el 2026-12-09). No publica, no sigue ni escribe nada más en Instagram.
(function () {
  "use strict";

  const MAX_GUARDADOS = 60;
  const ESPERA_MAXIMA = 15000;  // ms esperando a que la página cargue los datos del perfil
  const ESPERA_MINIMA = 4000;   // ms antes de dar por buenas las publicaciones (llegan después de la cuenta)
  const ESPERA_BARRA = 8000;        // ms esperando a que salga la barra de búsqueda
  const ESPERA_RESULTADOS = 12000;  // ms esperando a que salgan las cuentas de la búsqueda
  const QUIETOS = 3;                // vueltas seguidas (de 400 ms) con los mismos resultados para darlos por buenos
  const ESPERA_PANEL = 1000;        // ms tras abrir la barra, para que salgan los recientes antes de mirar qué había
  const MINIMO_RESULTADOS = 1500;   // ms tras escribir antes de dar resultados por buenos
  const MAX_RESULTADOS = 3;         // solo cuentan los 3 primeros resultados
  // Rutas de instagram.com que no son perfiles (instagram.com/explore/, /reels/...).
  const RESERVADAS = new Set(["explore", "reels", "reel", "p", "tv", "stories", "direct", "accounts", "about",
    "legal", "developer", "web", "emails", "challenge", "your_activity", "notifications", "lite", "session",
    "privacy", "help", "directory", "locations", "topics", "ar", "threads"]);
  const PERFIL = /^\/([A-Za-z0-9._]{1,30})\/?$/;
  const guardados = [];
  const scriptsLeidos = new WeakSet();
  let deLaBusqueda = null;  // JSON que llegan mientras se busca (para los nombres de las cuentas)

  window.addEventListener("message", (evento) => {
    if (evento.source !== window || !evento.data || evento.data.fuente !== "radar-ig") return;
    guardados.push(evento.data.datos);
    if (guardados.length > MAX_GUARDADOS) guardados.shift();
    if (deLaBusqueda && deLaBusqueda.length < MAX_GUARDADOS) deLaBusqueda.push(evento.data.datos);
  });

  const espera = (ms) => new Promise((ok) => setTimeout(ok, ms));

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

  // --- Búsqueda por el nombre, con la barra de búsqueda -------------------------------------------

  function campoDeBusqueda() {
    return document.querySelector('input[aria-label*="squeda" i], input[aria-label*="search" i],' +
                                  ' input[placeholder="Buscar" i], input[placeholder="Search" i]');
  }

  function botonDeBusqueda() {
    for (const svg of document.querySelectorAll("svg[aria-label]")) {
      if (/^(b[uú]squeda|buscar|search)$/i.test((svg.getAttribute("aria-label") || "").trim())) {
        return svg.closest('a, button, [role="link"], [role="button"]');
      }
    }
    return null;
  }

  /** La barra de búsqueda: la que ya está en la página o la que sale al pulsar el botón de búsqueda. */
  async function abrirBarra() {
    const inicio = Date.now();
    let pulsado = false;
    while (Date.now() - inicio < ESPERA_BARRA) {
      const campo = campoDeBusqueda();
      if (campo) return campo;
      const boton = !pulsado && botonDeBusqueda();
      if (boton) {
        boton.click();
        pulsado = true;
      }
      await espera(300);
    }
    return null;
  }

  /** Escribe en la barra como lo haría el teclado: React solo se entera con el evento "input". */
  function escribir(campo, texto) {
    // En una pestaña en segundo plano el navegador no da el foco de verdad: se avisa a la página igualmente.
    campo.click();
    campo.focus();
    campo.dispatchEvent(new FocusEvent("focus"));
    campo.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    const poner = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    poner.call(campo, texto);
    campo.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: texto }));
    const ultima = texto.slice(-1);
    campo.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true, key: ultima }));
  }

  /** Cuentas de la respuesta que Instagram manda a la barra (listas "users" de elementos {position, user}),
   * en el orden en que las enseña. Nada de otras respuestas (las publicaciones de /explore/ no van en "users"),
   * ni de las que solo traen cuentas que ya estaban en la página antes de escribir (los recientes que lleguen
   * tarde): para esas se miran los resultados pintados. */
  /** Instagram contestó a la búsqueda con su lista de cuentas («users») vacía y no llegó ninguna cuenta nueva: la
   * búsqueda funcionó y no hay nada que proponer. Una lista con solo cuentas ya vistas no cuenta (puede ser otra
   * petición de la página, no la respuesta a la barra). */
  function contestoSinCuentas(jsons, yaVistas) {
    let contesto = false;
    for (const json of jsons) {
      const pila = [json];
      let nodos = 0;
      while (pila.length && nodos < 50000) {
        const o = pila.pop();
        nodos += 1;
        if (!o || typeof o !== "object") continue;
        if (!Array.isArray(o) && Array.isArray(o.users) && o.users.length === 0) contesto = true;
        for (const v of Array.isArray(o) ? o : Object.values(o)) if (v && typeof v === "object") pila.push(v);
      }
      if (cuentasDe(json).some((c) => !yaVistas.has(c.usuario.toLowerCase()))) return false;
    }
    return contesto;
  }

  function cuentasDeLaRed(jsons, yaVistas) {
    for (const json of jsons) {
      const cuentas = cuentasDe(json);
      if (cuentas.some((c) => !yaVistas.has(c.usuario.toLowerCase()))) return cuentas;
    }
    return [];
  }

  function cuentasDe(json) {
    const salida = [];
    const vistas = new Set();
    const pila = [json];
    let nodos = 0;
    while (pila.length && nodos < 50000) {
      const o = pila.pop();
      nodos += 1;
      if (!o || typeof o !== "object") continue;
      if (Array.isArray(o)) {
        for (const x of o) pila.push(x);
        continue;
      }
      const lista = Array.isArray(o.users) ? o.users.filter((u) => u && u.user && typeof u.user.username === "string") : [];
      if (lista.length) {
        lista.sort((a, b) => (Number.isFinite(a.position) ? a.position : 1e9) - (Number.isFinite(b.position) ? b.position : 1e9));
        for (const u of lista) {
          const usuario = u.user.username;
          if (!/^[A-Za-z0-9._]{1,30}$/.test(usuario) || vistas.has(usuario.toLowerCase())) continue;
          vistas.add(usuario.toLowerCase());
          salida.push({ usuario, nombre: typeof u.user.full_name === "string" ? u.user.full_name.slice(0, 120) || null : null });
        }
        continue;
      }
      for (const v of Object.values(o)) if (v && typeof v === "object") pila.push(v);
    }
    return salida;
  }

  /** Enlaces a perfiles que no estaban antes de escribir (ni el propio perfil del menú ni los recientes),
   * en el orden en que salen, sin repetir y fuera de las publicaciones. */
  function perfilesNuevos(antes) {
    const salida = [];
    const vistos = new Set();
    for (const a of document.querySelectorAll("a[href]")) {
      if (antes.has(a) || a.closest("article")) continue;
      let ruta;
      try { ruta = new URL(a.getAttribute("href"), location.origin); } catch (_) { continue; }
      const m = ruta.origin === location.origin && PERFIL.exec(ruta.pathname);
      if (!m || RESERVADAS.has(m[1].toLowerCase()) || vistos.has(m[1].toLowerCase())) continue;
      vistos.add(m[1].toLowerCase());
      salida.push({ usuario: m[1], enlace: a });
    }
    return salida;
  }

  /** El nombre de la cuenta: el de los datos que pidió la búsqueda o, si no, la línea del resultado que no es
   * el usuario ("Inmobiliaria Sol • 1.240 seguidores" → "Inmobiliaria Sol"). */
  function nombreDe(resultado, nombres) {
    const deLosDatos = nombres.get(resultado.usuario.toLowerCase());
    if (deLosDatos) return deLosDatos;
    const lineas = (resultado.enlace.innerText || resultado.enlace.textContent || "").split("\n")
      .map((l) => l.trim()).filter(Boolean);
    const otra = lineas.find((l) => l.toLowerCase() !== resultado.usuario.toLowerCase());
    return otra ? otra.split(/\s+[•·]\s+/)[0].slice(0, 120) : null;
  }

  function sinResultados() {
    return /No se han encontrado resultados|No results found/i.test((document.body && document.body.innerText) || "");
  }

  /** Escribe la consulta en la barra de búsqueda y devuelve los 3 primeros resultados que son cuentas, en orden;
   * el panel decide cuál es de la empresa. Las cuentas salen de la respuesta de Instagram a la barra o, si no
   * llega, de los resultados que pinta la página. */
  async function buscar(consulta) {
    const estado = estadoDeLaPagina();
    if (estado === "login" || estado === "verificacion") return { estado };
    if (!consulta) return { estado: "error", motivo: "búsqueda sin texto" };
    const campo = await abrirBarra();
    if (!campo) return { estado: "error", motivo: "no se encontró la barra de búsqueda (¿ha cambiado Instagram?)" };
    await espera(ESPERA_PANEL);
    const antes = new Set(document.querySelectorAll("a[href]"));
    const yaVistas = new Set(perfilesNuevos(new Set()).map((r) => r.usuario.toLowerCase()));
    deLaBusqueda = [];
    try {
      escribir(campo, consulta);
      const inicio = Date.now();
      let firma = "", quietos = 0, primeros = [];
      while (Date.now() - inicio < ESPERA_RESULTADOS) {
        await espera(400);
        const ahora = estadoDeLaPagina();
        if (ahora === "login" || ahora === "verificacion") return { estado: ahora };
        const deLaRed = cuentasDeLaRed(deLaBusqueda, yaVistas);
        if (deLaRed.length && Date.now() - inicio >= MINIMO_RESULTADOS) {
          return { estado: "resultados", cuentas: deLaRed.slice(0, MAX_RESULTADOS) };
        }
        primeros = perfilesNuevos(antes).slice(0, MAX_RESULTADOS);
        const nueva = primeros.map((r) => r.usuario.toLowerCase()).join(",");
        quietos = nueva === firma ? quietos + 1 : 0;
        firma = nueva;
        if (primeros.length && quietos >= QUIETOS && Date.now() - inicio >= MINIMO_RESULTADOS) break;
        if (!primeros.length && Date.now() - inicio > 3000 && sinResultados()) return { estado: "resultados", cuentas: [] };
      }
      if (!primeros.length && contestoSinCuentas(deLaBusqueda, yaVistas)) return { estado: "resultados", cuentas: [] };
      if (!primeros.length) {
        // Lo que vio, para saber dónde falla (sin datos de nadie): lo escrito, respuestas y enlaces nuevos.
        const visto = `barra «${campo.isConnected ? campo.value : "(ya no está)"}», ${deLaBusqueda.length} respuestas,` +
          ` ${perfilesNuevos(antes).length} perfiles y ${document.querySelectorAll("a[href]").length - antes.size} enlaces nuevos,` +
          ` pestaña ${document.visibilityState}`;
        return { estado: "error", motivo: `la búsqueda no enseñó ninguna cuenta (${visto})` };
      }
      const nombres = new Map(RadarParser.cuentas(deLaBusqueda).map((c) => [c.usuario.toLowerCase(), c.nombre]));
      return { estado: "resultados", cuentas: primeros.map((r) => ({ usuario: r.usuario, nombre: nombreDe(r, nombres) })) };
    } finally {
      deLaBusqueda = null;
    }
  }

  chrome.runtime.onMessage.addListener((mensaje, _remitente, responder) => {
    if (!mensaje || (mensaje.tipo !== "leer" && mensaje.tipo !== "buscar")) return false;
    const trabajo = mensaje.tipo === "buscar" ? buscar(String(mensaje.consulta || "").trim())
      : leer(String(mensaje.usuario || ""));
    trabajo.then(responder, (error) => responder({ estado: "error", motivo: String(error) }));
    return true;  // respuesta asíncrona
  });
})();
