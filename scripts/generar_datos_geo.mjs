// Genera los datos geográficos de Radar (mapa del panel y ubicación de las empresas). No hace falta
// repetirlo: el resultado ya está en el repositorio. Solo para actualizar los datos.
//
//   npm install --ignore-scripts es-atlas@0.6.0 spanish-cities-info@2.4.2 topojson-client@3
//   node scripts/generar_datos_geo.mjs <carpeta con node_modules>
//
// Salidas:
//   src/radar/datos/municipios.csv          ine;nombre;lat;lon;codigos_postales (separados por espacios)
//   src/radar/panel/static/provincias.json  contorno de cada provincia en [lon, lat] (3 decimales ≈ 100 m)
//
// Fuentes (licencias en docs/05_cumplimiento.md, apartado 3):
//   - Municipios, centroides y códigos postales: paquete spanish-cities-info (ISC). Coordenadas del IGN vía
//     Opendatasoft (CC BY 4.0); códigos postales del INE (Callejero del Censo Electoral, CC BY 4.0).
//   - Contornos de provincias: paquete es-atlas (MIT), con datos del IGN (CC BY 4.0).
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const base = process.argv[2];
if (!base) throw new Error("Falta la carpeta con node_modules");
const require = createRequire(path.join(path.resolve(base), "package.json"));
const raiz = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");

// --- Municipios -------------------------------------------------------------------------------------
const datos = path.dirname(require.resolve("spanish-cities-info/package.json")) + "/dist/data/";
const ciudades = JSON.parse(fs.readFileSync(datos + "cities.json", "utf8"));
const postales = JSON.parse(fs.readFileSync(datos + "postalCodes.json", "utf8"));
const filas = [];
for (const lista of Object.values(ciudades)) {
  for (const [nombre, ine, lat, lon] of lista) {
    if (nombre.includes(";")) throw new Error(`Nombre con ';': ${nombre}`);
    const cps = (postales[ine] || []).filter((cp) => /^\d{5}$/.test(cp) && cp !== "28000").sort();
    filas.push([ine, nombre, lat.toFixed(4), lon.toFixed(4), cps.join(" ")]);
  }
}
filas.sort((a, b) => a[0].localeCompare(b[0]));
const cabecera =
  "# Municipios de España (INE): código, nombre, centroide del término municipal y códigos postales.\n" +
  "# Generado con scripts/generar_datos_geo.mjs. Fuentes: IGN vía Opendatasoft (centroides) e INE (códigos\n" +
  "# postales), ambos CC BY 4.0, a través del paquete spanish-cities-info (ISC). No editar a mano.\n";
fs.writeFileSync(path.join(raiz, "src/radar/datos/municipios.csv"),
  cabecera + "ine;nombre;lat;lon;codigos_postales\n" + filas.map((f) => f.join(";")).join("\n") + "\n");

// --- Provincias -------------------------------------------------------------------------------------
const { feature } = require("topojson-client");
const topo = require("es-atlas/es/provinces.json");
const redondear = (anillo) => {
  const salida = [];
  for (const [lon, lat] of anillo) {
    const punto = [Math.round(lon * 1000) / 1000, Math.round(lat * 1000) / 1000];
    const ultimo = salida[salida.length - 1];
    if (!ultimo || ultimo[0] !== punto[0] || ultimo[1] !== punto[1]) salida.push(punto);
  }
  return salida;
};
const provincias = feature(topo, topo.objects.provinces).features.map((f) => {
  const poligonos = f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates;
  // Solo el anillo exterior de cada polígono: para un mapa de fondo bastan, y los huecos son enclaves.
  const anillos = poligonos.map((p) => redondear(p[0])).filter((a) => a.length >= 4);
  return { codigo: f.id, anillos };
});
provincias.sort((a, b) => a.codigo.localeCompare(b.codigo));
fs.writeFileSync(path.join(raiz, "src/radar/panel/static/provincias.json"),
  JSON.stringify({ fuente: "IGN (CC BY 4.0) vía es-atlas", provincias }));
console.log(`${filas.length} municipios, ${provincias.length} provincias`);
