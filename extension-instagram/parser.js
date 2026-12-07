// Radar · Instagram — lector de lo que carga la página de un perfil.
//
// Instagram carga los datos del perfil en JSON (en la propia página o con peticiones a su web). Este lector
// recorre esos JSON y se queda SOLO con lo que guarda Radar de la cuenta del negocio:
//   - de la cuenta: usuario, seguidores, nº de publicaciones, bio, web, si es privada o profesional;
//   - de cada publicación de ESA cuenta: fecha, tipo, "me gusta", comentarios, vistas, enlace y nº de hashtags;
//   - su teléfono de contacto, si lo enseña: solo para confirmar que la cuenta es de la empresa (no se guarda).
// Nada de sus seguidores, de quién comenta ni de la cuenta con la que se navega.
//
// En la búsqueda por nombre (`cuentas`), solo el usuario y el nombre de las cuentas que salen: el panel se
// queda con las que encajan con el nombre de la empresa y descarta el resto.
//
// Instagram cambia sus JSON a menudo: el lector busca por nombres de campo conocidos (formato antiguo
// "edge_..." y el nuevo "xdt_...") en vez de depender de una ruta fija. Pruebas: pruebas/pruebas.html.

(function (global) {
  "use strict";

  const MAX_NODOS = 200000;
  const MAX_PROFUNDIDAD = 60;
  const MAX_PUBLICACIONES = 50;
  const HASHTAG = /#[\p{L}\p{N}_]+/gu;

  function cifra(valor) {
    return Number.isInteger(valor) && valor >= 0 ? valor : null;
  }

  function primera(...valores) {
    for (const v of valores) if (v !== null && v !== undefined) return v;
    return null;
  }

  function texto(valor) {
    return typeof valor === "string" && valor.trim() ? valor.trim() : null;
  }

  // --- Cuenta ---------------------------------------------------------------------------------------

  function esCuenta(o, usuario) {
    return typeof o.username === "string" && o.username.toLowerCase() === usuario &&
      ("follower_count" in o || "edge_followed_by" in o || "media_count" in o ||
       "edge_owner_to_timeline_media" in o || "is_private" in o);
  }

  function telefonoDe(o) {
    const publico = texto(o.public_phone_number);
    if (publico) return [texto(String(o.public_phone_country_code || "")), publico].filter(Boolean).join(" ").slice(0, 30);
    return primera(texto(o.business_phone_number), texto(o.contact_phone_number));
  }

  function datosCuenta(o) {
    return {
      telefono: telefonoDe(o),
      usuario: o.username,
      seguidores: primera(cifra(o.follower_count), cifra(o.edge_followed_by && o.edge_followed_by.count)),
      publicaciones: primera(cifra(o.media_count),
                             cifra(o.edge_owner_to_timeline_media && o.edge_owner_to_timeline_media.count)),
      biografia: texto(o.biography),
      web: texto(o.external_url),
      privada: o.is_private === true ? true : o.is_private === false ? false : null,
      profesional: o.is_business_account === true || o.is_professional_account === true ||
                   o.account_type === 2 || o.account_type === 3,
    };
  }

  function mezclarCuenta(a, b) {
    if (!a) return b;
    const salida = { ...a };
    for (const [k, v] of Object.entries(b)) {
      if (salida[k] === null || salida[k] === undefined || (k === "profesional" && v === true)) salida[k] = v;
    }
    return salida;
  }

  // --- Publicaciones --------------------------------------------------------------------------------

  function propietario(o) {
    const u = o.user || o.owner;
    return u && typeof u.username === "string" ? u.username.toLowerCase() : null;
  }

  function esPublicacion(o, usuario) {
    const momento = primera(cifra(o.taken_at), cifra(o.taken_at_timestamp));
    const codigo = texto(o.code) || texto(o.shortcode);
    // Solo publicaciones de la cuenta: con su propietario a la vista (las sugeridas o etiquetadas son de otros).
    return momento !== null && codigo !== null && propietario(o) === usuario;
  }

  function tipo(o) {
    if (o.product_type === "clips") return "reel";
    if (o.media_type === 2) return "video";
    if (o.media_type === 8) return "carrusel";
    if (o.media_type === 1) return "imagen";
    const nombre = String(o.__typename || "");
    if (/Sidecar/.test(nombre)) return "carrusel";
    if (/Video/.test(nombre) || o.is_video === true) return "video";
    return "imagen";
  }

  function textoPublicacion(o) {
    if (o.caption && typeof o.caption.text === "string") return o.caption.text;
    const aristas = o.edge_media_to_caption && o.edge_media_to_caption.edges;
    if (Array.isArray(aristas) && aristas[0] && aristas[0].node && typeof aristas[0].node.text === "string") {
      return aristas[0].node.text;
    }
    return "";
  }

  function publicacion(o) {
    const momento = primera(cifra(o.taken_at), cifra(o.taken_at_timestamp));
    const t = tipo(o);
    const codigo = texto(o.code) || texto(o.shortcode);
    const ocultos = o.like_and_view_counts_disabled === true;
    return {
      fecha: new Date(momento * 1000).toISOString().slice(0, 10),
      tipo: t,
      likes: ocultos ? null : primera(cifra(o.like_count), cifra(o.edge_liked_by && o.edge_liked_by.count),
                                      cifra(o.edge_media_preview_like && o.edge_media_preview_like.count)),
      comentarios: primera(cifra(o.comment_count), cifra(o.edge_media_to_comment && o.edge_media_to_comment.count)),
      vistas: t === "reel" || t === "video"
        ? primera(cifra(o.play_count), cifra(o.ig_play_count), cifra(o.view_count), cifra(o.video_view_count),
                  cifra(o.video_play_count))
        : null,
      enlace: /^[A-Za-z0-9_-]{1,64}$/.test(codigo)
        ? `https://www.instagram.com/${t === "reel" ? "reel" : "p"}/${codigo}/` : null,
      hashtags: (textoPublicacion(o).match(HASHTAG) || []).length,
    };
  }

  // --- Recorrido ------------------------------------------------------------------------------------

  function nuevo() {
    return { cuenta: null, publicaciones: new Map() };
  }

  /** Añade a `acumulado` lo que haya de `usuario` en un JSON cualquiera. */
  function recorrer(json, usuario, acumulado) {
    usuario = String(usuario || "").replace(/^@/, "").toLowerCase();
    const pila = [[json, 0]];
    let vistos = 0;
    while (pila.length && vistos < MAX_NODOS) {
      const [o, profundidad] = pila.pop();
      vistos += 1;
      if (!o || typeof o !== "object" || profundidad > MAX_PROFUNDIDAD) continue;
      if (Array.isArray(o)) {
        for (const x of o) pila.push([x, profundidad + 1]);
        continue;
      }
      if (esCuenta(o, usuario)) acumulado.cuenta = mezclarCuenta(acumulado.cuenta, datosCuenta(o));
      if (esPublicacion(o, usuario)) {
        const codigo = texto(o.code) || texto(o.shortcode);
        if (!acumulado.publicaciones.has(codigo)) acumulado.publicaciones.set(codigo, publicacion(o));
      }
      for (const v of Object.values(o)) if (v && typeof v === "object") pila.push([v, profundidad + 1]);
    }
    return acumulado;
  }

  // --- Cifras de la etiqueta og:description (respaldo) -------------------------------------------

  /** "1.234" → 1234; "1,2 mil" → 1200; "12.5K" → 12500; "3 M" → 3000000. */
  function leerCifra(t) {
    const m = String(t).trim().match(/^([\d.,]+)\s*(k|m|mil|mill(?:ones|ón)?|millones)?$/i);
    if (!m) return null;
    let numero = m[1];
    const sufijo = (m[2] || "").toLowerCase();
    let multiplica = 1;
    if (sufijo === "k" || sufijo === "mil") multiplica = 1000;
    else if (sufijo) multiplica = 1000000;
    if (multiplica > 1) {
      numero = numero.replace(",", ".");
      const valor = parseFloat(numero);
      return Number.isFinite(valor) ? Math.round(valor * multiplica) : null;
    }
    const entero = parseInt(numero.replace(/[.,]/g, ""), 10);
    return Number.isFinite(entero) ? entero : null;
  }

  /** Seguidores y publicaciones de "1,234 Followers, 56 Following, 78 Posts - …" (o en español). */
  function deDescripcion(descripcion) {
    const salida = { seguidores: null, publicaciones: null };
    const partes = String(descripcion || "").split(" - ")[0].split(/,\s+(?=[\d])/);
    for (const parte of partes) {
      const m = parte.trim().match(/^([\d.,]+(?:\s*(?:k|m|mil|millones|mill\.?))?)\s+(.+)$/i);
      if (!m) continue;
      const etiqueta = m[2].toLowerCase();
      const valor = leerCifra(m[1].replace(/\.$/, ""));
      if (/^(followers|seguidores)/.test(etiqueta)) salida.seguidores = valor;
      else if (/^(posts|publicaciones)/.test(etiqueta)) salida.publicaciones = valor;
    }
    return salida;
  }

  // --- Resultado ------------------------------------------------------------------------------------

  /** Lo que se manda al panel: {estado: "leida"|"privada", datos}, o null si aún no hay datos de la cuenta. */
  function resultado(acumulado) {
    const c = acumulado.cuenta;
    if (!c) return null;
    const medios = [...acumulado.publicaciones.values()]
      .sort((a, b) => (a.fecha < b.fecha ? 1 : a.fecha > b.fecha ? -1 : 0))
      .slice(0, MAX_PUBLICACIONES);
    const privada = c.privada === true;
    return {
      estado: privada ? "privada" : "leida",
      datos: {
        usuario: c.usuario,
        seguidores: c.seguidores,
        publicaciones: c.publicaciones,
        biografia: c.biografia ? c.biografia.slice(0, 300) : null,
        web: c.web,
        telefono: c.telefono ? String(c.telefono).slice(0, 30) : null,
        profesional: c.profesional === true,
        parcial: !privada && c.publicaciones !== null && medios.length < c.publicaciones,
        medios: privada ? [] : medios,
      },
    };
  }

  // --- Búsqueda por nombre -------------------------------------------------------------------------

  const USUARIO = /^[A-Za-z0-9._]{1,30}$/;

  /** Cuentas que salen en una lista de JSON (resultados de la búsqueda): [{usuario, nombre}], sin repetir. */
  function cuentas(jsons, maximo = 60) {
    const salida = [];
    const vistas = new Set();
    for (const json of jsons) {
      const pila = [[json, 0]];  // en anchura y en orden: primero las cuentas que la página pone antes
      let vistos = 0;
      while (vistos < pila.length && vistos < MAX_NODOS && salida.length < maximo) {
        const [o, profundidad] = pila[vistos];
        vistos += 1;
        if (!o || typeof o !== "object" || profundidad > MAX_PROFUNDIDAD) continue;
        if (Array.isArray(o)) {
          for (const x of o) pila.push([x, profundidad + 1]);
          continue;
        }
        if (typeof o.username === "string" && USUARIO.test(o.username) && "full_name" in o &&
            !vistas.has(o.username.toLowerCase())) {
          vistas.add(o.username.toLowerCase());
          salida.push({ usuario: o.username, nombre: texto(o.full_name) });
        }
        for (const v of Object.values(o)) if (v && typeof v === "object") pila.push([v, profundidad + 1]);
      }
    }
    return salida;
  }

  const RadarParser = { nuevo, recorrer, resultado, leerCifra, deDescripcion, cuentas };
  global.RadarParser = RadarParser;
  if (typeof module !== "undefined" && module.exports) module.exports = RadarParser;
})(typeof globalThis !== "undefined" ? globalThis : this);
