// Radar · Maps — ventana de la extensión: conexión con el panel, lote que completar, empezar y parar.
"use strict";

const $ = (id) => document.getElementById(id);

function pedir(mensaje) {
  return chrome.runtime.sendMessage(mensaje).then((r) => {
    if (!r || !r.ok) throw new Error((r && r.error) || "sin respuesta");
    return r.r;
  });
}

function pintar(estado) {
  $("aviso").hidden = !estado.aviso;
  $("aviso").textContent = estado.aviso || "";
  $("empezar").disabled = estado.corriendo;
  $("parar").disabled = !estado.corriendo;
  $("progreso").textContent = estado.cola.length
    ? `${estado.corriendo ? "Leyendo" : "Parada"} · ${estado.indice} de ${estado.cola.length} · ${estado.hechos} hechas · ${estado.errores} errores · ${estado.delDia || 0} páginas hoy`
    : "";
  const registro = $("registro");
  registro.replaceChildren(...estado.registro.map((t) => Object.assign(document.createElement("li"), { textContent: t })));
}

function error(texto) {
  $("aviso").hidden = false;
  $("aviso").textContent = texto;
}

async function cargarLotes(seleccionado) {
  try {
    const { lotes } = await pedir({ tipo: "lotes" });
    const select = $("lote");
    select.replaceChildren(Object.assign(document.createElement("option"), { value: "", textContent: "— ninguno: solo las búsquedas —" }),
      ...lotes.map((l) => Object.assign(document.createElement("option"), { value: String(l.id), textContent: l.nombre })));
    if (seleccionado) select.value = String(seleccionado);
  } catch (e) {
    error(e.message);
    $("ajustes").open = true;
  }
}

async function iniciar() {
  const { config } = await chrome.storage.local.get("config");
  if (config) {
    $("panel").value = config.panel;
    $("token").value = config.token;
  } else {
    $("ajustes").open = true;
  }
  const estado = await pedir({ tipo: "estado" });
  pintar(estado);
  await cargarLotes(estado.lote);
}

$("guardar").addEventListener("click", async () => {
  const panel = $("panel").value.trim();
  if (!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?\/?$/.test(panel)) {
    error("El panel tiene que ser http://127.0.0.1:<puerto> (el que muestra radar panel).");
    return;
  }
  await chrome.storage.local.set({ config: { panel, token: $("token").value.trim() } });
  $("aviso").hidden = true;
  await cargarLotes();
});

$("empezar").addEventListener("click", async () => {
  try {
    pintar(await pedir({ tipo: "empezar", lote: $("lote").value ? Number($("lote").value) : null }));
  } catch (e) {
    error(e.message);
  }
});

$("parar").addEventListener("click", async () => pintar(await pedir({ tipo: "parar" })));

chrome.storage.onChanged.addListener((cambios) => {
  if (cambios.estado && cambios.estado.newValue) pintar(cambios.estado.newValue);
});

iniciar().catch((e) => error(e.message));
