// Radar · Meta — busca en la Biblioteca de anuncios de Meta, en una pestaña del navegador, las empresas que le da el
// panel de Radar (127.0.0.1), una cada 10–15 segundos (docs/05; decisión del usuario del 2026-12-10).
//
// Para cada empresa el panel da sus búsquedas (su nombre y, si no sale, el de su web). La extensión abre cada una,
// baja por la lista hasta que no salen más anuncios y manda el texto de la página al panel, que lee las tarjetas y
// se queda con las de la empresa. Si tiene anuncios con «Transparencia de la UE», abre sus «Detalles del anuncio»
// (uno cada 10 s) y manda su texto para el alcance. No escribe nada ni toca la cuenta.
// Se para sola si Facebook pide iniciar sesión o verificar la cuenta, si responde «demasiadas peticiones» (HTTP 429),
// si ni la empresa testigo sale con anuncios (Facebook no enseña resultados), si el panel rechaza el token o tras
// 5 errores seguidos. Con el modo automático del panel arranca sola y, tras una parada, sigue sola pasado un rato.
"use strict";

const PAUSA_MIN = 10;   // segundos entre una empresa y la siguiente (docs/05: una cada 10–15 s)
const PAUSA_MAX = 15;
const MAX_ERRORES_SEGUIDOS = 5;
const ESPERA_CARGA = 30000;
const ESPERA_LISTA = 90000;
const ESPERA_POR_CIFRA = 25000;  // ms por anuncio del que se leen las cifras (10 s de pausa entre uno y otro)
const MAX_REGISTRO = 40;
const ALARMA = "radar-meta-siguiente";
const BIBLIOTECA = /^https:\/\/www\.facebook\.com\/ads\/library\/\?/;

// --- Estado (en chrome.storage: el service worker se duerme entre empresas) -------------------------

async function leerEstado() {
  const { estado } = await chrome.storage.local.get("estado");
  return estado || { corriendo: false, lote: null, hechos: 0, errores: 0, seguidos: 0, pestana: null, registro: [],
                     aviso: null, quedan: 0 };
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
  await chrome.action.setBadgeText({ text: estado.aviso ? "!" : estado.corriendo ? "…" : "" });
  await chrome.action.setBadgeBackgroundColor({ color: estado.aviso ? "#b00020" : "#111111" });
}

// --- Panel de Radar ---------------------------------------------------------------------------------

async function panel(ruta, opciones = {}) {
  const { panel: base, token } = await configuracion();
  if (!token) throw new Error("Falta el token: cópialo de la página Extensión del panel");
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

/** Cuenta al panel cómo va (página «Automático»). Si no responde, da igual: no para nada. */
function contarAlPanel(estado) {
  panel("/api/extension/estado", {
    method: "POST",
    body: JSON.stringify({ extension: "meta", corriendo: estado.corriendo, indice: estado.hechos,
                           total: estado.hechos + (estado.quedan || 0), hechos: estado.hechos, errores: estado.errores,
                           aviso: estado.aviso || "", reanuda: estado.reanuda || "", registro: estado.registro.slice(0, 8) }),
  }).catch(() => {});
}

const enviar = (ruta, cuerpo) => panel(ruta, { method: "POST", body: JSON.stringify(cuerpo) });

// --- Pestaña de la Biblioteca -----------------------------------------------------------------------

/** Lo que se busca en una dirección de la Biblioteca (su «q»): así se sabe si la pestaña ya enseña esa búsqueda. */
function buscado(url) {
  try {
    return new URL(url).searchParams.get("q");
  } catch (_) {
    return null;
  }
}

/** Espera a que la pestaña termine de cargar `url` (no la página anterior, que puede avisar de que acabó tarde). */
function esperarCarga(pestanaId, url) {
  return new Promise((resolver, rechazar) => {
    const plazo = setTimeout(() => {
      chrome.tabs.onUpdated.removeListener(escuchar);
      rechazar(new Error("la página tardó demasiado en cargar"));
    }, ESPERA_CARGA);
    function escuchar(id, cambio, pestana) {
      const destino = pestana.url || "";
      const llego = /^https:/.test(destino) && (buscado(destino) === buscado(url) || !BIBLIOTECA.test(destino));
      if (id === pestanaId && cambio.status === "complete" && llego) {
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
      const carga = esperarCarga(estado.pestana, url);
      await chrome.tabs.update(estado.pestana, { url });
      await carga;
      return estado.pestana;
    } catch (_) {
      estado.pestana = null;  // la cerraron: se abre otra
    }
  }
  const pestana = await chrome.tabs.create({ url: "about:blank", active: false });
  estado.pestana = pestana.id;
  const carga = esperarCarga(pestana.id, url);
  await chrome.tabs.update(pestana.id, { url });
  await carga;
  return pestana.id;
}

/** Si Facebook ha llevado la pestaña fuera de la Biblioteca (inicio de sesión, verificación): hay que parar. */
async function bloqueo(pestanaId) {
  const { url } = await chrome.tabs.get(pestanaId);
  const partes = new URL(url);
  if (/(^|\.)facebook\.com$/.test(partes.hostname) && !partes.pathname.startsWith("/ads/library")) return "sesion";
  return null;
}

function pedir(pestanaId, mensaje, plazo) {
  return Promise.race([
    chrome.tabs.sendMessage(pestanaId, mensaje),
    new Promise((_, rechazar) => setTimeout(() => rechazar(new Error("no se pudo leer a tiempo")), plazo)),
  ]);
}

// --- Recorrido --------------------------------------------------------------------------------------

const AVISOS = {
  sesion: "Facebook pide iniciar sesión o verificar la cuenta. No lo esquives: mira la pestaña de la Biblioteca y espera unas horas.",
  limite: "Facebook responde «demasiadas peticiones» (HTTP 429). No recargues la pestaña: hay que dejarlo descansar unas horas.",
  bloqueo: "Facebook no enseña resultados (ni a la empresa testigo, que sí anuncia).",
};

async function parar(estado, aviso, motivo = "error") {
  estado.corriendo = false;
  estado.paradaEn = Date.now();
  estado.motivo = aviso ? motivo : null;
  estado.reanuda = aviso ? cuandoReanuda(estado) : null;
  if (aviso) {
    estado.aviso = aviso;
    anotar(estado, `PARADA: ${aviso} Con el modo automático sigue sola ${estado.reanuda}.`);
    avisarEscritorio("Radar · Meta se ha parado",
      `${aviso} Con el modo automático sigue sola ${estado.reanuda}; mientras, los demás siguen trabajando.`);
  }
  await chrome.alarms.clear(ALARMA);
  await guardarEstado(estado);
  await insignia(estado);
}

/** Lee una página de la Biblioteca y la manda al panel. Devuelve la respuesta del panel o {parada}. */
async function leerBusqueda(estado, tarea, intento) {
  const inicio = Date.now();
  const pestana = await abrir(estado, tarea.urls[intento]);
  if (await limiteDesde(pestana, inicio)) return { parada: "limite" };
  const parada = await bloqueo(pestana);
  if (parada) return { parada };
  let leido;
  const hasta = Date.now() + ESPERA_LISTA;
  do {  // la página anterior puede seguir contestando un momento: se pregunta hasta que conteste la buscada
    try {
      leido = await pedir(pestana, { tipo: "leer", q: buscado(tarea.urls[intento]) }, Math.max(1000, hasta - Date.now()));
    } catch (error) {  // en la página de error del 429 no corre contenido.js: no contesta
      if (await limiteDesde(pestana, inicio)) return { parada: "limite" };
      throw error;
    }
    if (leido.estado === "otra") await new Promise((ok) => setTimeout(ok, 2000));
  } while (leido.estado === "otra" && Date.now() < hasta);
  if (leido.estado === "otra") throw new Error("la pestaña no llegó a enseñar la búsqueda");
  if (await limiteDesde(pestana, inicio)) return { parada: "limite" };
  if (leido.estado !== "pagina") throw new Error(leido.motivo || "no se pudo leer la página");
  return enviar("/api/extension/meta/busqueda",
    { empresa_id: tarea.empresa_id, tipo: tarea.tipo, intento, texto: leido.texto });
}

async function siguiente() {
  const estado = await leerEstado();
  if (!estado.corriendo) return;
  estado.pasoEn = Date.now();  // si el navegador se cierra a medias, revisarOrden ve que lleva rato sin avanzar
  let tarea;
  try {
    const r = await panel(`/api/extension/meta/siguiente?lote=${encodeURIComponent(estado.lote)}`);
    tarea = r.tarea;
    estado.quedan = r.quedan || 0;
  } catch (error) {
    await parar(estado, error.message, error.token ? "token" : "panel");
    return;
  }
  if (!tarea) {
    anotar(estado, `Cola terminada: ${estado.hechos} empresas buscadas, ${estado.errores} errores.`);
    estado.vaciaEn = Date.now();
    await parar(estado, null);
    return;
  }
  const etiqueta = tarea.tipo === "testigo" ? `Comprobación con ${tarea.nombre}` : tarea.nombre;
  try {
    if (!tarea.urls.length || !tarea.urls.every((u) => BIBLIOTECA.test(u))) {
      throw new Error("la dirección no es de la Biblioteca de anuncios");
    }
    let r;
    for (let intento = 0; intento < tarea.urls.length; intento++) {
      r = await leerBusqueda(estado, tarea, intento);
      if (r.parada || r.bloqueo || r.siguiente !== "otra") break;
    }
    if (r.parada) {
      await parar(estado, AVISOS[r.parada], r.parada);
      return;
    }
    if (r.bloqueo) {
      anotar(estado, `${etiqueta}: ${r.bloqueo}`);
      await parar(estado, `${AVISOS.bloqueo} ${r.bloqueo}.`, "bloqueo");
      return;
    }
    anotar(estado, `${etiqueta}: ${r.resumen}`);
    if (r.siguiente === "cifras" && r.ids.length) {
      const inicio = Date.now();
      const leidas = await pedir(estado.pestana, { tipo: "cifras", ids: r.ids }, 30000 + r.ids.length * ESPERA_POR_CIFRA);
      if (await limiteDesde(estado.pestana, inicio)) {
        await parar(estado, AVISOS.limite, "limite");
        return;
      }
      const c = await enviar("/api/extension/meta/cifras", { empresa_id: tarea.empresa_id, detalles: leidas.detalles || [] });
      anotar(estado, `${etiqueta}: ${c.resumen}`);
    }
    estado.hechos += 1;
    estado.seguidos = 0;
  } catch (error) {
    if (error.token || /no responde/.test(error.message)) {
      await parar(estado, error.message, "panel");
      return;
    }
    estado.errores += 1;
    estado.seguidos += 1;
    anotar(estado, `${etiqueta}: ${error.message}`);
    if (tarea.tipo === "empresa") {  // el panel la deja para más tarde (6 h, hasta 3 veces)
      await enviar("/api/extension/meta/busqueda",
        { empresa_id: tarea.empresa_id, tipo: "empresa", estado: "error", motivo: error.message }).catch(() => {});
    }
    if (estado.seguidos >= MAX_ERRORES_SEGUIDOS) {
      await parar(estado, `${estado.seguidos} errores seguidos. Puede que la Biblioteca haya cambiado: avisa para revisar la extensión.`);
      return;
    }
  }
  await guardarEstado(estado);
  await insignia(estado);
  const pausa = PAUSA_MIN + Math.random() * (PAUSA_MAX - PAUSA_MIN);
  await chrome.alarms.create(ALARMA, { delayInMinutes: pausa / 60 });
}

async function empezar(lote, sola = false) {
  const estado = await leerEstado();
  if (!lote) throw new Error("Elige el lote");
  Object.assign(estado, { corriendo: true, lote, hechos: 0, errores: 0, seguidos: 0, aviso: null, motivo: null,
                          manual: false, vaciaEn: null });
  anotar(estado, (sola ? "Modo automático: " : "") + "empieza a buscar las empresas del lote en la Biblioteca.");
  await guardarEstado(estado);
  await insignia(estado);
  siguiente();
  return estado;
}

chrome.alarms.onAlarm.addListener((alarma) => {
  if (alarma.name === ALARMA) siguiente();
  if (alarma.name === ORDEN) revisarOrden();
});

chrome.runtime.onMessage.addListener((mensaje, remitente, responder) => {
  if (remitente.id !== chrome.runtime.id || !mensaje) return false;
  if (mensaje.tipo === "latido") {  // contenido.js sigue leyendo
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
    if (mensaje.tipo === "orden") return panel("/api/extension/orden");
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
const ORDEN = "radar-meta-orden";
const VACIA_MIN = 10;     // con la cola vacía, vuelve a pedir trabajo pasados estos minutos
const ATASCADA_MIN = 5;   // minutos sin avanzar y sin alarma: el navegador se cerró a medias

function programarOrden() {
  chrome.alarms.create(ORDEN, { periodInMinutes: 1 });
}
chrome.runtime.onStartup.addListener(programarOrden);
chrome.runtime.onInstalled.addListener(programarOrden);
chrome.alarms.get(ORDEN).then((a) => { if (!a) programarOrden(); });

async function revisarOrden() {
  const estado = await leerEstado();
  if (estado.corriendo) {
    const atascada = !(await chrome.alarms.get(ALARMA))
      && (Date.now() - (estado.pasoEn || 0)) / 60000 >= ATASCADA_MIN;
    if (atascada) {
      anotar(estado, "Sigue donde se quedó (el navegador se había cerrado a medias).");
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
    return;  // panel cerrado o sin token
  }
  if (!orden.automatico || !orden.lote) return;
  const minutos = (desde) => (Date.now() - (desde || 0)) / 60000;
  if (estado.aviso) {
    if (minutos(estado.paradaEn) < (REANUDAR[estado.motivo] ?? REANUDAR.error)) return;
    avisarEscritorio("Radar · Meta sigue", `Ha pasado la espera (${estado.aviso}): vuelve a trabajar sola.`);
  } else if (estado.vaciaEn && minutos(estado.vaciaEn) < VACIA_MIN) {
    return;
  }
  await empezar(orden.lote, true);
}

// Minutos de espera antes de seguir sola, según el motivo de la parada.
const REANUDAR = { error: 15, panel: 2, token: 2, sesion: 120, limite: 240, bloqueo: 240 };

/** Cuándo seguirá sola, en palabras («a las 18:40», «mañana a las 00:05»). */
function cuandoReanuda(estado) {
  const minutos = REANUDAR[estado.motivo] ?? REANUDAR.error;
  const hora = new Date(estado.paradaEn + (minutos + 1) * 60000);  // revisarOrden mira cada minuto
  const hhmm = hora.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  return (hora.toDateString() === new Date().toDateString() ? "a las " : "mañana a las ") + hhmm;
}

/** Notificación del sistema al parar y al seguir sola. Si no se puede, no pasa nada. */
function avisarEscritorio(titulo, texto) {
  try {
    chrome.notifications?.create({ type: "basic", iconUrl: "icono.png", title: titulo, message: texto.slice(0, 300) });
  } catch (_) { /* sin permiso: el aviso sigue en la ventana y en el panel */ }
}

// HTTP 429 («demasiadas peticiones»): el navegador enseña su página de error, donde contenido.js no corre, así que
// se mira la respuesta misma.
chrome.webRequest?.onCompleted.addListener((detalle) => {
  if (detalle.statusCode === 429 && detalle.tabId >= 0) {
    chrome.storage.session.set({ limite: { pestana: detalle.tabId, en: Date.now() } });
  }
}, { urls: ["https://www.facebook.com/ads/library/*"] });

async function limiteDesde(pestana, desde) {
  const { limite } = await chrome.storage.session.get("limite");
  return !!limite && limite.pestana === pestana && limite.en >= desde;
}
