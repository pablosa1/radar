"""Biblioteca de anuncios de Meta (docs/05): URLs, lectura de tarjetas y cifras, y guardado. Sin red."""

from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from radar import anuncios_meta as am

FIXTURES = Path(__file__).parent / "fixtures" / "meta"


def _texto(nombre: str) -> str:
    return (FIXTURES / nombre).read_text(encoding="utf-8")


def test_url_busqueda_todos_los_anuncios_en_espana():
    url = am.url_busqueda("Habitalia Alicante")
    q = parse_qs(urlsplit(url).query)
    assert q["active_status"] == ["all"]
    assert q["country"] == ["ES"]
    assert q["q"] == ["Habitalia Alicante"]
    assert q["sort_data[mode]"] == ["total_impressions"]
    assert am.url_busqueda("X", activos_solo=True).count("active_status=active") == 1


def test_solo_se_visita_la_biblioteca():
    assert am.es_de_biblioteca("https://www.facebook.com/ads/library/?id=1")
    assert not am.es_de_biblioteca("https://www.facebook.com/habitaliaalicante/")
    assert not am.es_de_biblioteca("https://www.facebook.com/login/")


def test_tarjetas_leen_estado_fechas_y_transparencia():
    anuncios = am.tarjetas(_texto("resultados_habitalia.txt"))
    assert [a.biblioteca_id for a in anuncios] == [
        "965278095966800", "1298831301632051", "1288608246063936", "1111111111111111"]
    primero = anuncios[0]
    assert primero.estado == "inactivo"
    assert primero.inicio == date(2026, 3, 31) and primero.fin == date(2026, 4, 25)
    assert not primero.transparencia_ue
    assert anuncios[2].transparencia_ue
    activo = anuncios[3]
    assert activo.estado == "activo" and activo.inicio == date(2026, 5, 16) and activo.fin is None


def test_detalle_saca_el_alcance_de_la_ue():
    d = am.detalle(_texto("detalle_transparencia.txt"))
    assert d.alcance_ue == "23.550"
    assert d.impresiones_ue is None


def test_valor_entero_solo_para_cifras_exactas():
    assert am.valor_entero("23.550") == 23550
    assert am.valor_entero("1 mil - 5 mil") is None
    assert am.valor_entero(None) is None


def test_guardar_no_duplica_y_actualiza(con):
    con.execute("INSERT INTO empresas (id, nombre, estado_perfil, creado_en) VALUES (1, 'Habitalia', 'ok', '2026-12-09')")
    anuncios = am.tarjetas(_texto("resultados_habitalia.txt"))
    cifras = {"1288608246063936": am.detalle(_texto("detalle_transparencia.txt"))}
    nuevos, ya = am.guardar(con, 1, anuncios, cifras, "2026-12-09T10:00:00")
    assert (nuevos, ya) == (4, 0)
    nuevos, ya = am.guardar(con, 1, anuncios, {}, "2026-12-09T11:00:00")
    assert (nuevos, ya) == (0, 4)
    total = con.execute("SELECT COUNT(*) FROM anuncios_meta").fetchone()[0]
    assert total == 4
    alcance = con.execute("SELECT alcance_ue FROM anuncios_meta WHERE biblioteca_id = '1288608246063936'"
                          ).fetchone()[0]
    assert alcance == "23.550"  # una segunda pasada sin cifras no borra las que ya había


def test_fechas_con_punto_en_el_mes_como_sale_en_vivo():
    # En la página real el mes llega abreviado con punto («6 may. 2026»).
    assert am.fechas("6 may. 2026 - 19 may. 2026") == [date(2026, 5, 6), date(2026, 5, 19)]


def test_valor_entero_acepta_espacio_como_separador_de_miles():
    # La sección de Meta muestra «23 550» con espacio (a veces un espacio fino).
    assert am.valor_entero("23 550") == 23550
    assert am.valor_entero("23\u00a0550") == 23550


def test_anunciante_de_cada_tarjeta():
    anuncios = am.tarjetas(_texto("resultados_habitalia.txt"))
    assert anuncios[0].anunciante == "Habitalia Alicante. Servicios inmobiliarios"


def test_solo_los_anuncios_de_la_empresa():
    texto = """Activo
Identificador de la biblioteca: 2506883786501798
En circulación desde el 22 oct 2026
Transparencia de la UE
Ver detalles del anuncio
RealAdvisor
Publicidad
Inactivo
Identificador de la biblioteca: 1302678235294577
26 abr 2026 - 26 abr 2026
Ver detalles del anuncio
Esteban Garcia API
Publicidad
"""
    anuncios = am.tarjetas(texto)
    propios = [a.biblioteca_id for a in anuncios if am.es_de_empresa(a.anunciante, "Esteban García Inmobiliaria")]
    assert propios == ["1302678235294577"]
    assert anuncios[0].estado == "activo" and anuncios[0].inicio == date(2026, 10, 22)


def test_nombre_de_empresa_con_palabras_genericas():
    assert am.es_de_empresa("Habitalia Alicante. Servicios inmobiliarios", "Habitalia Alicante")
    assert not am.es_de_empresa("Habitalia Valencia", "Habitalia Alicante")
    # El nombre de la empresa tiene que ser buena parte del anunciante: una palabra suelta no basta.
    assert not am.es_de_empresa("Gesmontes I Soluciones Para Propietarios de Fincas", "Propietarios")
    assert not am.es_de_empresa("Antal Leyva - Tatuador", "LEYVA")
    assert not am.es_de_empresa("Los martes no hay Luna", "Inmobiliaria Luna")
    assert am.es_de_empresa("fotocasa.es con Inmotasa", "Inmotasa")
    assert am.es_de_empresa("Medimar Homes - Almeria Real Estate", "INMOBILIARIA MEDIMAR")
    assert am.es_de_empresa("Inmobilix 2.0", "Inmobilix")


def test_segmentos_por_ubicacion_edad_y_sexo():
    filas = am.segmentos(_texto("segmentos_habitalia.txt"))
    assert len(filas) == 11
    assert (filas[0].ubicacion, filas[0].rango_edad, filas[0].sexo, filas[0].alcance) == ("España", "65+", "Hombre", 23)
    assert filas[6].sexo == "Desconocido" and filas[6].alcance == 1
    assert sum(f.alcance for f in filas) == 276  # el total que muestra Meta es 279 (redondeos)


def test_detalle_incluye_los_segmentos():
    d = am.detalle(_texto("segmentos_habitalia.txt"))
    assert d.alcance_ue == "279" and len(d.segmentos) == 11


def test_palabras_de_busqueda_usan_la_web_si_el_nombre_falla():
    assert am.palabras_de_busqueda("Esteban García Inmobiliaria", "www.estebagarcia.es") == [
        "Esteban García Inmobiliaria", "estebagarcia"]
    assert am.palabras_de_busqueda("Habitalia Alicante", None) == ["Habitalia Alicante"]


def test_texto_del_anuncio_sale_de_su_tarjeta():
    anuncios = am.tarjetas(_texto("resultados_habitalia.txt"))
    assert anuncios[0].texto == "Tengo 10 compradores listos para comprar"
    assert anuncios[2].texto == "Compradores reales en Alicante hasta 500.000€\nFB.ME" or \
        anuncios[2].texto.startswith("Compradores reales en Alicante hasta 500.000€")


def _empresas_buscadas(con):
    for i, nombre in ((1, "Habitalia"), (2, "Casas Sur"), (3, "Pisos Norte")):
        con.execute("INSERT INTO empresas (id, nombre, estado_perfil, creado_en) VALUES (?, ?, 'ok', '2026-12-10')",
                    (i, nombre))
    am.anotar(con, 1, "con_anuncios", 4)
    am.anotar(con, 2, "sin_anuncios")
    am.anotar(con, 3, "sin_anuncios")


class _Contexto:
    """Navegador simulado: no sale a internet; la página la contesta buscar_propios (también simulada)."""

    async def new_page(self):
        class Pagina:
            async def close(self):
                pass
        return Pagina()


def test_si_ni_el_testigo_sale_con_anuncios_es_un_bloqueo(con, monkeypatch):
    """2026-12-10: Facebook contestaba «ningún anuncio» a todo. El testigo (la que más anuncia) lo distingue."""
    import asyncio

    import pytest

    _empresas_buscadas(con)
    assert am.testigo(con) == (1, "Habitalia", None)
    buscadas = []

    async def sin_resultados(_pagina, nombre, _claves, _avisar):
        buscadas.append(nombre)
        return [], []
    monkeypatch.setattr(am, "buscar_propios", sin_resultados)
    with pytest.raises(am.Bloqueo):
        asyncio.run(am.comprobar_testigo(con, _Contexto(), [2, 3], avisar=lambda _t: None))
    assert buscadas == ["Habitalia"]
    quedan = {f[0] for f in con.execute("SELECT empresa_id FROM anuncios_meta_busquedas")}
    assert quedan == {1}  # las de la racha vuelven a la cola; la que anuncia no se toca


def test_si_el_testigo_sale_con_anuncios_la_racha_es_real(con, monkeypatch):
    import asyncio

    _empresas_buscadas(con)

    async def con_resultados(_pagina, _nombre, _claves, _avisar):
        return [object()], [object()]
    monkeypatch.setattr(am, "buscar_propios", con_resultados)
    asyncio.run(am.comprobar_testigo(con, _Contexto(), [2, 3], avisar=lambda _t: None))
    assert con.execute("SELECT COUNT(*) FROM anuncios_meta_busquedas").fetchone()[0] == 3


def test_sin_testigo_no_se_comprueba(con):
    import asyncio

    asyncio.run(am.comprobar_testigo(con, None, [2], avisar=lambda _t: None))  # sin empresas que anuncien: nada
