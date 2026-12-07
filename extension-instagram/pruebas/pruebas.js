// Pruebas del lector (parser.js). Se abren en el navegador: pruebas/pruebas.html. Los JSON imitan los dos
// formatos que usa Instagram (el antiguo "edge_..." y el nuevo "xdt_..."); los datos son inventados.
"use strict";

const resultados = [];
function prueba(nombre, fn) {
  try {
    fn();
    resultados.push(["ok", nombre]);
  } catch (e) {
    resultados.push(["FALLO", `${nombre}: ${e.message}`]);
  }
}
function igual(a, b, que) {
  const ja = JSON.stringify(a), jb = JSON.stringify(b);
  if (ja !== jb) throw new Error(`${que || ""} esperaba ${jb} y salió ${ja}`);
}
const seg = (iso) => Math.floor(Date.parse(iso) / 1000);

// Formato antiguo (web_profile_info).
const ANTIGUO = { data: { user: {
  username: "ClinicaSol", biography: "Clínica dental en Murcia", external_url: "https://clinicasol.es/",
  is_private: false, is_business_account: false, is_professional_account: false,
  edge_followed_by: { count: 1240 }, edge_follow: { count: 300 },
  edge_mutual_followed_by: { count: 2, edges: [{ node: { username: "amiga_del_usuario" } }] },
  edge_owner_to_timeline_media: { count: 87, edges: [
    { node: { __typename: "GraphVideo", shortcode: "AAA", is_video: true, product_type: "clips",
              taken_at_timestamp: seg("2026-11-30T10:00:00Z"), edge_liked_by: { count: 90 },
              edge_media_to_comment: { count: 10 }, video_view_count: 2300, owner: { id: "1", username: "clinicasol" },
              edge_media_to_caption: { edges: [{ node: { text: "Antes y después #dental #murcia" } }] } } },
    { node: { __typename: "GraphSidecar", shortcode: "BBB", taken_at_timestamp: seg("2026-10-01T10:00:00Z"),
              edge_media_preview_like: { count: 20 }, edge_media_to_comment: { count: 0 },
              owner: { id: "1", username: "clinicasol" } } },
  ] },
} } };

// Formato nuevo (GraphQL "xdt").
const NUEVO = { data: { xdt_api__v1__feed__user_timeline_graphql_connection: { edges: [
  { node: { code: "CCC", taken_at: seg("2026-12-01T09:00:00Z"), media_type: 2, product_type: "clips",
            like_count: 55, comment_count: 4, play_count: 1800, user: { username: "clinicasol" },
            caption: { text: "Reel #uno" } } },
  { node: { code: "DDD", taken_at: seg("2026-11-20T09:00:00Z"), media_type: 1, product_type: "feed",
            like_count: 12, comment_count: 1, like_and_view_counts_disabled: false, user: { username: "clinicasol" },
            caption: null } },
  { node: { code: "OCU", taken_at: seg("2026-11-10T09:00:00Z"), media_type: 8, like_count: 0, comment_count: 2,
            like_and_view_counts_disabled: true, user: { username: "clinicasol" } } },
  { node: { code: "ZZZ", taken_at: seg("2026-11-25T09:00:00Z"), media_type: 1, like_count: 999,
            user: { username: "otra_cuenta" } } },
] } } };
const CUENTA_NUEVA = { data: { user: { username: "clinicasol", follower_count: 1300, media_count: 88,
  biography: "Clínica dental", external_url: null, is_private: false, account_type: 2 } } };

prueba("formato antiguo: cuenta y publicaciones", () => {
  const a = RadarParser.recorrer(ANTIGUO, "@clinicasol", RadarParser.nuevo());
  const r = RadarParser.resultado(a);
  igual(r.estado, "leida");
  igual([r.datos.usuario, r.datos.seguidores, r.datos.publicaciones], ["ClinicaSol", 1240, 87]);
  igual(r.datos.biografia, "Clínica dental en Murcia");
  igual(r.datos.parcial, true);
  igual(r.datos.medios[0], { fecha: "2026-11-30", tipo: "reel", likes: 90, comentarios: 10, vistas: 2300,
                             enlace: "https://www.instagram.com/reel/AAA/", hashtags: 2 });
  igual(r.datos.medios[1].tipo, "carrusel");
  igual(r.datos.medios[1].likes, 20);
  igual(r.datos.medios[1].vistas, null);
});

prueba("no guarda nada de otras cuentas (seguidores en común, sugeridas)", () => {
  const a = RadarParser.recorrer(ANTIGUO, "clinicasol", RadarParser.nuevo());
  RadarParser.recorrer(NUEVO, "clinicasol", a);
  const texto = JSON.stringify(RadarParser.resultado(a));
  if (texto.includes("amiga_del_usuario") || texto.includes("otra_cuenta") || texto.includes("ZZZ")) {
    throw new Error("se coló otra cuenta: " + texto);
  }
  if (texto.includes("Antes y después")) throw new Error("se guardó el texto de una publicación");
});

prueba("formato nuevo: reels, imágenes, carruseles y me gusta ocultos", () => {
  const a = RadarParser.recorrer(CUENTA_NUEVA, "clinicasol", RadarParser.nuevo());
  RadarParser.recorrer(NUEVO, "clinicasol", a);
  const r = RadarParser.resultado(a);
  igual([r.datos.seguidores, r.datos.publicaciones, r.datos.profesional], [1300, 88, true]);
  igual(r.datos.medios.map((m) => [m.fecha, m.tipo, m.likes, m.vistas]),
        [["2026-12-01", "reel", 55, 1800], ["2026-11-20", "imagen", 12, null], ["2026-11-10", "carrusel", null, null]]);
  igual(r.datos.medios[0].hashtags, 1);
  igual(r.datos.medios[1].enlace, "https://www.instagram.com/p/DDD/");
});

prueba("las dos fuentes se juntan sin repetir publicaciones", () => {
  const a = RadarParser.nuevo();
  RadarParser.recorrer(ANTIGUO, "clinicasol", a);
  RadarParser.recorrer(ANTIGUO, "clinicasol", a);
  RadarParser.recorrer(NUEVO, "clinicasol", a);
  igual(RadarParser.resultado(a).datos.medios.length, 5);
});

prueba("cuenta privada: solo cifras", () => {
  const privada = { data: { user: { username: "pepe", is_private: true, edge_followed_by: { count: 80 },
    edge_owner_to_timeline_media: { count: 12, edges: [] } } } };
  const r = RadarParser.resultado(RadarParser.recorrer(privada, "pepe", RadarParser.nuevo()));
  igual([r.estado, r.datos.seguidores, r.datos.publicaciones, r.datos.medios.length, r.datos.parcial],
        ["privada", 80, 12, 0, false]);
});

prueba("sin datos de la cuenta no hay resultado", () => {
  igual(RadarParser.resultado(RadarParser.recorrer(NUEVO, "nadie", RadarParser.nuevo())), null);
});

prueba("cifras de la cabecera (og:description)", () => {
  igual(RadarParser.deDescripcion("1,234 Followers, 56 Following, 78 Posts - See Instagram photos"),
        { seguidores: 1234, publicaciones: 78 });
  igual(RadarParser.deDescripcion("1.234 seguidores, 56 seguidos, 78 publicaciones - Ver fotos"),
        { seguidores: 1234, publicaciones: 78 });
  igual(RadarParser.deDescripcion("12,5 mil seguidores, 10 seguidos, 1.050 publicaciones - Ver"),
        { seguidores: 12500, publicaciones: 1050 });
  igual(RadarParser.leerCifra("3M"), 3000000);
  igual(RadarParser.leerCifra("12.5K"), 12500);
});

// Búsqueda por nombre: cuentas de los resultados (usuarios sueltos y dueños de publicaciones).
const BUSQUEDA = { data: { xdt_api__v1__fbsearch__topsearch_connection: { users: [
  { position: 0, user: { pk: "1", username: "solvia_alicante", full_name: "Solvia Inmobiliaria Alicante", is_verified: false } },
  { position: 1, user: { pk: "2", username: "solvia", full_name: "Solvia", is_verified: true } },
] }, media_grid: { sections: [{ layout_content: { medias: [{ media: { code: "X1", taken_at: 1,
  user: { username: "solvia_alicante", full_name: "Solvia Inmobiliaria Alicante" } } },
  { media: { code: "X2", taken_at: 2, user: { username: "pisos.levante", full_name: "Pisos Levante" } } }] } }] } } };

prueba("búsqueda: cuentas sin repetir y en orden", () => {
  igual(RadarParser.cuentas([BUSQUEDA]), [
    { usuario: "solvia_alicante", nombre: "Solvia Inmobiliaria Alicante" },
    { usuario: "solvia", nombre: "Solvia" },
    { usuario: "pisos.levante", nombre: "Pisos Levante" }]);
  igual(RadarParser.cuentas([{ data: { username: "no valido!", full_name: "x" } }]), []);
  igual(RadarParser.cuentas([BUSQUEDA], 1).length, 1);
});

prueba("teléfono de contacto de la cuenta (para confirmarla; no se guarda)", () => {
  const conTelefono = { data: { user: { username: "solvia_alicante", follower_count: 10, media_count: 0,
    is_private: false, public_phone_country_code: "34", public_phone_number: "679485072" } } };
  const r = RadarParser.resultado(RadarParser.recorrer(conTelefono, "solvia_alicante", RadarParser.nuevo()));
  igual(r.datos.telefono, "34 679485072");
  const sin = RadarParser.resultado(RadarParser.recorrer(ANTIGUO, "clinicasol", RadarParser.nuevo()));
  igual(sin.datos.telefono, null);
});

const lista = document.getElementById("resultados");
for (const [estado, texto] of resultados) {
  const li = document.createElement("li");
  li.textContent = `${estado} · ${texto}`;
  li.className = estado === "ok" ? "ok" : "fallo";
  lista.appendChild(li);
}
const fallos = resultados.filter(([e]) => e !== "ok").length;
document.getElementById("resumen").textContent =
  fallos ? `${fallos} de ${resultados.length} pruebas fallan` : `${resultados.length} pruebas, todas bien`;
document.title = fallos ? "FALLAN" : "OK";
