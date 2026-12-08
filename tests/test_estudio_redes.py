"""Estudio de redes (docs/02, apartado "Estudio de redes"): señales, formulario, cola, puntuación, exportación,
comando y panel. Sin internet: Radar nunca abre las redes ni Google, solo prepara los enlaces."""

from datetime import date, timedelta

import pytest
from test_fase6 import leer_csv, lote  # noqa: F401  (fixture con 12 empresas de prueba)
from test_panel import cliente  # noqa: F401
from typer.testing import CliRunner

from radar.cli import app
from radar.config import cargar_ficha
from radar.errores import ErrorRadar
from radar.estudio_redes import busqueda, cola, estudio_de, guardar, leer_formulario
from radar.exportar import exportar
from radar.puntuacion import cargar_empresas, puntuar_empresa
from radar.senales.catalogo import Observacion, catalogo
from radar.senales.ejecucion import guardar_observacion
from radar.senales.estudio import EstudioRedes, RevisionRed, resumen

HOY = date(2026, 12, 6)
IDS = ["SIN_REDES", "REDES_ABANDONADAS", "POCA_ACTIVIDAD_REDES", "SIN_REELS", "CONTENIDO_POBRE", "SEGUIDORES_INSTAGRAM"]
runner = CliRunner()


def calcular(*revisiones: RevisionRed) -> dict[str, Observacion]:
    estudio = EstudioRedes({r.red: r for r in revisiones})
    return {k: catalogo()[k].funcion(estudio) for k in IDS}


def ig(**datos) -> RevisionRed:
    base = dict(red="instagram", tiene_perfil=True, perfil_url="https://www.instagram.com/clinicaejemplo/",
                revisada_en=HOY)
    return RevisionRed(**(base | datos))


def _id(con, dominio):
    return con.execute("SELECT id FROM empresas WHERE dominio = ?", (dominio,)).fetchone()[0]


# --- Señales ---------------------------------------------------------------------------------------

def test_las_senales_del_estudio_no_las_calcula_radar_senales():
    assert {k for k, d in catalogo().items() if d.fase == "estudio"} == set(IDS)
    assert all(o.valor is None and o.evidencia for o in calcular().values())  # sin revisar: desconocido


def test_instagram_parado_desde_junio():
    s = calcular(ig(ultima_publicacion=date(2026, 6, 12), publicaciones_90d=0, videos_90d=0, seguidores=1240,
                    calidad="pobre", nota="solo promociones"))
    assert s["REDES_ABANDONADAS"].valor is True
    assert s["REDES_ABANDONADAS"].evidencia == ("Instagram @clinicaejemplo: última publicación el 12 de junio de 2026"
                                                " (revisado a mano el 2026-12-06)")
    assert s["REDES_ABANDONADAS"].url_origen == "https://www.instagram.com/clinicaejemplo/"
    assert s["SIN_REDES"].valor is False
    assert s["POCA_ACTIVIDAD_REDES"].valor is True and "0 publicaciones en 90 días" in s["POCA_ACTIVIDAD_REDES"].evidencia
    assert s["SIN_REELS"].valor is True
    assert s["CONTENIDO_POBRE"].valor is True and "solo promociones" in s["CONTENIDO_POBRE"].evidencia
    assert s["SEGUIDORES_INSTAGRAM"].valor == 1240 and "1.240 seguidores" in s["SEGUIDORES_INSTAGRAM"].evidencia
    assert all(o.confianza == "alta" for o in s.values())


def test_cuenta_activa_no_da_senales():
    s = calcular(ig(ultima_publicacion=date(2026, 12, 1), publicaciones_90d=14, videos_90d=5, calidad="buena"))
    assert [k for k, o in s.items() if o.valor is True] == []
    assert s["SEGUIDORES_INSTAGRAM"].valor is None  # no se anotaron


def test_sin_perfil_en_ninguna_red():
    s = calcular(RevisionRed("instagram", False, revisada_en=HOY), RevisionRed("facebook", False, revisada_en=HOY))
    assert s["SIN_REDES"].valor is True and "sin perfil en Instagram, Facebook" in s["SIN_REDES"].evidencia
    assert all(s[k].valor is False for k in ("REDES_ABANDONADAS", "POCA_ACTIVIDAD_REDES", "SIN_REELS", "CONTENIDO_POBRE"))
    assert s["SEGUIDORES_INSTAGRAM"].valor == 0


def test_manda_la_red_mas_activa():
    facebook = RevisionRed("facebook", True, "https://www.facebook.com/clinica", date(2026, 11, 20), 8, 2,
                           calidad="mejorable", revisada_en=HOY)
    s = calcular(ig(ultima_publicacion=date(2025, 1, 3), publicaciones_90d=0, videos_90d=0, calidad="pobre"), facebook)
    assert s["REDES_ABANDONADAS"].valor is False and "Facebook clinica" in s["REDES_ABANDONADAS"].evidencia
    assert s["POCA_ACTIVIDAD_REDES"].valor is False  # 8 en Facebook
    assert s["SIN_REELS"].valor is False
    assert s["CONTENIDO_POBRE"].valor is False  # Facebook es mejorable


def test_sin_fecha_ni_cifras_es_desconocido():
    s = calcular(ig())
    assert s["SIN_REDES"].valor is False
    assert all(s[k].valor is None for k in ("REDES_ABANDONADAS", "POCA_ACTIVIDAD_REDES", "SIN_REELS", "CONTENIDO_POBRE"))
    assert calcular(ig(publicaciones_90d=0))["REDES_ABANDONADAS"].valor is True  # nada en 90 días, sin fecha
    assert calcular(ig(publicaciones_90d=3))["REDES_ABANDONADAS"].valor is False


def test_resumen_para_el_email():
    texto = resumen(EstudioRedes({"instagram": ig(ultima_publicacion=date(2026, 6, 12), publicaciones_90d=0,
                                                  videos_90d=0, seguidores=1240, calidad="pobre")}))
    assert texto == ("Instagram @clinicaejemplo: última publicación el 12 de junio de 2026 · ninguna publicación y"
                     " ningún reel en 90 días · 1.240 seguidores · contenido pobre")
    assert resumen(EstudioRedes({"instagram": RevisionRed("instagram", False)})) == "sin perfil en Instagram"
    assert resumen(EstudioRedes()) == ""


# --- Formulario ------------------------------------------------------------------------------------

def test_formulario_valido():
    revisiones = leer_formulario({
        "instagram_perfil": "si", "instagram_url": "@clinicaejemplo", "instagram_ultima": "12/06/2026",
        "instagram_publicaciones": "0", "instagram_videos": "", "instagram_seguidores": "12,5 mil",
        "instagram_calidad": "pobre", "instagram_nota": "  solo   promociones ",
        "facebook_perfil": "no", "facebook_url": "lo que sea", "tiktok_perfil": "",
    }, hoy=HOY)
    assert [r.red for r in revisiones] == ["instagram", "facebook"]  # TikTok sin revisar
    r = revisiones[0]
    assert (r.perfil_url, r.ultima_publicacion, r.publicaciones_90d, r.videos_90d, r.seguidores, r.nota) == (
        "https://www.instagram.com/clinicaejemplo/", date(2026, 6, 12), 0, None, 12500, "solo promociones")
    assert revisiones[1].tiene_perfil is False and revisiones[1].perfil_url is None


@pytest.mark.parametrize("texto, esperado", [
    ("https://www.instagram.com/clinica/?igsh=abc123", "https://www.instagram.com/clinica/"),
    ("instagram.com/clinica", "https://instagram.com/clinica"),
    ("HTTP://WWW.Instagram.com/Clinica/", "https://www.instagram.com/Clinica/"),
])
def test_enlace_de_instagram(texto, esperado):
    r = leer_formulario({"instagram_perfil": "si", "instagram_url": texto}, hoy=HOY)[0]
    assert r.perfil_url == esperado


def test_facebook_conserva_el_id_de_profile_php():
    r = leer_formulario({"instagram_perfil": "no", "facebook_perfil": "si",
                         "facebook_url": "https://www.facebook.com/profile.php?id=1000"}, hoy=HOY)[1]
    assert r.perfil_url == "https://www.facebook.com/profile.php?id=1000"
    assert RevisionRed("facebook", True, r.perfil_url).cuenta() == "Facebook"  # nada de "profile.php?id=" en el email
    assert RevisionRed("tiktok", True, "https://www.tiktok.com/@clinica").cuenta() == "TikTok @clinica"


@pytest.mark.parametrize("campos, error", [
    ({}, "Indica si tiene Instagram"),
    ({"instagram_perfil": "si"}, "pega el enlace"),
    ({"instagram_perfil": "si", "instagram_url": "https://evil.example/clinica"}, "tiene que ser de instagram.com"),
    ({"instagram_perfil": "si", "instagram_url": "javascript:alert(1)"}, "tiene que ser de instagram.com"),
    ({"instagram_perfil": "si", "instagram_url": "https://instagram.com.evil.example/x"}, "tiene que ser de instagram"),
    ({"instagram_perfil": "si", "instagram_url": "@x", "instagram_seguidores": "muchos"}, "escribe un número"),
    ({"instagram_perfil": "si", "instagram_url": "@x", "instagram_seguidores": "-5"}, "escribe un número"),
    ({"instagram_perfil": "si", "instagram_url": "@x", "instagram_ultima": "2027-01-01"}, "no puede ser futura"),
    ({"instagram_perfil": "si", "instagram_url": "@x", "instagram_ultima": "31/02/2026"}, "fecha no válida"),
    ({"instagram_perfil": "si", "instagram_url": "@x", "instagram_publicaciones": "2", "instagram_videos": "5"},
     "más reels"),
    ({"instagram_perfil": "si", "instagram_url": "@x", "instagram_ultima": "2026-06-12",
      "instagram_publicaciones": "3"}, "más de 90 días"),
    ({"instagram_perfil": "si", "instagram_url": "@x", "instagram_calidad": "regular"}, "la calidad tiene que ser"),
    ({"instagram_perfil": "quizá"}, "indica si tiene perfil"),
    ({"instagram_perfil": "si", "instagram_url": "https://www.instagram.com/p/ABC123/"}, "no es un perfil"),
    ({"instagram_perfil": "si", "instagram_url": "https://www.instagram.com/reel/ABC123/"}, "no es un perfil"),
])
def test_formulario_con_errores(campos, error):
    with pytest.raises(ErrorRadar, match=error):
        leer_formulario(campos, hoy=HOY)


# --- Guardar, puntuar, cola y exportar -------------------------------------------------------------

def test_guardar_calcula_las_senales_y_conserva_el_historial(con, lote):  # noqa: F811
    c = _id(con, "c.es")
    revisiones = leer_formulario({"instagram_perfil": "si", "instagram_url": "@cclinica",
                                  "instagram_ultima": "2026-05-01", "instagram_publicaciones": "0",
                                  "instagram_videos": "0", "instagram_calidad": "pobre"})
    guardar(con, c, revisiones)
    actuales = {f["senal"]: f for f in con.execute("SELECT * FROM senales_actuales WHERE empresa_id = ?", (c,))}
    assert actuales["REDES_ABANDONADAS"]["valor_json"] == "true"
    assert actuales["REDES_ABANDONADAS"]["url_origen"] == "https://www.instagram.com/cclinica/"
    assert actuales["SIN_REDES"]["valor_json"] == "false"
    antes = con.execute("SELECT COUNT(*) FROM observaciones WHERE empresa_id = ?", (c,)).fetchone()[0]
    guardar(con, c, revisiones)  # lo mismo otra vez: no se repiten observaciones
    assert con.execute("SELECT COUNT(*) FROM observaciones WHERE empresa_id = ?", (c,)).fetchone()[0] == antes
    assert con.execute("SELECT COUNT(*) FROM redes_revisadas WHERE empresa_id = ?", (c,)).fetchone()[0] == 2
    assert estudio_de(con, c).redes["instagram"].calidad == "pobre"
    with pytest.raises(ErrorRadar, match="No existe"):
        guardar(con, 999, revisiones)


def test_redes_abandonadas_como_senal_clave_sube_de_grupo(con, lote, tmp_path):  # noqa: F811
    ficha = (tmp_path / "clientes" / "prueba.yaml")
    ficha.write_text(ficha.read_text(encoding="utf-8").replace(
        "senales_clave: [RUNNING_META_ADS, HIRING_ROLE, 'revision_manual:redes_abandonadas']",
        "senales_clave: [RUNNING_META_ADS, HIRING_ROLE, REDES_ABANDONADAS]"), encoding="utf-8")
    c = _id(con, "c.es")

    def grupo():
        return puntuar_empresa(cargar_empresas(con, lote, [c])[0], cargar_ficha("prueba"))

    assert grupo().grupo == "C"
    guardar(con, c, leer_formulario({"instagram_perfil": "si", "instagram_url": "@c",
                                     "instagram_ultima": "2026-01-10"}))
    r = grupo()
    assert r.grupo == "A" and "Redes abandonadas" in r.motivo
    assert r.senal_principal.evidencia.startswith("Instagram @c: última publicación el 10 de enero de 2026")


def test_el_instagram_revisado_manda_sobre_los_enlaces_de_la_web(con, lote):  # noqa: F811
    b = _id(con, "b.es")  # su web no enlaza Instagram: SIN_INSTAGRAM pesa 3 en la ficha de prueba
    assert "encaje 5" in puntuar_empresa(cargar_empresas(con, lote, [b])[0], cargar_ficha("prueba")).motivo
    guardar(con, b, leer_formulario({"instagram_perfil": "si", "instagram_url": "@bclinica"}))
    e = cargar_empresas(con, lote, [b])[0]
    assert e.senales["SIN_INSTAGRAM"].valor is False and "@bclinica" in e.senales["SIN_INSTAGRAM"].evidencia
    assert "encaje 2" in puntuar_empresa(e, cargar_ficha("prueba")).motivo


def test_cola_solo_con_las_que_pueden_salir_y_en_orden(con, lote):  # noqa: F811
    ficha = cargar_ficha("prueba")
    elementos = cola(con, lote, ficha)
    # Descartadas fuera; d.es tampoco (solo el genérico y nadie que decida), ni f.es y g.es (ningún email posible).
    # Por grupo (potencial) y encaje: k.es, con su email por verificar, también.
    assert [x.dominio for x in elementos] == ["a.es", "e.es", "k.es", "l.es", "b.es", "c.es"]
    assert {x.estado for x in elementos} == {"pendiente"}
    guardar(con, _id(con, "a.es"), leer_formulario({"instagram_perfil": "no"}))
    elementos = cola(con, lote, ficha)
    assert [x.dominio for x in elementos][-1] == "a.es" and elementos[-1].estado == "revisada"
    assert elementos[-1].resumen == "sin perfil en Instagram"
    caducada = cola(con, lote, ficha, hoy=date.today() + timedelta(days=61))
    assert caducada[0].dominio == "a.es" and caducada[0].estado == "caducada"


def test_enlaces_de_la_web_o_busqueda_preparada(con, lote):  # noqa: F811
    a = _id(con, "a.es")
    with con:
        guardar_observacion(con, a, "REDES_ENLAZADAS", Observacion(
            [{"red": "instagram", "usuario": "aclinica"}, {"red": "linkedin", "usuario": "company/a"}],
            "instagram aclinica", "https://a.es/", "alta"), False)
    x = next(x for x in cola(con, lote, cargar_ficha("prueba")) if x.dominio == "a.es")
    enlaces = {e.red: e for e in x.enlaces}
    assert list(enlaces) == ["instagram", "facebook", "tiktok"]
    assert (enlaces["instagram"].url, enlaces["instagram"].origen) == ("https://www.instagram.com/aclinica/", "web")
    assert enlaces["facebook"].origen == "búsqueda"
    assert enlaces["facebook"].url == busqueda("facebook", "Empresa a.es", "Murcia")
    assert enlaces["facebook"].url.startswith("https://www.google.com/search?q=site%3Afacebook.com+%22Empresa+a.es%22")


def test_smartlead_lleva_lo_que_vio_la_persona(con, lote, tmp_path):  # noqa: F811
    guardar(con, _id(con, "a.es"), leer_formulario({
        "instagram_perfil": "si", "instagram_url": "@aclinica", "instagram_ultima": "2026-06-12",
        "instagram_publicaciones": "0", "instagram_videos": "0", "instagram_seguidores": "1.240"}))
    exportar(con, lote, "l1", cargar_ficha("prueba"), "prueba")
    filas = {f["email"]: f for f in leer_csv(tmp_path / "exportaciones" / "l1" / "smartlead.csv")}
    assert filas["ana@a.es"]["redes"] == ("Instagram @aclinica: última publicación el 12 de junio de 2026 ·"
                                          " ninguna publicación y ningún reel en 90 días · 1.240 seguidores")
    assert filas["bea@b.es"]["redes"] == ""  # sin revisar
    completo = leer_csv(tmp_path / "exportaciones" / "l1" / "completo.csv", ";")
    assert "Redes abandonadas" in completo[0]


def test_comando_redes(con, lote):  # noqa: F811
    resultado = runner.invoke(app, ["redes", "--lote", "l1"])
    assert resultado.exit_code == 0, resultado.output
    assert "6 empresas pueden salir en una campaña → 6 por revisar" in resultado.output
    assert "Instagram (buscar): https://www.google.com/search?q=site%3Ainstagram.com" in resultado.output
    assert "Radar no visita las redes ni busca en Google" in resultado.output
    assert runner.invoke(app, ["redes", "--lote", "no-existe"]).exit_code != 0


# --- Panel -----------------------------------------------------------------------------------------

def test_panel_cola_y_formulario(cliente, con, lote):  # noqa: F811
    assert 'href="/redes"' in cliente.get("/").text
    assert f'href="/lotes/{lote}/redes"' in cliente.get("/redes").text
    html = cliente.get(f"/lotes/{lote}/redes").text
    assert "6</strong> por revisar" in html and "Empezar por la primera" in html
    assert 'target="_blank" rel="noopener noreferrer"' in html and "(buscar)" in html
    a = _id(con, "a.es")
    html = cliente.get(f"/lotes/{lote}/redes/{a}").text
    assert "empresa 1 de 6 por revisar" in html and 'name="instagram_perfil"' in html
    assert cliente.get(f"/lotes/{lote}/redes/999").status_code == 404


def test_panel_guardar_pasa_a_la_siguiente(cliente, con, lote):  # noqa: F811
    a, l = _id(con, "a.es"), _id(con, "e.es")  # la siguiente en la cola
    r = cliente.post(f"/lotes/{lote}/redes/{a}", data={
        "instagram_perfil": "si", "instagram_url": "@aclinica", "instagram_ultima": "2026-06-12",
        "instagram_publicaciones": "0", "instagram_videos": "0", "instagram_calidad": "pobre"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(f"/lotes/{lote}/redes/{l}?aviso=")
    html = cliente.get(r.headers["location"]).text
    assert "Guardado el estudio de Empresa a.es" in html and "Siguiente: Empresa e.es" in html
    html = cliente.get(f"/lotes/{lote}/redes/{a}").text  # vuelve relleno
    assert 'value="https://www.instagram.com/aclinica/"' in html and 'value="2026-06-12"' in html
    assert "Redes abandonadas" in html
    ficha = cliente.get(f"/empresas/{a}?lote={lote}").text
    assert "Estudio de redes de esta empresa" in ficha and "@aclinica" in ficha


def test_panel_error_conserva_lo_escrito(cliente, con, lote):  # noqa: F811
    a = _id(con, "a.es")
    r = cliente.post(f"/lotes/{lote}/redes/{a}", data={
        "instagram_perfil": "si", "instagram_url": "https://evil.example/x", "instagram_nota": "nota escrita"})
    assert r.status_code == 400 and "tiene que ser de instagram.com" in r.text
    assert 'value="nota escrita"' in r.text
    assert con.execute("SELECT COUNT(*) FROM redes_revisadas").fetchone()[0] == 0
    r = cliente.post(f"/lotes/{lote}/redes/{a}", data={"instagram_perfil": "no"},
                     headers={"origin": "http://evil.example"})
    assert r.status_code == 403


def test_la_ficha_de_mafix_usa_el_estudio_de_redes():
    ficha = cargar_ficha("mafix")
    assert {"REDES_ABANDONADAS", "SIN_REDES", "CONTENIDO_POBRE"} <= set(ficha["senales_clave"])
    assert ficha["pesos"]["SIN_REELS"] > 0 and ficha["pesos"]["POCA_ACTIVIDAD_REDES"] > 0
    assert not any(s.startswith("revision_manual:redes") for s in ficha["senales_clave"])
