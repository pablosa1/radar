"""Extensión de Instagram: cola, token y guardado de lo que lee (el JavaScript se prueba en
extension-instagram/pruebas/, en el navegador)."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from test_fase6 import lote  # noqa: F401  (fixture con 12 empresas de prueba)
from test_panel import BASE, cliente  # noqa: F401

from radar.config import cargar_ficha
from radar.errores import ErrorRadar
from radar.estudio_redes import cola as cola_redes
from radar.estudio_redes import guardar as guardar_revision
from radar.estudio_redes import leer_formulario
from radar.instagram_extension import cola, guardar, token, usuario_de
from radar.instagram_metricas import metricas_de, ultima_lectura
from radar.panel.app import crear_app
from radar.puntuacion import cargar_empresas
from radar.senales.catalogo import Observacion
from radar.senales.ejecucion import guardar_observacion

HOY = date(2026, 12, 6)


def _id(con, dominio):
    return con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]


def enlazar(con, dominio, usuario):
    with con:
        guardar_observacion(con, _id(con, dominio), "REDES_ENLAZADAS", Observacion(
            [{"red": "instagram", "usuario": usuario}], f"instagram {usuario}", f"https://{dominio}/", "alta"), False)


def leida(usuario="bpersonal", seguidores=310, medios=None, estado="leida", **extra):
    medios = medios if medios is not None else [
        {"fecha": (HOY - timedelta(days=d)).isoformat(), "tipo": t, "likes": 10, "comentarios": 1,
         "vistas": 200 if t == "reel" else None, "enlace": f"https://www.instagram.com/p/X{d}/", "hashtags": 2}
        for d, t in ((3, "reel"), (20, "imagen"), (50, "carrusel"))]
    return {"estado": estado, "datos": {"usuario": usuario, "seguidores": seguidores, "publicaciones": 40,
                                        "biografia": "Inmobiliaria", "web": None, "parcial": False,
                                        "medios": medios} | extra}


def test_token_estable(carpeta_datos):
    primero = token()
    assert len(primero) >= 32 and token() == primero
    assert (carpeta_datos / "token_extension.txt").read_text(encoding="utf-8") == primero


def test_cola_de_perfiles(con, lote):  # noqa: F811
    enlazar(con, "a.es", "aclinica")
    enlazar(con, "b.es", "bpersonal")
    enlazar(con, "c.es", "cnueva")
    enlazar(con, "e.es", "no vale)")  # usuario imposible: no se abre
    assert [p["usuario"] for p in cola(con, lote)] == ["aclinica", "bpersonal", "cnueva"]
    guardar(con, _id(con, "b.es"), "bpersonal", leida())
    assert [p["usuario"] for p in cola(con, lote)] == ["aclinica", "cnueva"]  # leída hace poco
    guardar_revision(con, _id(con, "c.es"), leer_formulario({"instagram_perfil": "si", "instagram_url": "@cnueva"}))
    assert [p["usuario"] for p in cola(con, lote)] == ["aclinica"]  # revisada a mano hace poco
    with con:
        con.execute("UPDATE instagram_lecturas SET leida_en = '2020-01-01T00:00:00+00:00'")
    assert [p["usuario"] for p in cola(con, lote)] == ["aclinica", "bpersonal"]  # lectura caducada, al final


def test_la_cuenta_anotada_manda_sobre_la_de_la_web(con, lote):  # noqa: F811
    a = _id(con, "a.es")
    enlazar(con, "a.es", "vieja")
    guardar_revision(con, a, leer_formulario({"instagram_perfil": "si", "instagram_url": "@nueva"}))
    assert usuario_de(cargar_empresas(con, lote, [a])[0]) == "nueva"


def test_guardar_lectura_publica(con, lote):  # noqa: F811
    enlazar(con, "b.es", "bpersonal")
    b = _id(con, "b.es")
    resumen = guardar(con, b, "bpersonal", leida(), hoy=HOY)
    assert resumen == f"310 seguidores · 3 publicaciones y 1 reels en 90 días · última {HOY - timedelta(days=3)}"
    ig = cargar_empresas(con, lote, [b])[0].redes["instagram"]
    assert (ig.autor, ig.seguidores, ig.publicaciones_90d, ig.videos_90d) == ("extension-instagram", 310, 3, 1)
    e = cargar_empresas(con, lote, [b])[0]
    assert "leído por la extensión de Instagram el" in e.senales["SIN_INSTAGRAM"].evidencia
    fila = ultima_lectura(con, b)
    assert fila["resultado"] == "leida"
    m = metricas_de(fila)
    assert (m.seguidores, m.analizadas, m.vistas_medias_reels, m.privada) == (310, 3, 200, False)
    x = next(x for x in cola_redes(con, lote, cargar_ficha("prueba")) if x.empresa_id == b)
    assert x.estado == "revisada" and not x.instagram_no_existe


def test_cuenta_privada_y_cuenta_que_no_existe(con, lote):  # noqa: F811
    b, c = _id(con, "b.es"), _id(con, "c.es")
    guardar(con, b, "bpersonal", leida(estado="privada", medios=[]), hoy=HOY)
    m = metricas_de(ultima_lectura(con, b))
    assert m.privada and m.lecturas == ["Cuenta privada: solo se ven sus seguidores y cuántas publicaciones tiene."]
    ig = cargar_empresas(con, lote, [b])[0].redes["instagram"]
    assert ig.publicaciones_90d is None and ig.seguidores == 310
    assert guardar(con, c, "cvieja", {"estado": "no_existe"}) == "la cuenta no existe: a revisar a mano"
    assert "instagram" not in cargar_empresas(con, lote, [c])[0].redes
    x = next(x for x in cola_redes(con, lote, cargar_ficha("prueba")) if x.empresa_id == c)
    assert x.instagram_no_existe and x.estado == "pendiente"


def test_parcial_dice_o_mas(con, lote):  # noqa: F811
    b = _id(con, "b.es")
    medios = [{"fecha": (HOY - timedelta(days=d)).isoformat(), "tipo": "imagen", "likes": 5, "comentarios": 0}
              for d in range(1, 13)]
    resumen = guardar(con, b, "bpersonal", leida(medios=medios, parcial=True), hoy=HOY)
    assert "12 o más publicaciones" in resumen
    m = metricas_de(ultima_lectura(con, b))
    assert m.parcial and any("al menos" in x for x in m.lecturas)


@pytest.mark.parametrize("cuerpo, error", [
    ({"estado": "otro"}, "Estado no válido"),
    (leida(usuario="otra"), "no es el de la cola"),
    (leida(seguidores=-1), "seguidores"),
    (leida(seguidores=True), "seguidores"),
    (leida(medios=[{"fecha": "2030-01-01", "tipo": "imagen"}]), "fecha"),
    (leida(medios=[{"fecha": "2026-01-01", "tipo": "historia"}]), "tipo"),
    (leida(medios=[{"fecha": "2026-01-01", "tipo": "imagen"}] * 51), "publicaciones"),
    (leida(estado="privada"), "privada"),
    ({"estado": "leida"}, "Faltan los datos"),
])
def test_rechaza_lo_que_no_cuadra(con, lote, cuerpo, error):  # noqa: F811
    with pytest.raises(ErrorRadar, match=error):
        guardar(con, _id(con, "b.es"), "bpersonal", cuerpo, hoy=HOY)
    assert con.execute("SELECT count(*) FROM instagram_lecturas").fetchone()[0] == 0


def test_enlaces_ajenos_no_se_guardan(con, lote):  # noqa: F811
    b = _id(con, "b.es")
    medios = [{"fecha": "2026-12-01", "tipo": "imagen", "enlace": "https://evil.example/p/X/"},
              {"fecha": "2026-11-01", "tipo": "imagen", "enlace": "https://www.instagram.com/p/Bueno_1/"}]
    guardar(con, b, "bpersonal", leida(medios=medios, web="javascript:alert(1)"), hoy=HOY)
    m = metricas_de(ultima_lectura(con, b))
    assert m.web is None
    assert "evil.example" not in con.execute("SELECT datos_json FROM instagram_lecturas").fetchone()[0]


# --- Panel -----------------------------------------------------------------------------------------

def test_api_de_la_extension(cliente, con, lote):  # noqa: F811
    enlazar(con, "b.es", "bpersonal")
    externo = TestClient(crear_app("otro-token"), base_url=BASE)  # sin la cookie del panel
    assert externo.get(f"/api/extension/cola?lote={lote}").status_code == 401
    assert externo.get(f"/api/extension/cola?lote={lote}",
                       headers={"Authorization": "Bearer malo"}).status_code == 401
    cabecera = {"Authorization": f"Bearer {token()}"}
    assert externo.get("/api/extension/lotes", headers=cabecera).json()["lotes"][0]["nombre"] == "l1"
    perfiles = externo.get(f"/api/extension/cola?lote={lote}", headers=cabecera).json()["perfiles"]
    assert [p["usuario"] for p in perfiles if p["tipo"] == "perfil"] == ["bpersonal"]  # y las búsquedas, después
    b = perfiles[0]["empresa_id"]
    r = externo.post("/api/extension/instagram", headers=cabecera | {"Origin": "chrome-extension://abc"},
                     json={"empresa_id": b, "usuario": "bpersonal"} | leida())
    assert r.status_code == 200 and r.json()["ok"] and "310 seguidores" in r.json()["resumen"]
    malo = externo.post("/api/extension/instagram", headers=cabecera,
                        json={"empresa_id": b, "usuario": "bpersonal", "estado": "otro"})
    assert malo.status_code == 400 and "Estado no válido" in malo.json()["error"]
    assert externo.post("/api/extension/instagram", headers=cabecera, content=b"{no json").status_code == 400
    assert externo.get("/", headers=cabecera).status_code == 403  # el token de la extensión no abre el panel

    html = cliente.get(f"/empresas/{b}?lote={lote}").text
    assert "leída por la extensión el" in html and "cuenta pública" in html
    pagina = cliente.get("/extension").text
    assert token() in pagina and "Cargar descomprimida" in pagina and "extension-instagram" in pagina


def test_sin_token_en_la_cabecera_no_vale_la_cookie(cliente, lote):  # noqa: F811
    assert cliente.get(f"/api/extension/cola?lote={lote}").status_code == 401


def test_fecha_de_hoy_por_defecto(con, lote):  # noqa: F811
    medios = [{"fecha": date.today().isoformat(), "tipo": "reel", "likes": 1, "comentarios": 0, "vistas": 5}]
    assert "1 publicaciones y 1 reels" in guardar(con, _id(con, "b.es"), "bpersonal", leida(medios=medios))
