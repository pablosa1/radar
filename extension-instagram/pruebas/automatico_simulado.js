// Un «chrome» y un «fetch» de mentira para cargar background.js en una página normal (pruebas/automatico.html).
// Nada sale a internet: las respuestas del panel salen de SIMULADO.respuestas.
"use strict";
(function () {
  const almacen = { config: { panel: "http://127.0.0.1:8765", token: "prueba" } };
  const peticiones = [];
  const notificaciones = [];
  const respuestas = {};
  const nada = { addListener() {}, removeListener() {} };
  const sesion = {};
  const oyentesRed = [];
  window.chrome = {
    storage: { local: {
      get: async (clave) => ({ [clave]: almacen[clave] === undefined ? undefined : structuredClone(almacen[clave]) }),
      set: async (objeto) => { Object.assign(almacen, structuredClone(objeto)); },
    }, session: {
      get: async (clave) => ({ [clave]: sesion[clave] === undefined ? undefined : structuredClone(sesion[clave]) }),
      set: async (objeto) => { Object.assign(sesion, structuredClone(objeto)); },
    } },
    webRequest: { onCompleted: { addListener: (f) => oyentesRed.push(f) } },
    alarms: { create: async () => {}, clear: async () => true, get: async () => ({ name: "x" }), onAlarm: nada },
    notifications: { create: (opciones) => { notificaciones.push(opciones); } },
    runtime: { id: "prueba", onStartup: nada, onInstalled: nada, onMessage: nada },
    action: { setBadgeText: async () => {}, setBadgeBackgroundColor: async () => {} },
    tabs: {
      get: async () => ({ url: "about:blank" }), create: async () => ({ id: 1 }), update: async () => {},
      onUpdated: nada, sendMessage: () => new Promise(() => {}),  // la página nunca contesta: la cola no avanza
    },
  };
  window.fetch = async (url) => {
    const ruta = String(url).replace(/^http:\/\/127\.0\.0\.1:8765/, "");
    peticiones.push(ruta);
    const cuerpo = respuestas[ruta] || {};
    return { status: 200, ok: true, json: async () => structuredClone(cuerpo) };
  };
  let fallos = 0;
  function prueba(nombre, bien) {
    if (!bien) fallos += 1;
    const li = document.createElement("li");
    li.textContent = (bien ? "ok · " : "FALLO · ") + nombre;
    document.getElementById("salida").append(li);
  }
  function terminar() {
    document.title = fallos ? "FALLAN" : "OK";
  }
  window.SIMULADO = { almacen, peticiones, respuestas, notificaciones, prueba, terminar, sesion, oyentesRed };
})();
