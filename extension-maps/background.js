// Radar · Maps — recorre la cola de Google Maps, una página cada 5 segundos (sin tope diario desde el 2026-12-10).
//
// La cola (del panel de Radar, 127.0.0.1) tiene dos tipos de tarea:
// - ficha: abre la ficha de Maps de una empresa del lote elegido y manda al panel su nombre, web, dirección,
//   teléfono, tipo y si está cerrada;
// - buscar: abre la búsqueda de un tipo de negocio en un punto de una ciudad, se desplaza por la lista y manda al
//   panel los negocios que salen (el panel los añade a su base sin repetir).
// Se para sola si Google pide un captcha, avisa de tráfico inusual, pide iniciar sesión o responder al aviso de
// cookies (no intenta esquivarlo), si el panel rechaza el token o tras 5 errores seguidos.
// Con el modo automático del panel arranca sola y, tras una parada, se reanuda sola pasado un rato (al final).
"use strict";

const PAUSA_MIN = 5;    // segundos entre páginas
const PAUSA_MAX = 5;    // 5 s justos desde el 2026-12-10 (antes 10; decisión del usuario). Chrome solo acepta alarmas de menos de 30 s en extensiones cargadas sin empaquetar
const MAX_ERRORES_SEGUIDOS = 5;
const REFRESCAR = 25;  // búsquedas tras las que se vuelve a pedir la cola: el panel quita las que ya no rinden
const ESPERA_CARGA = 30000;
const ESPERA_FICHA = 30000;
const ESPERA_LISTA = 150000;
const MAX_REGISTRO = 40;
const ALARMA = "radar-maps-siguiente";
const MAPS = /^https:\/\/www\.google\.com\/maps\/(place|search)\//;

// --- Estado (en chrome.storage: el service worker se duerme entre páginas) ---------------------------

function hoy() {  // el día de aquí, no el de UTC: la cuenta de «páginas hoy» se pone a cero a medianoche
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
                           aviso: estado.aviso || "", reanuda: estado.reanuda || "", registro: estado.registro.slice(0, 8) }),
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

async function parar(estado, aviso, motivo = "error") {
  estado.corriendo = false;
  estado.paradaEn = Date.now();
  estado.motivo = aviso ? motivo : null;
  estado.reanuda = aviso ? cuandoReanuda(estado) : null;
  if (aviso) {
    estado.aviso = aviso;
    anotar(estado, `PARADA: ${aviso} Con el modo automático sigue sola ${estado.reanuda}.`);
    avisarEscritorio("Radar · Maps se ha parado",
      `${aviso} Con el modo automático sigue sola ${estado.reanuda}; mientras, los demás siguen trabajando.`);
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
  estado.pasoEn = Date.now();  // si Chrome se cierra a medias, revisarOrden ve que lleva rato sin avanzar
  if (estado.indice >= estado.cola.length) {
    anotar(estado, `Cola terminada: ${estado.hechos} páginas leídas, ${estado.errores} errores.`);
    await parar(estado, null);
    return;
  }
  estado.desdeCola = (estado.desdeCola || 0) + 1;
  if (estado.desdeCola > REFRESCAR) {
    // La rejilla cambia mientras se trabaja (divide unas, quita otras, añade otras más finas): cada REFRESCAR
    // páginas se pide la cola de nuevo. Entre búsquedas se toma entera; entre fichas, solo si el panel tiene
    // búsquedas nuevas (que van primero en el modo automático): una ficha que falla seguiría en la cola y volvería
    // a salir una y otra vez.
    estado.desdeCola = 0;
    try {
      const { tareas } = await panel("/api/extension/maps/cola" + (estado.lote ? `?lote=${encodeURIComponent(estado.lote)}` : ""));
      const entreBusquedas = estado.cola[estado.indice].tipo === "buscar";
      if (tareas.length && (entreBusquedas || tareas[0].tipo === "buscar")) Object.assign(estado, { cola: tareas, indice: 0 });
    } catch (_error) { /* sin panel ahora: se sigue con la lista que había */ }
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
    await parar(estado, AVISOS[respuesta.estado], respuesta.estado);
    return;
  }
  if (respuesta.estado === "error") {
    estado.errores += 1;
    estado.seguidos += 1;
    anotar(estado, `${etiqueta}: ${respuesta.motivo}`);
    if (busqueda) {  // el panel la deja para más tarde (2 h, hasta 3 veces): no vuelve la primera en la cola
      await panel("/api/extension/maps/busqueda", {
        method: "POST", body: JSON.stringify({ busqueda_id: tarea.busqueda_id, estado: "error", motivo: respuesta.motivo }),
      }).catch(() => {});
    }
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
        await parar(estado, error.message, "panel");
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

async function empezar(lote, sola = false) {
  const estado = await leerEstado();
  const { tareas } = await panel("/api/extension/maps/cola" + (lote ? `?lote=${encodeURIComponent(lote)}` : ""));
  Object.assign(estado, { corriendo: tareas.length > 0, lote: lote || null, cola: tareas, indice: 0, hechos: 0,
                          errores: 0, seguidos: 0, aviso: null, motivo: null, manual: false,
                          vaciaEn: tareas.length ? null : Date.now() });
  const busquedas = tareas.filter((t) => t.tipo === "buscar").length;
  if (tareas.length || !sola) {
    anotar(estado, (sola ? "Modo automático: " : "") + (tareas.length
      ? `empieza con ${tareas.length - busquedas} fichas del lote y ${busquedas} búsquedas en la cola.`
      : "no hay nada por hacer: ni fichas del lote sin leer ni búsquedas pendientes."));
  }
  await guardarEstado(estado);
  await insignia(estado);
  if (tareas.length) siguiente();
  return estado;
}

chrome.alarms.onAlarm.addListener((alarma) => {
  if (alarma.name === ALARMA) siguiente();
  if (alarma.name === ORDEN) revisarOrden();
});

chrome.runtime.onMessage.addListener((mensaje, remitente, responder) => {
  if (remitente.id !== chrome.runtime.id || !mensaje) return false;
  if (mensaje.tipo === "latido") {  // contenido.js sigue leyendo una lista larga
    responder({ ok: true });
    return false;
  }
  if (mensaje.tipo === "esperar") {  // la espera de contenido.js, sin el freno de las pestañas que no se ven
    setTimeout(() => responder({ ok: true }), Math.max(0, Math.min(Number(mensaje.ms) || 0, 5000)));
    return true;
  }
  (async () => {
    if (mensaje.tipo === "estado") return leerEstado();
    if (mensaje.tipo === "lotes") return panel("/api/extension/lotes");
    if (mensaje.tipo === "empezar") return empezar(mensaje.lote);
    if (mensaje.tipo === "parar") {
      const estado = await leerEstado();
      anotar(estado, "Parada a mano: no vuelve a empezar sola hasta que pulses Empezar.");
      estado.manual = true;
      await parar(estado, null);
      return estado;
    }
    return null;
  })().then((r) => responder({ ok: true, r }), (e) => responder({ ok: false, error: String(e.message || e) }));
  return true;
});

// --- Modo automático: cada minuto se pregunta al panel si hay que trabajar sola ---------------------
// Tras una parada se reanuda sola pasado un rato que depende del motivo (minutos). Una parada a mano no se
// reanuda sola: hasta que se pulse Empezar.
const ORDEN = "radar-orden";
const VACIA_MIN = 10;  // con la cola vacía, vuelve a pedir trabajo pasados estos minutos

function programarOrden() {
  chrome.alarms.create(ORDEN, { periodInMinutes: 1 });
}
chrome.runtime.onStartup.addListener(programarOrden);
chrome.runtime.onInstalled.addListener(programarOrden);
chrome.alarms.get(ORDEN).then((a) => { if (!a) programarOrden(); });

// Minutos sin avanzar con la cola en marcha y sin alarma: Chrome se cerró a medias y la alarma se perdió.
const ATASCADA_MIN = 5;

async function revisarOrden() {
  const estado = await leerEstado();
  if (estado.corriendo) {
    const atascada = !(await chrome.alarms.get(ALARMA))
      && (Date.now() - (estado.pasoEn || 0)) / 60000 >= ATASCADA_MIN;
    if (atascada) {
      anotar(estado, "Sigue donde se quedó (Chrome se había cerrado a medias).");
      await guardarEstado(estado);
      chrome.alarms.create(ALARMA, { delayInMinutes: 0.1 });
    }
    return;
  }
  if (estado.manual) return;
  let orden;
  try {
    orden = await panel("/api/extension/orden");
  } catch (_) {
    return;  // panel cerrado o sin token: no hay nada que hacer
  }
  if (!orden.automatico || !orden.lote) return;
  const minutos = (desde) => (Date.now() - (desde || 0)) / 60000;
  if (estado.aviso) {
    if (!puedeReanudar(estado, minutos(estado.paradaEn))) return;
  } else if (estado.vaciaEn && minutos(estado.vaciaEn) < VACIA_MIN) {
    return;
  }
  if (estado.aviso) {
    avisarEscritorio("Radar · Maps sigue", `Ha pasado la espera (${estado.aviso}): vuelve a trabajar sola.`);
  }
  await empezar(orden.lote, true);
}

/** Cuándo se reanudará sola, en palabras («a las 18:40», «mañana a las 00:05»): el panel y la notificación lo
 * enseñan. */
function cuandoReanuda(estado) {
  const minutos = REANUDAR[estado.motivo] ?? REANUDAR.error;
  // revisarOrden mira cada minuto: puede tardar uno más
  const hora = new Date(estado.paradaEn + (minutos + 1) * 60000);
  const hhmm = hora.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  return (hora.toDateString() === new Date().toDateString() ? "a las " : "mañana a las ") + hhmm;
}

/** Notificación del sistema (Windows) al parar y al reanudar sola. Si no se puede, no pasa nada. */
function avisarEscritorio(titulo, texto) {
  try {
    chrome.notifications?.create({ type: "basic", iconUrl: "icono.png", title: titulo, message: texto.slice(0, 300) });
  } catch (_) { /* sin permiso de notificaciones: el aviso sigue en la ventana y en el panel */ }
}

// Minutos de espera antes de reanudar sola, según el motivo de la parada.
const REANUDAR = { error: 15, panel: 2, captcha: 180, cookies: 120, sesion: 120 };

function puedeReanudar(estado, minutos) {
  if (estado.motivo === "tope") return true;  // el tope diario de 600 se quitó el 2026-12-10: sigue ya
  return minutos >= (REANUDAR[estado.motivo] ?? REANUDAR.error);
}
