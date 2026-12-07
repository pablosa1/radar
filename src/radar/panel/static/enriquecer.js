/* Enriquecimiento de un lote (panel de Radar). Pregunta al panel cada poco cómo va el trabajo
   (/lotes/<id>/enriquecer/estado) y enseña, paso a paso, cada dato que cambia en la tabla:
   el valor de antes tachado y el nuevo al lado. Los cambios se reproducen de uno en uno, con una pausa corta,
   para que se vea qué hace cada fase aunque termine en un instante (las que no usan internet). */
(function () {
  "use strict";
  const fuente = document.getElementById("datos-enriquecer");
  if (!fuente) return;
  const datos = JSON.parse(fuente.textContent);
  const URL_ESTADO = `/lotes/${datos.lote}/enriquecer/estado`;
  const tranquilo = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const titulos = Object.fromEntries(datos.campos);
  const MAX_SENALES = 4;  // etiquetas de señales visibles por empresa

  const $ = id => document.getElementById(id);
  const tabla = document.querySelector("#tabla-enriquecer tbody");
  const caja = document.querySelector(".enr-tabla");
  const feed = $("feed"), ahora = $("ahora"), contador = $("contador");
  const pasos = Object.fromEntries([...document.querySelectorAll("[data-paso]")].map(li => [li.dataset.paso, li]));

  let avisos = 0, cambios = 0;           // posiciones ya leídas
  const cola = [];                        // cambios por enseñar
  let reproduciendo = false, terminado = false, porTerminar = null;
  const empresasCambiadas = new Set();
  let totalCambios = 0;
  const textoEstado = { pendiente: "pendiente", en_curso: "en marcha…", hecho: "hecho", saltado: "no se hizo",
                        error: "error" };

  // --- Celdas -----------------------------------------------------------------------------------------
  function nodo(etiqueta, clase, texto) {
    const e = document.createElement(etiqueta);
    if (clase) e.className = clase;
    if (texto !== undefined) e.textContent = texto;
    return e;
  }
  function valorVacio(campo) {
    return nodo("span", "apagado", campo === "grupo" ? "sin puntuar" : "—");
  }
  function pintarValor(campo, v) {
    if (campo === "grupo") return v ? nodo("span", "grupo grupo-" + v.split(" ")[0], v) : valorVacio(campo);
    if (campo === "web") return nodo("span", "web-" + String(v).replace(/ /g, "_"), v);
    return v ? nodo("span", "", v) : valorVacio(campo);
  }
  function pintarCambio(td, campo, original, actual) {
    td.replaceChildren();
    if (campo === "senales") {
      // Primero las nuevas y las quitadas; del resto, solo unas pocas y "+N" (todas, al pasar el ratón).
      const antes = new Set(original), ahoraSet = new Set(actual);
      const nuevas = actual.filter(s => !antes.has(s)), quitadas = original.filter(s => !ahoraSet.has(s));
      const resto = actual.filter(s => antes.has(s));
      const visibles = MAX_SENALES - Math.min(nuevas.length + quitadas.length, MAX_SENALES);
      for (const s of nuevas.slice(0, MAX_SENALES)) td.appendChild(nodo("span", "etiqueta nueva", s));
      for (const s of quitadas.slice(0, Math.max(MAX_SENALES - nuevas.length, 0))) td.appendChild(nodo("del", "etiqueta quitada", s));
      for (const s of resto.slice(0, visibles)) td.appendChild(nodo("span", "etiqueta", s));
      const ocultas = actual.length + quitadas.length - td.childElementCount;
      if (ocultas > 0) td.appendChild(nodo("span", "pequeno mas", `+${ocultas} más`));
      td.title = actual.join(" · ");
      if (!actual.length && !original.length) td.appendChild(valorVacio(campo));
      return;
    }
    if (original && original !== actual) {
      const viejo = nodo("del", "antes");
      viejo.appendChild(pintarValor(campo, original));
      td.appendChild(viejo);
    }
    const nuevo = nodo("span", "despues");
    nuevo.appendChild(pintarValor(campo, actual));
    td.appendChild(nuevo);
  }

  function aplicar(c, animar) {
    const fila = tabla.querySelector(`tr[data-empresa="${c.empresa}"]`);
    if (!fila) return;
    const td = fila.querySelector(`td[data-campo="${c.campo}"]`);
    if (!td) return;
    // "Antes" es el valor que tenía al empezar el enriquecimiento, aunque cambie en varios pasos.
    if (td.dataset.original === undefined) td.dataset.original = JSON.stringify(c.antes);
    const original = JSON.parse(td.dataset.original);
    pintarCambio(td, c.campo, original, c.despues);
    td.classList.add("cambiada");
    fila.classList.add("con-cambios");
    if (animar) {
      td.classList.remove("destello"); void td.offsetWidth; td.classList.add("destello");
      seguir(fila);
    }
    empresasCambiadas.add(c.empresa);
    totalCambios += 1;
    contar();
    anotarEnFeed(c, fila, animar);
  }

  function seguir(fila) {  // lleva la fila a la vista dentro de la tabla, sin mover la página
    const arriba = fila.getBoundingClientRect().top - caja.getBoundingClientRect().top + caja.scrollTop;
    const abajo = arriba + fila.offsetHeight;
    if (arriba < caja.scrollTop + 40 || abajo > caja.scrollTop + caja.clientHeight) {
      caja.scrollTo({ top: Math.max(arriba - caja.clientHeight / 3, 0), behavior: tranquilo ? "auto" : "smooth" });
    }
  }

  function textoCorto(campo, v) {
    if (campo === "senales") return v.length ? v.join(", ") : "ninguna";
    return v || "—";
  }
  function anotarEnFeed(c, fila, animar) {
    const vacio = feed.querySelector(".vacio");
    if (vacio) vacio.remove();
    const li = nodo("li", animar ? "entra" : "");
    const empresa = fila.querySelector("strong").textContent;
    li.appendChild(nodo("span", "pequeno", (datos.nombres[c.paso] || c.paso) + " · "));
    li.appendChild(nodo("strong", "", empresa));
    li.appendChild(document.createElement("br"));
    let texto;
    if (c.campo === "senales") {
      const nuevas = c.despues.filter(s => !c.antes.includes(s));
      const quitadas = c.antes.filter(s => !c.despues.includes(s));
      texto = (nuevas.length ? "+ " + nuevas.join(", ") : "") + (quitadas.length ? " − " + quitadas.join(", ") : "");
      li.appendChild(nodo("span", "", "Señales: " + texto.trim()));
    } else {
      li.appendChild(nodo("span", "", titulos[c.campo] + ": "));
      if (c.antes) { li.appendChild(nodo("del", "", textoCorto(c.campo, c.antes))); li.append(" → "); }
      li.appendChild(nodo("span", "despues", textoCorto(c.campo, c.despues)));
    }
    feed.prepend(li);
    while (feed.children.length > 80) feed.lastChild.remove();
  }

  function contar() {
    const n = tabla.querySelectorAll("tr[data-empresa]").length;
    contador.textContent = `${n} empresas · ${totalCambios} ${totalCambios === 1 ? "cambio" : "cambios"} en`
      + ` ${empresasCambiadas.size} ${empresasCambiadas.size === 1 ? "empresa" : "empresas"}`;
  }

  // --- Reproducción de la cola ------------------------------------------------------------------------
  function pausa() {
    if (tranquilo) return 0;
    return Math.max(18, Math.min(220, 2400 / Math.max(cola.length, 1)));  // más deprisa si hay muchos
  }
  function reproducir() {
    if (reproduciendo) return;
    reproduciendo = true;
    (function siguiente() {
      const c = cola.shift();
      if (!c) {
        reproduciendo = false;
        actualizarPasosVisibles();
        if (porTerminar) terminar(porTerminar);
        return;
      }
      ultimoPasoVisto = c.paso;
      actualizarPasosVisibles();
      aplicar(c, true);
      setTimeout(siguiente, pausa());
    })();
  }

  // --- Pasos ------------------------------------------------------------------------------------------
  let estadoPasos = [], ultimoPasoVisto = null;
  function actualizarPasosVisibles() {
    // Mientras se reproducen los cambios de un paso, ese paso se ve "en marcha" aunque el servidor ya
    // lo haya terminado; los siguientes esperan su turno.
    const enPantalla = reproduciendo ? ultimoPasoVisto : null;
    let alcanzado = false;
    for (const p of estadoPasos) {
      const li = pasos[p.id];
      if (!li) continue;
      let estado = p.estado;
      if (enPantalla) {
        if (p.id === enPantalla) { estado = "en_curso"; alcanzado = true; }
        else if (alcanzado) estado = "pendiente";
      }
      li.className = "paso " + estado;
      li.querySelector(".paso-estado").textContent = textoEstado[estado] || estado;
      const resumen = li.querySelector(".paso-resumen");
      const mostrar = estado === "hecho" || estado === "error" || estado === "saltado";
      resumen.hidden = !mostrar || !p.resumen;
      resumen.textContent = (p.cambios ? `${p.cambios} cambios en ${p.empresas} empresas · ` : "") + (p.resumen || "");
    }
    // Los pasos que no entran en este trabajo (sin internet, de pago sin tope, BORME sin marcar).
    const enTrabajo = new Set(estadoPasos.map((p) => p.id));
    for (const [id, li] of Object.entries(pasos)) {
      if (estadoPasos.length && !enTrabajo.has(id)) {
        li.className = "paso saltado";
        li.querySelector(".paso-estado").textContent = "no entra en este enriquecimiento";
      }
    }
  }

  // --- Preguntar al panel -----------------------------------------------------------------------------
  async function preguntar(primeraVez) {
    let r;
    try {
      const respuesta = await fetch(`${URL_ESTADO}?avisos=${avisos}&cambios=${cambios}`,
                                    { credentials: "same-origin", cache: "no-store" });
      if (respuesta.status === 403) {
        ahora.textContent = "El panel ya no reconoce esta sesión (¿se reinició?). Ábrelo otra vez con la dirección"
          + " que muestra `radar panel`.";
        ahora.classList.add("error");
        return;
      }
      r = await respuesta.json();
    } catch (e) {
      ahora.textContent = "No se pudo leer el estado del panel; se reintenta…";
      setTimeout(() => preguntar(false), 2500);
      return;
    }
    if (r.estado === "ninguno") return;
    avisos = r.n_avisos; cambios = r.n_cambios;
    estadoPasos = r.pasos;
    const yaAcabado = r.estado !== "en_curso";
    if (primeraVez && yaAcabado) {
      // Al volver a la página de un trabajo terminado: todos los cambios a la vez, sin animación.
      for (const c of r.cambios) aplicar(c, false);
    } else {
      cola.push(...r.cambios);
      reproducir();
    }
    actualizarPasosVisibles();
    const ultimo = r.avisos[r.avisos.length - 1];
    if (r.estado === "en_curso") {
      if (ultimo) ahora.textContent = "Ahora: " + ultimo.texto;
      setTimeout(() => preguntar(false), 900);
    } else if (reproduciendo) {
      porTerminar = r;  // se da por terminado cuando se hayan enseñado todos los cambios
      ahora.textContent = "Enseñando los últimos cambios…";
    } else {
      terminar(r);
    }
  }

  function terminar(r) {
    if (terminado) return;
    terminado = true;
    const final = {
      terminado: "Enriquecimiento terminado.", parado: "Enriquecimiento parado.",
      error: "El enriquecimiento se paró por un error: " + (r.error || ""),
    }[r.estado] || "";
    ahora.textContent = final + (r.fin ? ` (${r.fin.slice(11, 16)})` : "")
      + (r.estado === "terminado" ? " Los grupos y el mapa, en la tabla del lote." : "");
    ahora.classList.toggle("error", r.estado === "error");
    $("form-parar").hidden = true;
    $("form-empezar").hidden = false;
  }

  // --- Filtro "solo las que cambian" ------------------------------------------------------------------
  $("solo-cambios").addEventListener("change", e => tabla.classList.toggle("solo-cambios", e.target.checked));

  if (datos.activo) preguntar(true);
})();
