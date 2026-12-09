// Radar · Maps — recorre la cola de Google Maps, una página cada 10–15 segundos y como mucho 300 al día.
//
// La cola (del panel de Radar, 127.0.0.1) tiene dos tipos de tarea:
// - ficha: abre la ficha de Maps de una empresa del lote elegido y manda al panel su nombre, web, dirección,
//   teléfono, tipo y si está cerrada;
// - buscar: abre la búsqueda de un tipo de negocio en un punto de una ciudad, se desplaza por la lista y manda al
//   panel los negocios que salen (el panel los añade a su base sin repetir).
// Se para sola si Google pide un captcha, avisa de tráfico inusual, pide iniciar sesión o responder al aviso de
// cookies (no intenta esquivarlo), si el panel rechaza el token, al llegar al tope del día o tras 5 errores seguidos.
"use strict";

const PAUSA_MIN = 10;   // segundos entre páginas
const PAUSA_MAX = 15;   // Chrome solo acepta alarmas de menos de 30 s en extensiones cargadas sin empaquetar
const MAX_DIA = 300;    // páginas al día (docs/05)
const MAX_ERRORES_SEGUIDOS = 5;
const ESPERA_CARGA = 30000;
const ESPERA_FICHA = 30000;
const ESPERA_LISTA = 150000;
const MAX_REGISTRO = 40;
const ALARMA = "radar-maps-siguiente";
const MAPS = /^https:\/\/www\.google\.com\/maps\/(place|search)\//;

// --- Estado (en chrome.storage: el service worker se duerme entre páginas) ---------------------------

function hoy() {  // el día de aquí, no el de UTC: el tope se pone a cero a medianoche
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

async function leerEstado() {
  const { estado } = await chrome.storage.local.get("estado");
  const e = estado || { corriendo: false, lote: null, cola: [], indice: 0, hechos: 0, errores: 0, seguidos: 0,
                        pestana: null, registro: [], aviso: null, dia: hoy(), delDia: 0 };
  if (e.dia !== hoy()) Object.assign(e, { dia: hoy(), delDia: 0 });
  return e;
}

async function guardarEstado(estado) {
  await chrome.storage.local.set({ estado });
}

async function configuracion() {
  const { config } = await chrome.storage.local.get("config");
  return config || { panel: "http://127.0.0.1:8765", token: "" };
}

function anotar(estado, texto) {
  const hora = new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  estado.registro.unshift(`${hora} ${texto}`);
  estado.registro = estado.registro.slice(0, MAX_REGISTRO);
}

async function insignia(estado) {
  contarAlPanel(estado);
  const texto = estado.aviso ? "!" : estado.corriendo ? String(estado.cola.length - estado.indice) : "";
  await chrome.action.setBadgeText({ text: texto });
  await chrome.action.setBadgeBackgroundColor({ color: estado.aviso ? "#b00020" : "#111111" });
}

// --- Panel de Radar ---------------------------------------------------------------------------------

async function panel(ruta, opciones = {}) {
  const { panel: base, token } = await configuracion();
  if (!token) throw new Error("Falta el token: cópialo de la página Google Maps del panel");
  let r;
  try {
    r = await fetch(base.replace(/\/+$/, "") + ruta, {
      ...opciones,
      headers: { ...(opciones.headers || {}), Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    });
  } catch (_) {
    throw new Error("El panel de Radar no responde: ¿está abierto (radar panel)?");
  }
  const cuerpo = await r.json().catch(() => ({}));
  if (r.status === 401) {
    const error = new Error(cuerpo.error || "Token no válido");
    error.token = true;
    throw error;
  }
  if (!r.ok) throw new Error(cuerpo.error || `El panel respondió ${r.status}`);
  return cuerpo;
}

/** Cuenta al panel cómo va (página «Google Maps»). Si no responde, da igual: no para nada. */
function contarAlPanel(estado) {
  panel("/api/extension/estado", {
    method: "POST",
    body: JSON.stringify({ extension: "maps", corriendo: estado.corriendo, indice: estado.indice,
                           total: estado.cola.length, hechos: estado.hechos, errores: estado.errores,
                           aviso: estado.aviso || "", registro: estado.registro.slice(0, 8) }),
  }).catch(() => {});
}

// --- Pestaña de Google Maps -------------------------------------------------------------------------

function esperarCarga(pestanaId) {
  return new Promise((resolver, rechazar) => {
    const plazo = setTimeout(() => {
      chrome.tabs.onUpdated.removeListener(escuchar);
      rechazar(new Error("la página tardó demasiado en cargar"));
    }, ESPERA_CARGA);
    function escuchar(id, cambio, pestana) {
      if (id === pestanaId && cambio.status === "complete" && /^https:/.test(pestana.url || "")) {
        clearTimeout(plazo);
        chrome.tabs.onUpdated.removeListener(escuchar);
        resolver();
      }
    }
    chrome.tabs.onUpdated.addListener(escuchar);
  });
}

async function abrir(estado, url) {
  if (estado.pestana !== null) {
    try {
      await chrome.tabs.get(estado.pestana);
      const carga = esperarCarga(estado.pestana);
      await chrome.tabs.update(estado.pestana, { url });
      await carga;
      return estado.pestana;
    } catch (_) {
      estado.pestana = null;  // la cerraron: se abre otra
    }
  }
  const pestana = await chrome.tabs.create({ url: "about:blank", active: false });
  estado.pestana = pestana.id;
  const carga = esperarCarga(pestana.id);  // se escucha antes de abrir Maps: si carga muy rápido, no se pierde
  await chrome.tabs.update(pestana.id, { url });
  await carga;
  return pestana.id;
}

/** Lo que obliga a parar, mirando solo la dirección de la pestaña: aviso de cookies, página de Google «sorry»
 * (captcha o tráfico inusual) o que pida iniciar sesión. */
async function bloqueo(pestanaId) {
  const { url } = await chrome.tabs.get(pestanaId);
  const partes = new URL(url);
  if (/(^|\.)consent\.google\./.test(partes.hostname)) return "cookies";
  if (partes.pathname.startsWith("/sorry")) return "captcha";
  if (partes.hostname === "accounts.google.com" || partes.pathname.startsWith("/ServiceLogin")) return "sesion";
  return null;
}

function pedir(pestanaId, mensaje, plazo) {
  return Promise.race([
    chrome.tabs.sendMessage(pestanaId, mensaje),
    new Promise((_, rechazar) => setTimeout(() => rechazar(new Error("no se pudo leer a tiempo")), plazo)),
  ]);
}

// --- Recorrido --------------------------------------------------------------------------------------

async function parar(estado, aviso) {
  estado.corriendo = false;
  if (aviso) {
    estado.aviso = aviso;
    anotar(estado, `PARADA: ${aviso}`);
  }
  await chrome.alarms.clear(ALARMA);
  await guardarEstado(estado);
  await insignia(estado);
}

const AVISOS = {
  cookies: "Google pide responder al aviso de cookies: hazlo en la pestaña de Maps y pulsa Empezar.",
  captcha: "Google pide comprobar que no eres un robot o avisa de tráfico inusual. No lo esquives: resuélvelo tú si quieres y espera unas horas antes de seguir.",
  sesion: "Google pide iniciar sesión. Maps no la necesita: mira qué ha pasado en la pestaña de Maps antes de seguir.",
};

async function siguiente() {
  const estado = await leerEstado();
  if (!estado.corriendo) return;
  if (estado.indice >= estado.cola.length) {
    anotar(estado, `Cola terminada: ${estado.hechos} páginas leídas, ${estado.errores} errores.`);
    await parar(estado, null);
    return;
  }
  if (estado.delDia >= MAX_DIA) {
    await parar(estado, `Ya van ${MAX_DIA} páginas hoy: sigue mañana (pulsa Empezar y retoma donde se quedó).`);
    return;
  }
  const tarea = estado.cola[estado.indice];
  estado.indice += 1;
  const busqueda = tarea.tipo === "buscar";
  const etiqueta = busqueda ? `Buscar «${tarea.consulta}» en ${tarea.zona}` : `Ficha de ${tarea.nombre}`;
  const url = busqueda ? tarea.url : `${tarea.url}?hl=es`;
  let respuesta;
  if (!MAPS.test(url)) {
    respuesta = { estado: "error", motivo: "la dirección no es de Google Maps" };
  } else {
    try {
      const pestana = await abrir(estado, url);
      estado.delDia += 1;
      await guardarEstado(estado);
      const parada = await bloqueo(pestana);
      respuesta = parada ? { estado: parada }
        : await pedir(pestana, busqueda ? { tipo: "buscar" } : { tipo: "ficha", url: tarea.url },
                      busqueda ? ESPERA_LISTA : ESPERA_FICHA);
    } catch (error) {
      respuesta = { estado: "error", motivo: String(error.message || error) };
    }
  }
  if (AVISOS[respuesta.estado]) {
    estado.indice -= 1;
    await parar(estado, AVISOS[respuesta.estado]);
    return;
  }
  if (respuesta.estado === "error") {
    estado.errores += 1;
    estado.seguidos += 1;
    anotar(estado, `${etiqueta}: ${respuesta.motivo}`);
    if (estado.seguidos >= MAX_ERRORES_SEGUIDOS) {
      await parar(estado, `${estado.seguidos} errores seguidos. Puede que Google Maps haya cambiado: avisa para revisar la extensión.`);
      return;
    }
  } else {
    try {
      const r = busqueda
        ? await panel("/api/extension/maps/busqueda", {
          method: "POST", body: JSON.stringify({ busqueda_id: tarea.busqueda_id, ...respuesta }),
        })
        : await panel("/api/extension/maps/ficha", {
          method: "POST", body: JSON.stringify({ empresa_id: tarea.empresa_id, ...respuesta }),
        });
      estado.hechos += 1;
      estado.seguidos = 0;
      anotar(estado, `${etiqueta}: ${r.resumen}`);
    } catch (error) {
      if (error.token || /no responde/.test(error.message)) {
        estado.indice -= 1;
        await parar(estado, error.message);
        return;
      }
      estado.errores += 1;
      estado.seguidos += 1;
      anotar(estado, `${etiqueta}: el panel no lo guardó (${error.message})`);
    }
  }
  await guardarEstado(estado);
  await insignia(estado);
  const pausa = PAUSA_MIN + Math.random() * (PAUSA_MAX - PAUSA_MIN);
  await chrome.alarms.create(ALARMA, { delayInMinutes: pausa / 60 });
}

async function empezar(lote) {
  const estado = await leerEstado();
  const { tareas } = await panel("/api/extension/maps/cola" + (lote ? `?lote=${encodeURIComponent(lote)}` : ""));
  Object.assign(estado, { corriendo: tareas.length > 0, lote: lote || null, cola: tareas, indice: 0, hechos: 0,
                          errores: 0, seguidos: 0, aviso: null });
  const busquedas = tareas.filter((t) => t.tipo === "buscar").length;
  anotar(estado, tareas.length
    ? `Empieza: ${tareas.length - busquedas} fichas del lote y ${busquedas} búsquedas en la cola.`
    : "No hay nada por hacer: ni fichas del lote sin leer ni búsquedas pendientes.");
  await guardarEstado(estado);
  await insignia(estado);
  if (tareas.length) siguiente();
  return estado;
}

chrome.alarms.onAlarm.addListener((alarma) => {
  if (alarma.name === ALARMA) siguiente();
});

chrome.runtime.onMessage.addListener((mensaje, remitente, responder) => {
  if (remitente.id !== chrome.runtime.id || !mensaje) return false;
  if (mensaje.tipo === "latido") {  // contenido.js sigue leyendo una lista larga
    responder({ ok: true });
    return false;
  }
  (async () => {
    if (mensaje.tipo === "estado") return leerEstado();
    if (mensaje.tipo === "lotes") return panel("/api/extension/lotes");
    if (mensaje.tipo === "empezar") return empezar(mensaje.lote);
    if (mensaje.tipo === "parar") {
      const estado = await leerEstado();
      anotar(estado, "Parada a mano.");
      await parar(estado, null);
      return estado;
    }
    return null;
  })().then((r) => responder({ ok: true, r }), (e) => responder({ ok: false, error: String(e.message || e) }));
  return true;
});
