import json

import pytest

from radar.csv_entrada import leer_csv
from radar.errores import ErrorRadar
from radar.exclusion import anadir
from radar.importar import importar_csv

from conftest import FIXTURES

EJEMPLO = FIXTURES / "empresas_ejemplo.csv"


def test_lee_cp1252_con_punto_y_coma():
    lectura = leer_csv(EJEMPLO)
    assert lectura.separador == ";"
    assert lectura.codificacion == "cp1252"
    assert len(lectura.filas) == 10  # la fila ";;;;;" del final se ignora
    assert lectura.filas[2]["Nombre"] == "Café Ñandú"


def test_lee_utf8_con_bom_y_comas(tmp_path):
    ruta = tmp_path / "e.csv"
    ruta.write_text("web,nombre\nbar.es,Bar Ñu\n", encoding="utf-8-sig")
    lectura = leer_csv(ruta)
    assert lectura.separador == ","
    assert lectura.codificacion == "utf-8-sig"
    assert lectura.filas == [{"web": "bar.es", "nombre": "Bar Ñu"}]


def test_importa_el_ejemplo(con):
    anadir(con, "dominio", "cerveceria-ejemplo.es", "pidió baja", "manual")
    r = importar_csv(con, EJEMPLO, "mafix", "prueba-01")

    assert r.filas == 10
    assert r.empresas_nuevas == 5
    assert r.empresas_reutilizadas == 0
    assert r.duplicadas_en_archivo == 2
    assert r.sin_web == 3
    assert r.motivos_sin_web == {"sin web": 1, "red social o directorio (instagram.com)": 1, "web inválida": 1}
    assert r.excluidas == 1

    dominios = {f[0] for f in con.execute("SELECT dominio FROM empresas WHERE dominio IS NOT NULL")}
    assert dominios == {"bar-ejemplo.es", "cafe-nandu.es", "asador-ejemplo.com",
                        "pizzeria-ejemplo.es", "cerveceria-ejemplo.es"}
    assert con.execute("SELECT COUNT(*) FROM lote_empresas").fetchone()[0] == 8
    assert con.execute("SELECT COUNT(*) FROM empresas WHERE estado_perfil = 'sin_web'").fetchone()[0] == 3


def test_guarda_columnas_reconocidas_y_extra(con):
    importar_csv(con, EJEMPLO, "mafix", "prueba-01")
    bar = con.execute("SELECT * FROM empresas WHERE dominio = 'bar-ejemplo.es'").fetchone()
    assert bar["nombre"] == "Bar Ejemplo"  # la primera aparición manda
    assert bar["municipio"] == "Murcia"
    assert bar["telefono"] == "968000001"  # columna "Teléfono" con tilde
    assert json.loads(bar["extra_json"]) == {"Notas": "terraza"}
    fila = con.execute("SELECT fila_original_json FROM lote_empresas WHERE empresa_id = ?", (bar["id"],)).fetchone()
    assert json.loads(fila[0])["Web"] == "https://www.bar-ejemplo.es/carta?x=1"


def test_reimportar_no_duplica(con):
    importar_csv(con, EJEMPLO, "mafix", "prueba-01")
    r = importar_csv(con, EJEMPLO, "mafix", "prueba-01")
    assert r.empresas_nuevas == 0
    assert r.sin_web == 0
    assert r.ya_en_lote == 8  # 5 con web + 3 sin web
    assert con.execute("SELECT COUNT(*) FROM empresas").fetchone()[0] == 8
    assert con.execute("SELECT COUNT(*) FROM lote_empresas").fetchone()[0] == 8


def test_otro_lote_reutiliza_empresas(con):
    importar_csv(con, EJEMPLO, "mafix", "prueba-01")
    r = importar_csv(con, EJEMPLO, "mafix", "prueba-02")
    assert r.empresas_nuevas == 0
    assert r.empresas_reutilizadas == 5
    assert con.execute("SELECT COUNT(*) FROM empresas WHERE dominio IS NOT NULL").fetchone()[0] == 5


def test_reutilizar_rellena_solo_huecos(con, tmp_path):
    a = tmp_path / "a.csv"
    a.write_text("web;nombre;municipio\nbar.es;Bar Uno;\n", encoding="utf-8")
    b = tmp_path / "b.csv"
    b.write_text("web;nombre;municipio\nbar.es;Otro Nombre;Lorca\n", encoding="utf-8")
    importar_csv(con, a, "mafix", "l1")
    importar_csv(con, b, "mafix", "l2")
    bar = con.execute("SELECT nombre, municipio FROM empresas WHERE dominio = 'bar.es'").fetchone()
    assert (bar["nombre"], bar["municipio"]) == ("Bar Uno", "Lorca")


def test_sin_columna_web_da_error_claro(con, tmp_path):
    ruta = tmp_path / "e.csv"
    ruta.write_text("nombre;municipio\nBar;Murcia\n", encoding="utf-8")
    with pytest.raises(ErrorRadar, match="columna 'web'"):
        importar_csv(con, ruta, "mafix", "l1")
    assert con.execute("SELECT COUNT(*) FROM lotes").fetchone()[0] == 0


def test_lote_de_otro_cliente_da_error(con):
    importar_csv(con, EJEMPLO, "mafix", "prueba-01")
    with pytest.raises(ErrorRadar, match="es del cliente 'mafix'"):
        importar_csv(con, EJEMPLO, "otro", "prueba-01")


def test_una_sola_columna_no_tiene_separador(tmp_path):
    ruta = tmp_path / "e.csv"
    ruta.write_text("web\nbar.es\nhttp://otro.es/\n", encoding="utf-8")
    lectura = leer_csv(ruta)
    assert lectura.separador == ""
    assert [f["web"] for f in lectura.filas] == ["bar.es", "http://otro.es/"]


def test_columnas_repetidas_dan_error(tmp_path):
    ruta = tmp_path / "e.csv"
    ruta.write_text("web;notas;notas\nbar.es;a;b\n", encoding="utf-8")
    with pytest.raises(ErrorRadar, match="repetidas en la cabecera: notas"):
        leer_csv(ruta)


def test_valores_de_mas_no_se_pierden(tmp_path):
    ruta = tmp_path / "e.csv"
    ruta.write_text("web;nombre\nbar.es;Bar;sobra;\n", encoding="utf-8")
    assert leer_csv(ruta).filas == [{"web": "bar.es", "nombre": "Bar", "columna_3": "sobra"}]


def test_mismo_dominio_unicode_y_punycode_es_una_empresa(con, tmp_path):
    ruta = tmp_path / "e.csv"
    ruta.write_text("web\ncañabar.es\nhttps://xn--caabar-xwa.es/\n", encoding="utf-8")
    r = importar_csv(con, ruta, "mafix", "l1")
    assert (r.empresas_nuevas, r.duplicadas_en_archivo) == (1, 1)


def test_archivo_inexistente(con, tmp_path):
    with pytest.raises(ErrorRadar, match="No existe"):
        importar_csv(con, tmp_path / "no.csv", "mafix", "l1")
