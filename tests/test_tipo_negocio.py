"""Tipo de negocio, señales de Instagram, motor de la tabla y webs que redirigen a su dominio nuevo (2026-12-08).
Sin internet."""

from datetime import date, timedelta

import respx
from test_fase6 import lote  # noqa: F401  (fixture con 12 empresas de prueba)
from test_panel import cliente  # noqa: F401
from test_perfil_lote import correr, preparar_lote, simular_web

from radar import motor
from radar.config import cargar_ficha
from radar.estado import avance_lote
from radar.instagram_metricas import MedianasLote, analizar
from radar.perfil import empresas_pendientes, misma_empresa
from radar.puntuacion import puntuar
from radar.senales.instagram import DatosInstagram, a_rachas, audiencia, interaccion_baja, publica_menos
from radar.tipo_negocio import detectar

FICHA = {"sectores_objetivo": {"inmobiliaria": ["inmobiliaria"], "hotel": ["hotel"]},
         "sectores_descartados": {"hostelería": ["restaurante", "bar"]}}


# --- Tipo de negocio ---------------------------------------------------------------------------------

def test_gana_el_tipo_con_mas_puntos_no_la_primera_palabra():
    # Antes, la primera palabra que salía mandaba: inmobiliarias con "hotel" en un encabezado eran hoteles.
    t = detectar([("nombre", "Inmo Sol"), ("título", "Inmobiliaria Sol · pisos en venta"), ("h2", "Hotel en venta"),
                  ("h2", "Hotel con piscina")], FICHA)
    assert (t.tipo, t.puntos) == ("inmobiliaria", 3) and "título" in t.evidencia


def test_nombre_y_dominio_dicen_el_tipo():
    assert detectar([("nombre", "Inmobimurcia")], FICHA).tipo == "inmobiliaria"  # prefijo "inmo" en el nombre
    assert detectar([("nombre", "Inmo")], FICHA) is None  # el prefijo solo no vale
    t = detectar([("nombre", "Martínez Rincón"), ("dominio", "martinezrinconinmobiliaria.com")], FICHA)
    assert t.tipo == "inmobiliaria" and "dominio" in t.evidencia
    assert detectar([("dominio", "inmo-terramar.com")], FICHA).tipo == "inmobiliaria"
    assert detectar([("nombre", "Multiprecios Panda")], FICHA).tipo == "comercio o tienda"  # tipos generales
    assert detectar([("nombre", "Electricidad Miras S.L.U")], FICHA).tipo == "instalaciones y electricidad"
    assert detectar([("nombre", "Bar Pepe")], FICHA).tipo == "hostelería"  # el de la ficha y el general, juntos
    assert detectar([("nombre", "Pérez y Asociados")], FICHA) is None


def test_los_encabezados_suman_poco():
    zonas = [("h1", "Resort"), ("h1", "Resort"), ("h2", "Resort"), ("h3", "Resort"), ("h3", "Resort")]
    assert detectar(zonas, FICHA).puntos == 3  # como mucho 3 entre todos
    assert detectar(zonas + [("dominio", "inmobiliariasol.es"), ("descripción", "inmobiliaria")], FICHA).tipo == \
        "inmobiliaria"


def test_el_tipo_no_descarta_y_pone_el_sector(con, lote):  # noqa: F811
    with con:
        con.execute("UPDATE empresas SET nombre = 'Restaurante El Puerto' WHERE dominio = 'b.es'")
        con.execute("UPDATE empresas SET nombre = 'Inmobiliaria Sol' WHERE dominio = 'c.es'")
    ficha = cargar_ficha("prueba") | FICHA
    r = {x.empresa.fila["dominio"]: x for x in puntuar(con, lote, ficha, "prueba")}
    assert (r["b.es"].tipo, r["b.es"].grupo, r["b.es"].sector) == ("hostelería", "B", "")
    assert (r["c.es"].tipo, r["c.es"].sector) == ("inmobiliaria", "inmobiliaria")
    assert r["c.es"].empresa.senales["SECTOR_OBJETIVO"].valor == "inmobiliaria"
    guardado = con.execute("SELECT tipo FROM puntuaciones p JOIN empresas e ON e.id = p.empresa_id"
                           " WHERE e.dominio = 'b.es'").fetchone()[0]
    assert guardado == "hostelería"


# --- Señales de Instagram ------------------------------------------------------------------------------

def _metricas(dias: list[int], likes: int = 10, seguidores: int = 1000, privada: bool = False):
    hoy = date(2026, 12, 1)
    medios = [{"fecha": (hoy - timedelta(days=d)).isoformat(), "tipo": "imagen", "likes": likes, "comentarios": 0}
              for d in dias]
    return analizar({"usuario": "inmo", "seguidores": seguidores, "medios": medios, "privada": privada}, hoy)


LOTE = MedianasLote(cuentas=20, seguidores=800, publicaciones_90d=8, tasa_interaccion=2.0)


def test_senales_de_instagram():
    baja = _metricas([1, 5, 10], likes=5)  # 0,5 % frente a 2 % de mediana
    assert interaccion_baja(DatosInstagram(baja, LOTE)).valor is True
    assert interaccion_baja(DatosInstagram(_metricas([1, 5], likes=30), LOTE)).valor is False
    assert audiencia(DatosInstagram(baja, LOTE)).valor is True  # 1.000 seguidores frente a 800
    menos = _metricas([60, 62, 70, 75, 80, 10])  # 5 en los 45 anteriores, 1 en los últimos
    assert publica_menos(DatosInstagram(menos, LOTE)).valor is True
    assert a_rachas(DatosInstagram(_metricas([1, 40]), LOTE)).valor is True  # 39 días sin publicar
    assert a_rachas(DatosInstagram(_metricas([1, 8, 15, 22, 29, 36, 43, 50, 57, 64, 71, 78, 85]), LOTE)).valor is False
    pocas = MedianasLote(cuentas=3, seguidores=800, publicaciones_90d=8, tasa_interaccion=2.0)
    assert interaccion_baja(DatosInstagram(baja, pocas)).valor is None  # con 3 cuentas no se compara
    assert interaccion_baja(DatosInstagram(_metricas([1], privada=True), LOTE)).valor is None


# --- Motor de la tabla ---------------------------------------------------------------------------------

def test_la_puntuacion_guardada_se_rehace_sola(con, lote):  # noqa: F811
    assert avance_lote(con, lote)["grupos"] == {"A": 7, "B": 1, "C": 2, "descartada": 3}  # sin puntuar antes
    assert not motor.vieja(con, lote, cargar_ficha("prueba"))
    with con:  # un cambio cualquiera (aquí, un email que se verifica) deja vieja la puntuación guardada
        con.execute("UPDATE emails SET estado_verificacion = 'verificado' WHERE email = 'kike@k.es'")
    assert motor.vieja(con, lote, cargar_ficha("prueba"))
    avance_lote(con, lote)
    assert con.execute("SELECT p.contacto FROM puntuaciones p JOIN empresas e ON e.id = p.empresa_id"
                       " WHERE e.dominio = 'k.es'").fetchone()[0] == "listo"


def test_la_tabla_del_panel_guarda_lo_que_ensena(cliente, con, lote):  # noqa: F811
    with con:
        con.execute("UPDATE emails SET estado_verificacion = 'verificado' WHERE email = 'kike@k.es'")
    cliente.get(f"/lotes/{lote}")
    assert not motor.vieja(con, lote, cargar_ficha("prueba"))
    assert con.execute("SELECT COUNT(*) FROM puntuaciones WHERE lote_id = ? AND contacto = 'listo'",
                       (lote,)).fetchone()[0] == 7


# --- Webs que redirigen a su dominio nuevo ---------------------------------------------------------------

def test_misma_empresa():
    assert misma_empresa("inmovegamurcia.com", "inmovegamurcia.es")
    assert misma_empresa("casanova.es", "casanovamurcia.es")
    assert misma_empresa("inmolar.remax.es", "remaxinmolar.es")
    assert misma_empresa("castillohomes.es", "www.castillohomes.se")
    assert not misma_empresa("best-house.es", "central.best-house.com")  # la central de la franquicia
    assert not misma_empresa("pisos.es", "idealista.com")


@respx.mock
def test_redirige_a_su_dominio_nuevo_y_se_perfila_ese(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path, ["inmosol.com", "otra-inmo.es"])
    respx.get("https://inmosol.com/robots.txt").respond(404)
    respx.get("https://inmosol.com/").respond(301, headers={"location": "https://www.inmosol.es/"})
    simular_web("inmosol.es")
    respx.get("https://otra-inmo.es/robots.txt").respond(404)
    respx.get("https://otra-inmo.es/").respond(301, headers={"location": "https://idealista.com/pro/otra"})
    r = correr(con, lote_id, carpeta_datos)
    assert r.por_estado == {"ok": 1, "redirige_fuera": 1}
    fila = con.execute("SELECT dominio, estado_perfil, perfil_detalle FROM empresas WHERE dominio = 'inmosol.es'"
                       ).fetchone()
    assert fila["estado_perfil"] == "ok" and "su web inmosol.com redirige a su dominio nuevo inmosol.es" in \
        fila["perfil_detalle"]
    assert con.execute("SELECT estado_perfil FROM empresas WHERE dominio = 'otra-inmo.es'").fetchone()[0] == \
        "redirige_fuera"


@respx.mock
def test_no_coge_el_dominio_de_otra_empresa(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path, ["inmosol.com", "inmosol.es"])
    respx.get("https://inmosol.com/robots.txt").respond(404)
    respx.get("https://inmosol.com/").respond(301, headers={"location": "https://inmosol.es/"})
    simular_web("inmosol.es")
    correr(con, lote_id, carpeta_datos)
    assert con.execute("SELECT estado_perfil FROM empresas WHERE dominio = 'inmosol.com'").fetchone()[0] == \
        "redirige_fuera"
    assert empresas_pendientes(con, lote_id).recientes == 2  # no se reintenta en cada ejecución


@respx.mock
def test_su_dominio_nuevo_con_antibots_tambien_es_su_web(con, tmp_path, carpeta_datos):
    lote_id = preparar_lote(con, tmp_path, ["casanova.es"])
    respx.get("https://casanova.es/robots.txt").respond(404)
    respx.get("https://casanova.es/").respond(301, headers={"location": "https://casanovamurcia.es"})
    respx.get("https://casanovamurcia.es/robots.txt").respond(403)
    respx.get("https://casanovamurcia.es/").respond(403)
    correr(con, lote_id, carpeta_datos)
    fila = con.execute("SELECT dominio, estado_perfil FROM empresas").fetchone()
    assert (fila["dominio"], fila["estado_perfil"]) == ("casanovamurcia.es", "bloqueada_antibots")
