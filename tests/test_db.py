from radar.db import conectar, migraciones_disponibles, version_esquema

TABLAS = {"lotes", "empresas", "lote_empresas", "paginas", "observaciones", "personas", "emails",
          "creditos", "exclusiones", "puntuaciones", "revisiones_manuales", "exportaciones", "ejecuciones"}


def test_crea_esquema_completo(con):
    tablas = {f[0] for f in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert TABLAS <= tablas
    vistas = {f[0] for f in con.execute("SELECT name FROM sqlite_master WHERE type = 'view'")}
    assert "senales_actuales" in vistas
    assert version_esquema(con) == migraciones_disponibles()[-1][0]


def test_reabrir_no_reaplica_migraciones(carpeta_datos):
    ruta = carpeta_datos / "radar.db"
    conectar(ruta).close()
    con = conectar(ruta)  # no debe fallar por "table already exists"
    assert version_esquema(con) == migraciones_disponibles()[-1][0]
    con.close()


def test_claves_ajenas_activas(con):
    assert con.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_senales_actuales_toma_la_ultima(con):
    con.execute("INSERT INTO empresas (id, dominio, creado_en) VALUES (1, 'a.es', '2026-01-01')")
    con.execute("INSERT INTO observaciones (empresa_id, senal, valor_json, observada_en)"
                " VALUES (1, 'SIN_VIDEO', 'true', '2026-01-01T00:00:00')")
    con.execute("INSERT INTO observaciones (empresa_id, senal, valor_json, observada_en)"
                " VALUES (1, 'SIN_VIDEO', 'false', '2026-02-01T00:00:00')")
    filas = con.execute("SELECT valor_json FROM senales_actuales WHERE empresa_id = 1").fetchall()
    assert [f[0] for f in filas] == ["false"]
