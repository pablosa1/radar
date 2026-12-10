// Radar · Maps — lee lo que enseña Google Maps, sin pedir nada: la ficha de un negocio y la lista de una búsqueda.
// Solo saca información pública del negocio (nombre, enlace, web, dirección, teléfono, tipo y si está cerrado).
// Nunca reseñas, valoraciones, fotos, horarios ni personas (decidido por el usuario el 2026-12-09, docs/05).
// Se apoya en lo que menos cambia de la página: los roles (feed, article, main), los data-item-id de la ficha
// y el texto, no en las clases, que Google cambia a menudo.
(function (global) {
  "use strict";

  const CERRADO_DEFINITIVO = /^(cerrado (permanentemente|definitivamente)|permanently closed)$/i;
  const CERRADO_TEMPORAL = /^(cerrado temporalmente|temporarily closed)$/i;
  const TELEFONO = /^(\+\d{1,3}\s?)?\d[\d\s]{6,14}\d$/;
  const VALORACION = /^\d[,.]\d\s*(\(\d[\d.,]*\))?$|^(sin reseñas|no reviews)$/i;
  const BOTONES = /^(sitio web|website|cómo llegar|directions|llamar|call|reservar|pedir|order|book|patrocinado|sponsored|compartir|share)$/i;
  const HORARIO = /^(abierto|cerrado|cierra|abre|apertura|open|closed|closes|opens)(\s|$|:)/i;
  const FIN_DE_LISTA = /has llegado al final de la lista|you've reached the end of the list/i;
  const NO_ENCUENTRA = /google maps no (encuentra|puede encontrar)|no se han encontrado resultados|can't find|no results found/i;
  const TRAFICO = /tráfico inusual|unusual traffic|no eres un robot|not a robot/i;

  function texto(el) {
    return el ? (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim() : "";
  }

  function coordenadas(url) {
    const m = /!3d(-?\d{1,3}\.\d+)!4d(-?\d{1,3}\.\d+)/.exec(url || "") || /@(-?\d{1,3}\.\d+),(-?\d{1,3}\.\d+)/.exec(url || "");
    return m ? { lat: Number(m[1]), lon: Number(m[2]) } : { lat: null, lon: null };
  }

  function esFicha(url) {
    return /^https:\/\/www\.google\.[a-z.]+\/maps\/place\//.test(url || "") && /!1s0x[0-9a-f]+:0x[0-9a-f]+/i.test(url || "");
  }

  function estadoDeTexto(segmento) {
    if (CERRADO_DEFINITIVO.test(segmento)) return "cerrado_definitivo";
    if (CERRADO_TEMPORAL.test(segmento)) return "cerrado_temporal";
    return null;
  }

  /** captcha, cookies o normal: lo que obliga a parar sin intentar esquivarlo. */
  function estadoPagina(doc, loc) {
    if (/(^|\.)consent\.google\./.test(loc.hostname)) return "cookies";
    if (loc.pathname.startsWith("/sorry") || TRAFICO.test(texto(doc.body).slice(0, 3000))) return "captcha";
    return "normal";
  }

  /** La ficha abierta (/maps/place/…): null si aún no ha cargado. */
  function leerFicha(doc, loc, urlTarea) {
    const main = doc.querySelector('[role="main"]');
    const h1 = main && main.querySelector("h1");
    const nombre = texto(h1);
    if (!nombre) return null;
    const item = (sel) => main.querySelector(sel);
    const etiqueta = (el, prefijo) => {
      if (!el) return null;
      const valor = (el.getAttribute("aria-label") || texto(el)).replace(prefijo, "").trim();
      return valor || null;
    };
    const direccion = etiqueta(item('[data-item-id="address"]'), /^(dirección|address)\s*:\s*/i);
    const web = item('a[data-item-id="authority"]');
    const tel = item('[data-item-id^="phone:tel:"]');
    let telefono = etiqueta(tel, /^(teléfono|phone)\s*:\s*/i);
    if (telefono && !TELEFONO.test(telefono)) telefono = tel.getAttribute("data-item-id").slice(10) || null;
    const categoria = item('button[jsaction*="category"]');
    let estado = "abierto";
    for (const el of main.querySelectorAll("span, div")) {
      if (el.children.length || el.closest("[data-review-id]")) continue;
      const e = estadoDeTexto(texto(el));
      if (e) { estado = e; break; }
    }
    const url = esFicha(loc.href) ? loc.href : urlTarea;
    const { lat, lon } = coordenadas(loc.href);
    return { nombre, url, web: web ? web.getAttribute("href") : null, telefono, direccion,
             tipo: texto(categoria) || null, estado, lat, lon };
  }

  /** Un resultado de la lista de una búsqueda. Sus líneas: nombre, valoración, «tipo · dirección»,
   * «horario · teléfono» y los botones. */
  function leerArticulo(articulo) {
    const enlace = articulo.querySelector('a[href*="/maps/place/"]');
    if (!enlace || !esFicha(enlace.href)) return null;
    // Un enlace ya visitado trae «·Enlace visitado» pegado al nombre: no es parte del nombre.
    const nombre = (enlace.getAttribute("aria-label") || texto(enlace))
      .replace(/\s*·?\s*(Enlace visitado|Visited link)\s*$/i, "").trim();
    if (!nombre) return null;
    const web = articulo.querySelector('a[data-value="Sitio web"], a[data-value="Website"], a[aria-label^="Visitar el sitio web"], a[aria-label^="Visit "]');
    // Los iconos de Maps son caracteres de uso privado («4,2(51)» + estrella): fuera, o la valoración pasa por dirección.
    const lineas = (articulo.innerText || articulo.textContent || "").split("\n").map((l) => l.replace(/[\ue000-\uf8ff]/g, "").trim())
      .filter((l) => l && l !== nombre && !VALORACION.test(l) && !BOTONES.test(l));
    let tipo = null, direccion = null, telefono = null, estado = "abierto";
    lineas.forEach((linea, i) => {
      const trozos = linea.split("·").map((t) => t.trim()).filter(Boolean);
      for (const t of trozos) {
        if (!telefono && TELEFONO.test(t) && t.replace(/\D/g, "").length >= 9) telefono = t;
        const e = estadoDeTexto(t);
        if (e) estado = e;
      }
      if (i === 0 && trozos.length && !estadoDeTexto(trozos[0]) && !HORARIO.test(trozos[0]) && !TELEFONO.test(trozos[0])) {
        if (trozos.length === 1 && /\d/.test(trozos[0])) {
          direccion = trozos[0];  // sin tipo de negocio: solo la dirección (los tipos no llevan números)
        } else {
          tipo = trozos[0];
          if (trozos.length > 1 && !TELEFONO.test(trozos[trozos.length - 1])) direccion = trozos[trozos.length - 1];
        }
      }
    });
    const { lat, lon } = coordenadas(enlace.href);
    return { nombre, url: enlace.href, web: web ? web.getAttribute("href") : null, telefono, direccion, tipo,
             estado, lat, lon };
  }

  function leerLista(doc) {
    const feed = doc.querySelector('[role="feed"]');
    if (!feed) return [];
    const vistos = new Set();
    const salida = [];
    for (const articulo of feed.querySelectorAll('[role="article"]')) {
      const n = leerArticulo(articulo);
      if (!n) continue;
      const id = (/!1s(0x[0-9a-f]+:0x[0-9a-f]+)/i.exec(n.url) || [])[1];
      if (!id || vistos.has(id.toLowerCase())) continue;
      vistos.add(id.toLowerCase());
      salida.push(n);
    }
    return salida;
  }

  function finDeLista(doc) {
    const feed = doc.querySelector('[role="feed"]');
    return !!feed && FIN_DE_LISTA.test(texto(feed));
  }

  function sinResultados(doc) {
    const main = doc.querySelector('[role="main"]') || doc.body;
    return NO_ENCUENTRA.test(texto(main).slice(0, 2000));
  }

  global.RadarMaps = { estadoPagina, leerFicha, leerArticulo, leerLista, finDeLista, sinResultados, esFicha };
})(typeof window !== "undefined" ? window : globalThis);
