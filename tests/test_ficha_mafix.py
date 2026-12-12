"""Ficha con servicios, zonas, sectores y empleados (entrevista con Mafix). Sin internet."""

import pytest
from test_senales import contexto, senal

from radar.config import cargar_ficha
from radar.db import ahora
from radar.exportar import exportar
from radar.importar import importar_csv
from radar.puntuacion import puntuar, rango_empleados
from radar.senales.catalogo import Observacion
from radar.senales.ejecucion import guardar_observacion
from radar.zonas import provincia_de

FICHA = """
cliente: prueba
servicios:
  - nombre: Captación
    solo_sectores_objetivo: true
    senales: [RUNNING_META_ADS]
    oferta_entrada: Calculadora
  - nombre: Contenido
    provincias: [Murcia, Alacant]
    senales: [SIN_VIDEO]
    oferta_entrada: Auditoría
senales_clave: [RUNNING_META_ADS]
requisitos_a: [SECTOR_OBJETIVO]
pesos: {SECTOR_OBJETIVO: 3, SIN_VIDEO: 2}
umbral_b: 2
empleados: {min: 5, max: 50}
sectores_objetivo:
  clínica dental: [clínica dental, dentista]
  salón de celebraciones: [salón de celebraciones]
sectores_descartados:
  hostelería: [restaurante, bar]
exportar_grupos: [A, B]
plantillas:
  - id: meta_y_video
    nombre: Píxel y sin vídeo
    alguna: [[RUNNING_META_ADS], [SIN_VIDEO]]
  - id: captacion_meta
    nombre: Píxel de Meta
    servicio: Captación
    senales: [RUNNING_META_ADS]
  - id: contenido_sin_video
    nombre: Sin vídeo
    servicio: Contenido
    senales: [SIN_VIDEO]
    sin: [RUNNING_META_ADS]
  - id: reserva_contenido
    nombre: Contenido (reserva)
    servicio: Contenido
    grupos: [A]
"""

# dominio: (columnas del CSV, señales)
CASOS = {
    "dental-sevilla.es": ({"provincia": "Sevilla", "sector": "Clínica Dental"}, {"RUNNING_META_ADS": True}),
    "tienda-murcia.es": ({"cp": "30008", "sector": "Ferretería"}, {"RUNNING_META_ADS": True, "SIN_VIDEO": True}),
    "tienda-sevilla.es": ({"provincia": "Sevilla", "sector": "Ferretería"}, {"SIN_VIDEO": True}),
    "restaurante.es": ({"municipio": "Molina de Segura", "sector": "Restaurante"}, {"SIN_VIDEO": True}),
    "salon.es": ({"municipio": "Murcia", "sector": "Restaurante"}, {"SECTOR_OBJETIVO": "salón de celebraciones"}),
    "pequena.es": ({"provincia": "Murcia", "sector": "Clínica dental", "empleados": "2"}, {}),
    "sin-zona.es": ({"sector": "Ferretería"}, {"SIN_VIDEO": True}),
    "elche.es": ({"municipio": "Elx", "empleados": "de 6 a 10"}, {"SIN_VIDEO": True}),
}


@pytest.fixture
def lote(con, tmp_path, monkeypatch):
    clientes = tmp_path / "clientes"
    clientes.mkdir()
    (clientes / "prueba.yaml").write_text(FICHA, encoding="utf-8")
    monkeypatch.setenv("RADAR_CLIENTES", str(clientes))
    monkeypatch.setenv("RADAR_EXPORTACIONES", str(tmp_path / "exportaciones"))
    columnas = ["web", "provincia", "cp", "municipio", "sector", "nº empleados"]
    filas = [";".join(columnas)]
    for dominio, (datos, _s) in CASOS.items():
        datos = datos | {"nº empleados": datos.get("empleados", "")}
        filas.append(";".join([dominio] + [datos.get(c, "") for c in columnas[1:]]))
    (tmp_path / "e.csv").write_text("\n".join(filas) + "\n", encoding="utf-8")
    importar_csv(con, tmp_path / "e.csv", "prueba", "l2")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'l2'").fetchone()[0]
    with con:
        con.execute("UPDATE empresas SET estado_perfil = 'ok', perfil_en = ?", (ahora(),))
        for dominio, (_d, senales) in CASOS.items():
            empresa_id = con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]
            for id_senal, valor in senales.items():
                guardar_observacion(con, empresa_id, id_senal, Observacion(valor, f"ev {id_senal}", None, "alta"), False)
            persona = con.execute("INSERT INTO personas (empresa_id, nombre_completo, nombre, apellido1, extraida_en)"
                                  " VALUES (?, 'Ana Gil', 'Ana', 'Gil', ?)", (empresa_id, ahora())).lastrowid
            con.execute("INSERT INTO emails (empresa_id, persona_id, email, tipo, origen, estado_verificacion)"
                        " VALUES (?, ?, ?, 'personal', 'deducido', 'verificado')", (empresa_id, persona, f"ana@{dominio}"))
    return lote_id


def test_provincia_de():
    assert provincia_de("Alacant", None, None) == "Alicante"
    assert provincia_de("València", None, None) == "Valencia"
    assert provincia_de(None, "30008", None) == "Murcia"
    assert provincia_de(None, "03.203", None) == "Alicante"
    assert provincia_de(None, None, "Molina de Segura") == "Murcia"
    assert provincia_de("", "", "Pueblo Inventado") is None
    assert provincia_de("Murcia", "41001", None) == "Murcia"  # la columna provincia manda


@pytest.mark.parametrize("texto, rango", [
    ("12", (12, 12)), ("6-10", (6, 10)), ("De 6 a 10 empleados", (6, 10)), ("más de 50", (51, float("inf"))),
    ("50+", (50, float("inf"))), ("menos de 5", (0, 4)), ("1.200", (1200, 1200)), ("", None), ("n/d", None),
])
def test_rango_empleados(texto, rango):
    assert rango_empleados(texto) == rango


def test_importar_reconoce_provincia_cp_y_empleados(con, lote):
    fila = con.execute("SELECT provincia, codigo_postal, empleados, extra_json FROM empresas WHERE dominio = 'pequena.es'"
                       ).fetchone()
    assert (fila["provincia"], fila["empleados"], fila["extra_json"]) == ("Murcia", "2", None)
    assert con.execute("SELECT codigo_postal FROM empresas WHERE dominio = 'tienda-murcia.es'").fetchone()[0] == "30008"


def test_grupos_por_servicio_zona_sector_y_tamano(con, lote):
    resultados = {r.empresa.fila["dominio"]: r for r in puntuar(con, lote, cargar_ficha("prueba"), "prueba")}
    dental = resultados["dental-sevilla.es"]
    assert (dental.grupo, dental.servicio, dental.oferta_entrada, dental.sector) == \
        ("A", "Captación", "Calculadora", "clínica dental")
    assert "en sector del CSV" in dental.empresa.senales["SECTOR_OBJETIVO"].evidencia and dental.tipo == "clínica dental"
    tienda = resultados["tienda-murcia.es"]  # señal clave pero sin sector objetivo: B, no A
    assert tienda.grupo == "B" and "pero falta Sector objetivo" in tienda.motivo and tienda.servicio == "Contenido"
    assert resultados["tienda-sevilla.es"].grupo == "descartada"
    assert "Sevilla queda fuera de su zona" in resultados["tienda-sevilla.es"].motivo
    assert "solo para sectores objetivo" in resultados["tienda-sevilla.es"].motivo
    restaurante = resultados["restaurante.es"]  # un tipo que no es objetivo no descarta (2026-12-08): misma lógica
    assert (restaurante.tipo, restaurante.grupo, restaurante.sector) == ("hostelería", "B", "")
    assert resultados["salon.es"].grupo == "B" and resultados["salon.es"].servicio == "Captación"  # objetivo manda
    assert resultados["pequena.es"].motivo.startswith("demasiado pequeña: 2 empleados")
    sin_zona = resultados["sin-zona.es"]
    assert sin_zona.grupo == "B" and sin_zona.servicio == "Contenido" and "zona sin confirmar" in sin_zona.motivo
    assert resultados["elche.es"].provincia == "Alicante" and resultados["elche.es"].grupo == "B"


def test_smartlead_lleva_servicio_y_oferta(con, lote, tmp_path):
    exportar(con, lote, "l2", cargar_ficha("prueba"), "prueba")
    import csv

    with (tmp_path / "exportaciones" / "l2" / "smartlead.csv").open(encoding="utf-8") as archivo:
        filas = {f["website"]: f for f in csv.DictReader(archivo)}
    assert filas["dental-sevilla.es"]["servicio"] == "Captación"
    assert filas["dental-sevilla.es"]["oferta_entrada"] == "Calculadora"
    assert filas["tienda-murcia.es"]["oferta_entrada"] == "Auditoría"
    assert "tienda-sevilla.es" not in filas and filas["restaurante.es"]["sector"] == ""


def test_plantilla_de_cada_empresa(con, lote, tmp_path):
    resultados = {r.empresa.fila["dominio"]: r for r in puntuar(con, lote, cargar_ficha("prueba"), "prueba")}
    assert resultados["dental-sevilla.es"].plantilla == "captacion_meta"
    assert resultados["tienda-murcia.es"].plantilla == "meta_y_video"  # la primera que encaja manda
    assert resultados["restaurante.es"].plantilla == "contenido_sin_video"
    assert resultados["salon.es"].plantilla == ""  # Captación sin píxel: ninguna encaja
    assert resultados["tienda-sevilla.es"].plantilla == ""  # descartada
    resumen = exportar(con, lote, "l2", cargar_ficha("prueba"), "prueba")
    import csv

    with (tmp_path / "exportaciones" / "l2" / "smartlead.csv").open(encoding="utf-8") as archivo:
        filas = {f["website"]: f for f in csv.DictReader(archivo)}
    assert filas["dental-sevilla.es"]["plantilla"] == "captacion_meta" and filas["salon.es"]["plantilla"] == ""
    assert resumen.sin_plantilla == 1


def test_la_plantilla_propone_su_servicio(con, lote, tmp_path):
    # Con `propone`, el caso del email manda sobre el servicio que eligen las señales, pero solo si ese servicio
    # le es posible: Contenido no llega a Sevilla, así que la clínica de Sevilla pasa a la plantilla siguiente.
    ficha = FICHA.replace("plantillas:\n", "plantillas:\n  - id: objetivo_contenido\n    nombre: x\n"
                          "    senales: [SECTOR_OBJETIVO]\n    propone: Contenido\n"
                          "  - id: video_primero\n    nombre: y\n    senales: [SIN_VIDEO]\n")
    (tmp_path / "clientes" / "prueba.yaml").write_text(ficha, encoding="utf-8")
    resultados = {r.empresa.fila["dominio"]: r for r in puntuar(con, lote, cargar_ficha("prueba"), "prueba")}
    salon = resultados["salon.es"]  # Murcia y sector objetivo: Captación por las señales, Contenido por su caso
    assert (salon.plantilla, salon.servicio, salon.oferta_entrada) == ("objetivo_contenido", "Contenido", "Auditoría")
    assert "servicio: Contenido (también Captación)" in salon.motivo
    assert resultados["dental-sevilla.es"].plantilla == "captacion_meta"
    tienda = resultados["tienda-murcia.es"]  # su señal clave es el píxel, pero la nota tiene que ser de su caso
    assert (tienda.plantilla, tienda.senal_principal.id) == ("video_primero", "SIN_VIDEO")


def test_senales_de_sector():
    ficha = {"sectores_objetivo": {"clínica dental": ["clínica dental"], "hotel": ["hotel"]},
             "sectores_descartados": {"hostelería": ["restaurante"]}}
    html = ('<html><head><title>Hotel Mar Menor</title></head><body><h2>Restaurante con vistas</h2>'
            '<h3>Clínica dental</h3></body></html>')
    objetivo = senal("SECTOR_OBJETIVO", contexto(html, ficha=ficha))
    assert objetivo.valor == "hotel" and "título" in objetivo.evidencia  # el título pesa más que los encabezados
    assert senal("SECTOR_DESCARTADO", contexto(html, ficha=ficha)).valor is False  # un solo tipo por empresa
    assert senal("TIPO_NEGOCIO", contexto(html, ficha=ficha)).valor == "hotel"
    bar = '<html><head><title>Restaurante El Puerto</title></head><body><h2>Hotel cercano</h2></body></html>'
    assert senal("SECTOR_DESCARTADO", contexto(bar, ficha=ficha)).valor == "hostelería"
    neutro = "<html><head><title>Ferretería López</title></head></html>"
    assert senal("SECTOR_OBJETIVO", contexto(neutro, ficha=ficha)).valor is False
    assert senal("SECTOR_OBJETIVO", contexto(neutro, ficha={})).valor is None


def test_ficha_de_mafix():
    ficha = cargar_ficha("mafix")
    assert [s["nombre"] for s in ficha["servicios"]] == ["Sistema de captación", "Sistema de contenido"]
    assert ficha["servicios"][1]["provincias"] == ["Albacete", "Alicante", "Almería", "Murcia", "Valencia"]
    assert "hostelería" in ficha["sectores_descartados"] and ficha["requisitos_a"] == ["SECTOR_OBJETIVO"]
    ids = [p["id"] for p in ficha["plantillas"]]
    assert ids == ["meta_anuncios", "redes_baja_presencia", "generico"]  # decisión del usuario, 2026-12-12
    assert [p.get("propone") for p in ficha["plantillas"]] == ["Sistema de captación", "Sistema de contenido", None]


@pytest.mark.parametrize("cambio, error", [
    ({"servicios": [{"nombre": "X", "provincias": ["Atlantis"]}]}, "provincia desconocida"),
    ({"servicios": [{"nombre": "X", "senales": ["NO_EXISTE"]}]}, "NO_EXISTE"),
    ({"requisitos_a": ["NO_EXISTE"]}, "NO_EXISTE"),
    ({"sectores_objetivo": {"dental": []}}, "sector sin palabras"),
    ({"empleados": {"min": -1}}, "empleados"),
    ({"plantillas": [{"id": "a", "nombre": "A"}, {"id": "a", "nombre": "B"}]}, "repetida"),
    ({"plantillas": [{"id": "ninguna", "nombre": "A"}]}, "no puede ser el id"),
    ({"plantillas": [{"id": "a", "nombre": "A", "servicio": "No existe"}]}, "No existe"),
    ({"plantillas": [{"id": "a", "nombre": "A", "alguna": [["NO_EXISTE"]]}]}, "NO_EXISTE"),
    ({"plantillas": [{"id": "Con espacios", "nombre": "A"}]}, "plantillas.0.id"),
    ({"plantillas": [{"id": "a", "nombre": "A", "grupos": ["Z"]}]}, "grupos no válidos"),
])
def test_ficha_con_errores(cambio, error):
    from radar.errores import ErrorRadar
    from radar.ficha import validar_ficha

    with pytest.raises(ErrorRadar, match=error):
        validar_ficha(cambio, "x", "x.yaml")


def test_panel_filtra_por_servicio_y_muestra_la_oferta(con, lote):
    from fastapi.testclient import TestClient

    from radar.panel.app import crear_app

    c = TestClient(crear_app("t"), base_url="http://127.0.0.1:8765")
    c.get("/?t=t")
    html = c.get(f"/lotes/{lote}?servicio=Captación").text
    assert "dental-sevilla.es" in html and "salon.es" in html and "tienda-murcia.es" not in html
    dental = con.execute("SELECT id FROM empresas WHERE dominio = 'dental-sevilla.es'").fetchone()[0]
    ficha = c.get(f"/empresas/{dental}?lote={lote}").text
    assert "Oferta de entrada" in ficha and "Calculadora" in ficha and "(Sevilla)" not in ficha.split("<h1>")[0]
    assert "Plantilla de Smartlead" in ficha and "captacion_meta" in ficha
    html = c.get(f"/lotes/{lote}?plantilla=captacion_meta&plantilla=ninguna").text
    assert "dental-sevilla.es" in html and "salon.es" in html and "tienda-murcia.es" not in html


# --- Hallazgos de la revisión --------------------------------------------------------------------

def test_codigo_postal_sin_el_cero_y_provincia_con_coletilla():
    assert provincia_de(None, "8001", None) == "Barcelona"  # Excel quitó el cero de 08001
    assert provincia_de(None, "3203", None) == "Alicante"
    assert provincia_de("Murcia (Región de)", None, None) == "Murcia"
    assert provincia_de("Alicante, provincia de", None, None) == "Alicante"


def test_lote_importado_antes_usa_la_provincia_del_extra(con, lote):
    with con:  # como quedaba un lote importado antes de reconocer esas columnas
        con.execute("UPDATE empresas SET provincia = NULL, codigo_postal = NULL, empleados = NULL,"
                    " extra_json = '{\"Provincia\": \"Sevilla\", \"Nº empleados\": \"2\"}' WHERE dominio = 'sin-zona.es'")
    resultados = {r.empresa.fila["dominio"]: r for r in puntuar(con, lote, cargar_ficha("prueba"), "prueba")}
    assert resultados["sin-zona.es"].motivo.startswith("demasiado pequeña: 2 empleados")
    with con:
        con.execute("UPDATE empresas SET extra_json = '{\"Provincia\": \"Sevilla\"}' WHERE dominio = 'sin-zona.es'")
    r = {r.empresa.fila["dominio"]: r for r in puntuar(con, lote, cargar_ficha("prueba"), "prueba")}["sin-zona.es"]
    assert r.grupo == "descartada" and "Sevilla queda fuera de su zona" in r.motivo


def test_sector_guardado_que_ya_no_esta_en_la_ficha_no_cuenta(con, lote, tmp_path):
    (tmp_path / "clientes" / "prueba.yaml").write_text(
        FICHA.replace("  salón de celebraciones: [salón de celebraciones]\n", ""), encoding="utf-8")
    salon = {r.empresa.fila["dominio"]: r for r in puntuar(con, lote, cargar_ficha("prueba"), "prueba")}["salon.es"]
    assert (salon.tipo, salon.sector, salon.grupo) == ("hostelería", "", "C")  # ya no lo rescata (ni lo descarta)


def test_bodega_suelta_no_rescata_un_bar_en_la_ficha_de_mafix():
    ficha = cargar_ficha("mafix")
    html = "<html><head><title>Bodega El Rincón · bar de tapas</title></head></html>"
    assert senal("SECTOR_OBJETIVO", contexto(html, ficha=ficha)).valor is False
    assert senal("SECTOR_DESCARTADO", contexto(html, ficha=ficha)).valor == "hostelería"
