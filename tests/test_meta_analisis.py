"""Análisis de la Biblioteca de anuncios de Meta (meta_metricas.py, senales/meta.py) y búsquedas anotadas
(anuncios_meta.anotar y pendientes). Sin internet: los anuncios se escriben a mano. Empresas inventadas."""

from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient

from radar import anuncios_meta as am
from radar.config import cargar_ficha
from radar.importar import importar_csv
from radar.meta_metricas import AnuncioMeta, analizar, medianas
from radar.panel.app import crear_app
from radar.puntuacion import cargar_empresas, puntuar_empresa
from radar.senales.catalogo import catalogo
from radar.senales.meta import DatosMeta

HOY = date(2026, 12, 9)
CSV = ('"Business","Website"\n"Pisos Sol","pisos-sol-ejemplo.es"\n"Casas Mar","casas-mar-ejemplo.es"\n'
       '"Locales Luna","locales-luna-ejemplo.es"\n')


def lote(con, tmp_path):
    ruta = tmp_path / "meta.csv"
    ruta.write_text(CSV, encoding="utf-8")
    importar_csv(con, ruta, "mafix", "meta")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'meta'").fetchone()[0]
    ids = {f["nombre"]: f["id"] for f in con.execute("SELECT id, nombre FROM empresas")}
    return lote_id, ids


def anuncio(biblioteca_id, estado, inicio, fin=None, alcance=None, texto="Pisos en el centro"):
    return AnuncioMeta(biblioteca_id, estado, inicio, fin, alcance, texto)


def guardar_anuncio(con, empresa_id, biblioteca_id, estado, inicio, fin=None, alcance=None):
    with con:
        con.execute("INSERT INTO anuncios_meta (empresa_id, biblioteca_id, estado, inicio, fin, transparencia_ue,"
                    " alcance_ue, anunciante, texto, visto_en) VALUES (?, ?, ?, ?, ?, 1, ?, 'Pisos Sol', 'x', ?)",
                    (empresa_id, biblioteca_id, estado, inicio, fin, alcance, "2026-12-09T10:00:00+00:00"))


def test_metricas_de_una_empresa_que_anuncia_ahora():
    m = analizar(1, "con_anuncios", HOY, [
        anuncio("1", "activo", date(2026, 12, 1), alcance=1000),
        anuncio("2", "inactivo", date(2026, 10, 1), date(2026, 10, 5), alcance=200, texto="Otro texto"),
        anuncio("3", "inactivo", date(2025, 3, 1), date(2025, 4, 30), alcance=None),
    ], [("España", "25-34", "Mujer", 300), ("España", "25-34", "Hombre", 100), ("España", "35-44", "Mujer", 50),
        ("Murcia, España", "65+", "Desconocido", None)])
    assert (m.activos, m.inactivos, m.total) == (1, 2, 3)
    assert (m.primero, m.ultimo, m.dias_sin_anunciar) == (date(2025, 3, 1), HOY, 0)
    assert (m.anuncios_90d, m.terminados, m.cortos) == (2, 2, 1)
    assert m.duracion_media == (5 + 61) / 2
    assert (m.con_cifras, m.alcance_total, m.alcance_medio) == (2, 1200, 600)
    assert (m.edad_principal, m.pct_mujeres, m.ubicacion_principal, m.creatividades) == ("25-34", 78, "España", 2)
    assert m.lecturas[0] == "Anuncia ahora: 1 anuncio activo."
    assert dict(m.meses)["dic 26"] == 1 and len(m.meses) == 12


def test_metricas_de_quien_lo_dejo_y_de_quien_no_anuncia():
    m = analizar(1, "con_anuncios", HOY, [anuncio(str(i), "inactivo", date(2026, 6, 1 + i), date(2026, 6, 5 + i))
                                         for i in range(4)])
    assert (m.activos, m.dias_sin_anunciar, m.cortos, m.terminados) == (0, 184, 4, 4)
    assert m.lecturas[0].startswith("Anunció y lo dejó: su último anuncio terminó hace 184 días")
    assert any("Campañas cortas" in l for l in m.lecturas)
    assert any("mismo texto" in l for l in m.lecturas)
    aviso = ("Este anuncio lo puso en circulación una cuenta o una página que posteriormente inhabilitamos por no"
             " cumplir nuestras Normas de publicidad.")
    cerrada = analizar(3, "con_anuncios", HOY, [anuncio(str(i), "inactivo", date(2026, 4, 26), date(2026, 4, 27),
                                                       texto=aviso) for i in range(3)])
    assert (cerrada.inhabilitados, cerrada.creatividades) == (3, 0)
    assert any("Meta inhabilitó la cuenta que puso 3" in l for l in cerrada.lecturas)
    assert not any("mismo texto" in l for l in cerrada.lecturas)
    nada = analizar(2, "sin_anuncios", HOY, [], [])
    assert nada.total == 0 and nada.lecturas[0].startswith("No tiene anuncios suyos")


def test_senales_de_meta():
    definiciones = {k: d for k, d in catalogo().items() if d.fase == "meta"}
    assert set(definiciones) == {"META_ANUNCIA_AHORA", "META_LO_DEJO", "META_CAMPANAS_CORTAS", "META_ALCANCE_BAJO"}
    activa = analizar(1, "con_anuncios", HOY, [anuncio("1", "activo", date(2026, 12, 1), alcance=50)], [])
    dejo = analizar(2, "con_anuncios", HOY, [anuncio(str(i), "inactivo", date(2026, 6, 1), date(2026, 6, 3))
                                            for i in range(3)])
    nada = analizar(3, "sin_anuncios", HOY, [], [])
    lote = medianas([activa, dejo, nada])
    valor = lambda m, s: definiciones[s].funcion(DatosMeta(m, lote)).valor  # noqa: E731
    assert (valor(activa, "META_ANUNCIA_AHORA"), valor(dejo, "META_ANUNCIA_AHORA"), valor(nada, "META_ANUNCIA_AHORA")) \
        == (True, False, False)
    assert (valor(activa, "META_LO_DEJO"), valor(dejo, "META_LO_DEJO"), valor(nada, "META_LO_DEJO")) \
        == (False, True, False)
    assert (valor(dejo, "META_CAMPANAS_CORTAS"), valor(activa, "META_CAMPANAS_CORTAS")) == (True, None)
    assert valor(activa, "META_ALCANCE_BAJO") is None  # menos de 10 empresas con anuncios en el lote


def test_busquedas_anotadas_y_pendientes(con, tmp_path):
    lote_id, ids = lote(con, tmp_path)
    assert [e[1] for e in am.pendientes(con, lote_id)] == ["Pisos Sol", "Casas Mar", "Locales Luna"]
    am.anotar(con, ids["Pisos Sol"], "con_anuncios", 2)
    am.anotar(con, ids["Casas Mar"], "sin_anuncios")
    am.anotar(con, ids["Locales Luna"], "error", detalle="se cortó la conexión")
    assert am.pendientes(con, lote_id) == []  # el error es de hace menos de 6 horas
    luego = datetime.now(timezone.utc) + timedelta(hours=7)
    assert [e[1] for e in am.pendientes(con, lote_id, luego)] == ["Locales Luna"]
    am.anotar(con, ids["Locales Luna"], "error")
    am.anotar(con, ids["Locales Luna"], "error")
    fila = con.execute("SELECT * FROM anuncios_meta_busquedas WHERE empresa_id = ?", (ids["Locales Luna"],)).fetchone()
    assert fila["intentos"] == 3 and am.pendientes(con, lote_id, luego) == []  # tras 3 errores ya no se reintenta
    am.anotar(con, ids["Locales Luna"], "sin_anuncios")
    assert con.execute("SELECT intentos FROM anuncios_meta_busquedas WHERE empresa_id = ?",
                       (ids["Locales Luna"],)).fetchone()[0] == 1


def test_las_senales_salen_al_puntuar_y_en_la_ficha(con, tmp_path):
    lote_id, ids = lote(con, tmp_path)
    guardar_anuncio(con, ids["Pisos Sol"], "111", "activo", "2026-11-20", alcance="1.250")
    am.anotar(con, ids["Pisos Sol"], "con_anuncios", 1)
    am.anotar(con, ids["Casas Mar"], "sin_anuncios")
    empresas = {e.fila["nombre"]: e for e in cargar_empresas(con, lote_id)}
    assert empresas["Pisos Sol"].senales["META_ANUNCIA_AHORA"].valor is True
    assert "1 activos de 1 anuncios" in empresas["Pisos Sol"].senales["META_ANUNCIA_AHORA"].evidencia
    assert empresas["Casas Mar"].senales["META_ANUNCIA_AHORA"].valor is False
    assert "META_ANUNCIA_AHORA" not in empresas["Locales Luna"].senales  # aún sin buscar: desconocida
    ficha = cargar_ficha("mafix")
    assert "META_ANUNCIA_AHORA" in puntuar_empresa(empresas["Pisos Sol"], ficha).claves

    panel = TestClient(crear_app("tok"), base_url="http://127.0.0.1:8765")
    panel.get("/?t=tok")
    texto = panel.get(f"/empresas/{ids['Pisos Sol']}?lote={lote_id}").text
    assert "Anuncios en Meta" in texto and "Anuncia ahora: 1 anuncio activo." in texto and "1.250" in texto
    assert "Aún no se ha buscado en la Biblioteca" in panel.get(f"/empresas/{ids['Locales Luna']}?lote={lote_id}").text
