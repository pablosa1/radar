// Radar · Instagram — recorre la cola de un lote, una página cada 10 segundos.
//
// La cola tiene dos tipos de tarea:
// - perfil: abre (o reutiliza) una pestaña de Radar con instagram.com/<usuario>/, espera a que cargue, pide a
//   contenido.js que lea las cifras y se las manda al panel de Radar (127.0.0.1) con el token de la extensión;
// - buscar: abre instagram.com/explore/, escribe el nombre de la empresa en la barra de búsqueda y manda al panel
//   las 3 primeras cuentas que salen; el panel se queda con las que encajan y devuelve la mejor, que se lee a
//   continuación. Si ninguna encaja y la empresa tiene web, busca enseguida el nombre de su web.
// Se para sola si Instagram pide iniciar sesión o verificar la cuenta (no intenta esquivarlo), si responde
// «demasiadas peticiones» (HTTP 429: espera 4 horas), si el panel rechaza el token o tras 5 errores seguidos.
// Con el modo automático del panel arranca sola y, tras una parada, se reanuda sola pasado un rato (al final).
"use strict";

const PAUSA_MIN = 10;   // segundos entre perfiles (decidido por el usuario el 2026-12-07; antes 30–40)
const PAUSA_MAX = 10;   // 10 s justos desde el 2026-12-09 (decisión del usuario). Chrome y Edge solo aceptan alarmas de menos de 30 s en extensiones cargadas sin empaquetar
const MAX_ERRORES_SEGUIDOS = 5;
const ESPERA_CARGA = 30000;
const ESPERA_LECTURA = 25000;
const MAX_REGISTRO = 40;
const ALARMA = "radar-siguiente";

// --- Estado (en chrome.storage: el service worker se duerme entre perfiles) -------------------------

async function leerEstado() {
  const { estado } = await chrome.storage.local.get("estado");
  return estado || { corriendo: false, lote: null, cola: [], indice: 0, hechos: 0, errores: 0, seguidos: 0,
                     pestana: null, registro: [], aviso: null };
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

/** Cuenta al panel cómo va (página «Extensión»). Si no responde, da igual: no para nada. */
function contarAlPanel(estado) {
  panel("/api/extension/estado", {
    method: "POST",
    body: JSON.stringify({ extension: "instagram", corriendo: estado.corriendo, indice: estado.indice,
                           total: estado.cola.length, hechos: estado.hechos, errores: estado.errores,
                           aviso: estado.aviso || "", reanuda: estado.reanuda || "", registro: estado.registro.slice(0, 8) }),
  }).catch(() => {});
}

// --- Pestaña de Instagram ---------------------------------------------------------------------------

function esperarCarga(pestanaId) {
  return new Promise((resolver, rechazar) => {
    const plazo = setTimeout(() => {
      chrome.tabs.onUpdated.removeListener(escuchar);
      rechazar(new Error("la página tardó demasiado en cargar"));
    }, ESPERA_CARGA);
    function escuchar(id, cambio) {
      if (id === pestanaId && cambio.status === "complete") {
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
  const pestana = await chrome.tabs.create({ url, active: false });
  estado.pestana = pestana.id;
  await esperarCarga(pestana.id);
  return pestana.id;
}

function pedir(pestanaId, mensaje) {
  return Promise.race([
    chrome.tabs.sendMessage(pestanaId, mensaje),
    new Promise((_, rechazar) => setTimeout(() => rechazar(new Error("no se pudo leer a tiempo")), ESPERA_LECTURA)),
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
    avisarEscritorio("Radar · Instagram se ha parado",
      `${aviso} Con el modo automático sigue sola ${estado.reanuda}; mientras, los demás siguen trabajando.`);
  }
  await chrome.alarms.clear(ALARMA);
  await guardarEstado(estado);
  await insignia(estado);
}

async function siguiente() {
  const estado = await leerEstado();
  if (!estado.corriendo) return;
  estado.pasoEn = Date.now();  // si Chrome se cierra a medias, revisarOrden ve que lleva rato sin avanzar
  if (estado.indice >= estado.cola.length) {
    anotar(estado, `Cola terminada: ${estado.hechos} páginas leídas, ${estado.errores} errores.`);
    await parar(estado, null);
    return;
  }
  const tarea = estado.cola[estado.indice];
  estado.indice += 1;
  const busqueda = tarea.tipo === "buscar";
  const etiqueta = busqueda ? `Buscar «${tarea.consulta}»` : `@${tarea.usuario}`;
  // La búsqueda se escribe en la barra desde /explore/: su rejilla no tiene enlaces a perfiles que se confundan
  // con los resultados.
  const url = busqueda
    ? "https://www.instagram.com/explore/"
    : `https://www.instagram.com/${encodeURIComponent(tarea.usuario)}/`;
  const inicioPaso = Date.now();
  let respuesta;
  try {
    const pestana = await abrir(estado, url);
    await guardarEstado(estado);
    respuesta = await pedir(pestana, busqueda ? { tipo: "buscar", consulta: tarea.consulta }
      : { tipo: "leer", usuario: tarea.usuario });
  } catch (error) {
    respuesta = { estado: "error", motivo: String(error.message || error) };
  }
  if (await limiteDesde(estado.pestana, inicioPaso)) {
    estado.indice -= 1;
    await parar(estado, "Instagram responde «demasiadas peticiones» (HTTP 429). No recargues la pestaña: hay que dejarlo descansar unas horas.", "limite");
    return;
  }
  if (respuesta.estado === "login") {
    estado.indice -= 1;
    await parar(estado, "Instagram pide iniciar sesión. Inicia sesión en instagram.com y pulsa Empezar.", "sesion");
    return;
  }
  if (respuesta.estado === "verificacion") {
    estado.indice -= 1;
    await parar(estado, "Instagram pide verificar la cuenta. Resuélvelo tú en instagram.com y espera unas horas antes de seguir.", "verificacion");
    return;
  }
  if (respuesta.estado === "error") {
    estado.errores += 1;
    estado.seguidos += 1;
    anotar(estado, `${etiqueta}: ${respuesta.motivo}`);
    if (estado.seguidos >= MAX_ERRORES_SEGUIDOS) {
      await parar(estado, `${estado.seguidos} errores seguidos. Puede que Instagram haya cambiado: avisa para revisar la extensión.`);
      return;
    }
  } else {
    try {
      const r = busqueda
        ? await panel("/api/extension/instagram/busqueda", {
          method: "POST",
          body: JSON.stringify({ empresa_id: tarea.empresa_id, consulta: tarea.consulta, ...respuesta }),
        })
        : await panel("/api/extension/instagram", {
          method: "POST",
          body: JSON.stringify({ empresa_id: tarea.empresa_id, usuario: tarea.usuario, ...respuesta }),
        });
      estado.hechos += 1;
      estado.seguidos = 0;
      anotar(estado, `${etiqueta}: ${r.resumen}`);
      // La cuenta que mejor encaja se lee justo después de la búsqueda; si no encajó ninguna, se busca a
      // continuación el nombre de su web (si lo trae la tarea).
      if (Array.isArray(r.leer) && r.leer.length) {
        estado.cola.splice(estado.indice, 0, ...r.leer.slice(0, 1));
      } else if (busqueda && tarea.alternativa && !r.encajan) {
        estado.cola.splice(estado.indice, 0, { tipo: "buscar", empresa_id: tarea.empresa_id, nombre: tarea.nombre,
                                                consulta: tarea.alternativa });
      }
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
  const { perfiles } = await panel(`/api/extension/cola?lote=${encodeURIComponent(lote)}`);
  Object.assign(estado, { corriendo: perfiles.length > 0, lote, cola: perfiles, indice: 0, hechos: 0, errores: 0,
                          seguidos: 0, aviso: null, motivo: null, manual: false,
                          vaciaEn: perfiles.length ? null : Date.now() });
  const busquedas = perfiles.filter((t) => t.tipo === "buscar").length;
  if (perfiles.length || !sola) {
    anotar(estado, (sola ? "Modo automático: " : "") + (perfiles.length
      ? `empieza con ${perfiles.length - busquedas} perfiles y ${busquedas} búsquedas por nombre en la cola.`
      : "no hay nada por leer en ese lote."));
  }
  await guardarEstado(estado);
  await insignia(estado);
  if (perfiles.length) siguiente();
  return estado;
}

chrome.alarms.onAlarm.addListener((alarma) => {
  if (alarma.name === ALARMA) siguiente();
  if (alarma.name === ORDEN) revisarOrden();
});

chrome.runtime.onMessage.addListener((mensaje, remitente, responder) => {
  if (remitente.id !== chrome.runtime.id || !mensaje) return false;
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
    avisarEscritorio("Radar · Instagram sigue", `Ha pasado la espera (${estado.aviso}): vuelve a trabajar sola.`);
  }
  await empezar(orden.lote, true);
}

/** Cuándo se reanudará sola, en palabras («a las 18:40», «mañana a las 00:05»): el panel y la notificación lo
 * enseñan. */
function cuandoReanuda(estado) {
  if (estado.motivo === "tope") return "mañana";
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

// Minutos de espera antes de reanudar sola, según el motivo de la parada. Si Instagram pide iniciar sesión o
// verificar la cuenta, se vuelve a probar pasado un rato largo: si sigue pidiéndolo, se para otra vez.
const REANUDAR = { error: 15, panel: 2, sesion: 120, verificacion: 360, limite: 240 };

// HTTP 429 («demasiadas peticiones»): Edge enseña su página de error, donde contenido.js no corre, así que se mira
// la respuesta misma. Vale tanto la de la página como la de la barra de búsqueda.
chrome.webRequest?.onCompleted.addListener((detalle) => {
  if (detalle.statusCode === 429 && detalle.tabId >= 0) {
    chrome.storage.session.set({ limite: { pestana: detalle.tabId, en: Date.now() } });
  }
}, { urls: ["https://www.instagram.com/*"] });

async function limiteDesde(pestana, desde) {
  const { limite } = await chrome.storage.session.get("limite");
  return !!limite && limite.pestana === pestana && limite.en >= desde;
}

function puedeReanudar(estado, minutos) {
  return minutos >= (REANUDAR[estado.motivo] ?? REANUDAR.error);
}
