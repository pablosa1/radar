/* Mapa de las empresas de un lote (panel de Radar). Sin librerías ni teselas de internet: dibuja las
   provincias de /static/provincias.json (IGN) y un punto por empresa, con su grupo.
   - Clic en una provincia: filtra la tabla por esa provincia.
   - "Filtrar por esta zona": filtra la tabla por lo que se ve en el mapa (zoom con la rueda o los botones,
     arrastrar para moverse).
   - Clic en un punto: ficha de la empresa.
   Canarias va en un recuadro, desplazada hacia la península, como en los mapas de España. */
(function () {
  "use strict";
  const caja = document.getElementById("mapa");
  const fuente = document.getElementById("datos-mapa");
  if (!caja || !fuente) return;
  const datos = JSON.parse(fuente.textContent);
  const NS = "http://www.w3.org/2000/svg";
  const RADIO = 5;              // radio de los puntos, en píxeles de pantalla
  const DESPLAZAMIENTO_CANARIAS = [5.5, 6.6];  // grados de longitud y latitud

  // --- Proyección (Mercator en grados) -----------------------------------------------------------------
  const esCanarias = (lon, lat) => lat < 30.5 && lon < -12.5;
  function proyectar(lon, lat) {
    if (esCanarias(lon, lat)) { lon += DESPLAZAMIENTO_CANARIAS[0]; lat += DESPLAZAMIENTO_CANARIAS[1]; }
    return [lon, -Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360)) * 180 / Math.PI];
  }
  function desproyectar(x, y) {
    return [x, (2 * Math.atan(Math.exp(-y * Math.PI / 180)) - Math.PI / 2) * 180 / Math.PI];
  }
  // Recuadro de Canarias, ya desplazado (en coordenadas proyectadas).
  const ESQ1 = proyectar(-18.4, 27.5), ESQ2 = proyectar(-13.2, 29.5);
  const RECUADRO = { x1: ESQ1[0], y1: ESQ2[1], x2: ESQ2[0], y2: ESQ1[1] };
  const enRecuadro = (x, y) => x >= RECUADRO.x1 && x <= RECUADRO.x2 && y >= RECUADRO.y1 && y <= RECUADRO.y2;

  // --- Elementos ---------------------------------------------------------------------------------------
  function el(nombre, atributos, padre) {
    const e = document.createElementNS(NS, nombre);
    for (const [k, v] of Object.entries(atributos || {})) e.setAttribute(k, v);
    if (padre) padre.appendChild(e);
    return e;
  }
  const svg = el("svg", { class: "mapa-svg", role: "img", "aria-label": "Mapa de las empresas del lote" }, caja);
  const capaProvincias = el("g", {}, svg);
  const capaPuntos = el("g", {}, svg);
  const aviso = document.createElement("div");
  aviso.className = "mapa-ficha";
  aviso.hidden = true;
  caja.appendChild(aviso);

  const parametros = new URLSearchParams(location.search);
  const provinciaActual = datos.provincia || parametros.get("provincia") || "";
  function irCon(cambios) {
    const p = new URLSearchParams(location.search);
    for (const [k, v] of Object.entries(cambios)) { if (v) p.set(k, v); else p.delete(k); }
    p.delete("aviso");
    location.search = p.toString();
  }

  // --- Vista (viewBox) ---------------------------------------------------------------------------------
  let vista = { x: -10, y: -44, w: 15, h: 10 };
  function aplicar() {
    svg.setAttribute("viewBox", `${vista.x} ${vista.y} ${vista.w} ${vista.h}`);
    situarPuntos();
  }
  function escala() {  // unidades del mapa por píxel de pantalla
    const r = svg.getBoundingClientRect();
    return Math.max(vista.w / (r.width || 1), vista.h / (r.height || 1));
  }
  function encajar(x1, y1, x2, y2, margen, minimo) {
    const r = svg.getBoundingClientRect();
    const proporcion = (r.width || 800) / (r.height || 420);
    minimo = minimo || 0.6;  // ancho mínimo en grados: con pocos puntos juntos no se acerca de más
    let w = Math.max(x2 - x1, minimo) * (1 + margen), h = Math.max(y2 - y1, minimo * 0.66) * (1 + margen);
    if (w / h > proporcion) h = w / proporcion; else w = h * proporcion;
    vista = { x: (x1 + x2) / 2 - w / 2, y: (y1 + y2) / 2 - h / 2, w, h };
    aplicar();
  }
  function verEspana() {
    const a = proyectar(-9.6, 43.9), b = proyectar(4.4, 34.0);
    encajar(a[0], a[1], b[0], b[1], 0.04);
  }
  function verPuntos() {
    if (!puntos.length) return verEspana();
    const xs = puntos.map(p => p.x), ys = puntos.map(p => p.y);
    encajar(Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys), 0.35, 2.5);
  }
  let cajaElegida = null;  // [x1, y1, x2, y2] de la provincia filtrada
  function verElegida() {
    if (!cajaElegida) return verPuntos();
    encajar(...cajaElegida, 0.25);
  }
  function zoom(factor, cx, cy) {
    if (cx === undefined) { cx = vista.x + vista.w / 2; cy = vista.y + vista.h / 2; }
    const w = Math.min(Math.max(vista.w * factor, 0.05), 30);
    const f = w / vista.w;
    vista = { x: cx - (cx - vista.x) * f, y: cy - (cy - vista.y) * f, w, h: vista.h * f };
    aplicar();
  }
  function puntoDelRaton(evento) {
    const r = svg.getBoundingClientRect();
    const s = escala();
    // El viewBox se centra si la proporción no coincide (preserveAspectRatio por defecto).
    const extraX = (r.width * s - vista.w) / 2, extraY = (r.height * s - vista.h) / 2;
    return [vista.x - extraX + (evento.clientX - r.left) * s, vista.y - extraY + (evento.clientY - r.top) * s];
  }

  // --- Puntos ------------------------------------------------------------------------------------------
  const puntos = datos.puntos.map(p => {
    const [x, y] = proyectar(p.lon, p.lat);
    return Object.assign({}, p, { x, y });
  });
  // Varias empresas en el mismo sitio (el centro de un municipio): se reparten en espiral alrededor.
  const porSitio = new Map();
  for (const p of puntos) {
    const clave = p.x.toFixed(4) + "," + p.y.toFixed(4);
    if (!porSitio.has(clave)) porSitio.set(clave, []);
    porSitio.get(clave).push(p);
  }
  for (const grupo of porSitio.values()) {
    grupo.forEach((p, i) => {
      const angulo = i * 2.39996, distancia = i ? 2.2 * Math.sqrt(i + 0.5) : 0;  // espiral de girasol
      p.dx = Math.cos(angulo) * distancia; p.dy = Math.sin(angulo) * distancia;  // en radios
    });
  }
  const ordenGrupos = { descartada: 0, sin: 0, C: 1, B: 2, A: 3 };
  puntos.sort((a, b) => (ordenGrupos[a.grupo] || 0) - (ordenGrupos[b.grupo] || 0));  // A por encima
  for (const p of puntos) {
    p.circulo = el("circle", { class: `punto punto-${p.grupo}${p.precision === "exacta" ? "" : " aprox"}`,
                               tabindex: "0", "aria-label": `${p.nombre}, grupo ${p.grupo}` }, capaPuntos);
    p.circulo.addEventListener("mouseenter", () => mostrar(p));
    p.circulo.addEventListener("focus", () => mostrar(p));
    p.circulo.addEventListener("mouseleave", ocultar);
    p.circulo.addEventListener("blur", ocultar);
    const abrir = () => { location.href = `/empresas/${p.id}?lote=${datos.lote}`; };
    p.circulo.addEventListener("click", abrir);
    p.circulo.addEventListener("keydown", e => { if (e.key === "Enter") abrir(); });
  }
  function situarPuntos() {
    const s = escala(), radio = RADIO * s;
    for (const p of puntos) {
      p.circulo.setAttribute("cx", p.x + p.dx * radio);
      p.circulo.setAttribute("cy", p.y + p.dy * radio);
      p.circulo.setAttribute("r", radio);
      p.circulo.setAttribute("stroke-width", 1.2 * s);
    }
  }
  function mostrar(p) {
    aviso.replaceChildren();
    const titulo = document.createElement("strong");
    titulo.textContent = p.nombre;
    const linea = document.createElement("div");
    linea.textContent = `Grupo ${p.grupo}` + (p.municipio ? ` · ${p.municipio}` : "") +
      (p.provincia && p.provincia !== p.municipio ? ` (${p.provincia})` : "");
    const donde = document.createElement("div");
    donde.className = "pequeno";
    donde.textContent = p.precision === "exacta" ? "Posición exacta: " + p.ubicacion
                                                 : "Posición aproximada: " + p.ubicacion;
    aviso.append(titulo, linea, donde);
    aviso.hidden = false;
  }
  function ocultar() { aviso.hidden = true; }

  // --- Provincias --------------------------------------------------------------------------------------
  const conEmpresas = new Set(datos.puntos.map(p => p.provincia).filter(Boolean));
  function dibujarProvincias(geo) {
    for (const prov of geo.provincias) {
      const nombre = datos.provincias[prov.codigo] || prov.codigo;
      const d = prov.anillos.map(anillo => "M" + anillo.map(([lon, lat]) => {
        const [x, y] = proyectar(lon, lat);
        return x.toFixed(3) + " " + y.toFixed(3);
      }).join("L") + "Z").join("");
      const clases = ["provincia"];
      if (conEmpresas.has(nombre)) clases.push("con-empresas");
      if (nombre === provinciaActual) {
        clases.push("elegida");
        const xy = prov.anillos.flat().map(([lon, lat]) => proyectar(lon, lat));
        const xs = xy.map(c => c[0]), ys = xy.map(c => c[1]);
        cajaElegida = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
      }
      const camino = el("path", { d, class: clases.join(" ") }, capaProvincias);
      el("title", {}, camino).textContent = nombre + (nombre === provinciaActual ? " (filtrada)" : " · clic para filtrar");
      camino.addEventListener("click", e => {
        if (arrastrado) return;
        e.stopPropagation();
        irCon({ provincia: nombre === provinciaActual ? "" : nombre, zona: "" });
      });
    }
    el("rect", { class: "recuadro-canarias", x: RECUADRO.x1, y: RECUADRO.y1, width: RECUADRO.x2 - RECUADRO.x1,
                 height: RECUADRO.y2 - RECUADRO.y1 }, capaProvincias);
  }

  // --- Ratón: rueda y arrastre -------------------------------------------------------------------------
  let arrastre = null, arrastrado = false;
  svg.addEventListener("wheel", e => {
    e.preventDefault();
    const [cx, cy] = puntoDelRaton(e);
    zoom(e.deltaY > 0 ? 1.25 : 0.8, cx, cy);
  }, { passive: false });
  svg.addEventListener("pointerdown", e => {
    arrastre = { x: e.clientX, y: e.clientY, vista: Object.assign({}, vista), s: escala() };
    arrastrado = false;
  });
  window.addEventListener("pointermove", e => {
    if (!arrastre) return;
    const dx = e.clientX - arrastre.x, dy = e.clientY - arrastre.y;
    if (Math.abs(dx) + Math.abs(dy) > 4) arrastrado = true;
    if (!arrastrado) return;
    vista = Object.assign({}, arrastre.vista, { x: arrastre.vista.x - dx * arrastre.s, y: arrastre.vista.y - dy * arrastre.s });
    aplicar();
  });
  window.addEventListener("pointerup", () => { arrastre = null; setTimeout(() => { arrastrado = false; }, 0); });
  svg.addEventListener("dblclick", e => { const [cx, cy] = puntoDelRaton(e); zoom(0.5, cx, cy); });

  // --- Botones -----------------------------------------------------------------------------------------
  function zonaVisible() {
    const r = svg.getBoundingClientRect(), s = escala();
    const x1 = vista.x + vista.w / 2 - r.width * s / 2, x2 = vista.x + vista.w / 2 + r.width * s / 2;
    const y1 = vista.y + vista.h / 2 - r.height * s / 2, y2 = vista.y + vista.h / 2 + r.height * s / 2;
    let [oeste, norte] = desproyectar(x1, y1), [este, sur] = desproyectar(x2, y2);
    if (enRecuadro(vista.x + vista.w / 2, vista.y + vista.h / 2)) {  // se está mirando Canarias
      [oeste, norte] = desproyectar(x1 - DESPLAZAMIENTO_CANARIAS[0], y1);
      [este, sur] = desproyectar(x2 - DESPLAZAMIENTO_CANARIAS[0], y2);
      norte -= DESPLAZAMIENTO_CANARIAS[1]; sur -= DESPLAZAMIENTO_CANARIAS[1];
      // La latitud desplazada no es lineal en Mercator, pero a esta escala la diferencia es pequeña.
    }
    return [sur, oeste, norte, este].map(v => v.toFixed(4)).join(",");
  }
  for (const boton of document.querySelectorAll("[data-mapa]")) {
    boton.addEventListener("click", () => {
      const accion = boton.dataset.mapa;
      if (accion === "mas") zoom(0.7);
      else if (accion === "menos") zoom(1.4);
      else if (accion === "todas") verPuntos();
      else if (accion === "espana") verEspana();
      else if (accion === "zona") irCon({ zona: zonaVisible() });
      else if (accion === "quitar-zona") irCon({ zona: "" });
    });
  }

  // --- Arranque ----------------------------------------------------------------------------------------
  window.addEventListener("resize", aplicar);
  fetch("/static/provincias.json", { credentials: "same-origin" })
    .then(r => r.json())
    .then(geo => {
      dibujarProvincias(geo);
      if (datos.zona) {
        const [sur, oeste, norte, este] = datos.zona;
        const a = proyectar(oeste, norte), b = proyectar(este, sur);
        encajar(a[0], a[1], b[0], b[1], 0.02);
      } else if (provinciaActual) {
        verElegida();
      } else {
        verPuntos();
      }
    })
    .catch(() => { caja.classList.add("sin-provincias"); verPuntos(); });
})();
