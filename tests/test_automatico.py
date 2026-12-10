"""Modo automático (automatico.py) y fusionar lotes (fusion.py). Sin internet ni navegador: el enriquecimiento y
la extensión de Maps se simulan escribiendo a mano lo que harían. Negocios inventados."""

import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from radar import automatico, enriquecimiento
from radar.errores import ErrorRadar
from radar.fusion import fusionar
from radar.importar import importar_csv
from radar.instagram_extension import token
from radar.maps import guardar_busqueda, tareas
from radar.panel.app import crear_app

BASE = "http://127.0.0.1:8765"
CSV = '"Business","Website"\n"Pisos Sol","pisos-sol-ejemplo.es"\n"Casas Mar","casas-mar-ejemplo.es"\n'


@pytest.fixture
def principal(con, tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_EXPORTACIONES", str(tmp_path / "exportaciones"))
    monkeypatch.setattr("radar.automatico.contacto", lambda: "pruebas@ejemplo.es")
    monkeypatch.setattr(automatico, "_motor", automatico.Motor())  # sin hilos: las vueltas se llaman a mano
    ruta = tmp_path / "principal.csv"
    ruta.write_text(CSV, encoding="utf-8")
    importar_csv(con, ruta, "mafix", "inmobiliarias")
    return con.execute("SELECT id FROM lotes WHERE nombre = 'inmobiliarias'").fetchone()[0]


def negocios(n, desde=0):
    return [{"nombre": f"Inmobiliaria Prueba {i}", "web": f"https://prueba-{i}-ejemplo.es/",
             "url": f"https://www.google.com/maps/place/P{i}/data=!4m7!3m6!1s0xd63{i:04x}:0x{i:08x}"}
            for i in range(desde, desde + n)]


def test_municipios_grandes_de_la_zona_de_mafix():
    assert len(automatico.poblaciones()) == 8132
    lista = automatico.municipios_grandes(["Murcia", "Alicante", "Almería", "Valencia", "Albacete"], 20_000)
    nombres = [m.nombre for m, _p in lista]
    assert nombres[0] == "València" and "Murcia" in nombres and "Archena" in nombres
    assert all(p >= 20_000 for _m, p in lista) and 80 <= len(lista) <= 100
    assert "Ricote" not in nombres  # pueblo pequeño de Murcia
    with pytest.raises(ErrorRadar, match="Provincia desconocida"):
        automatico.municipios_grandes(["Narnia"], 20_000)
    assert [automatico.radio_de(p) for p in (900_000, 200_000, 60_000, 25_000)] == [
        (8.0, 3.0), (6.0, 3.0), (3.0, 2.5), (1.0, 2.0)]


def test_activar_prepara_el_barrido_y_las_extensiones_lo_saben(con, principal, monkeypatch):
    assert automatico.orden(con) == {"automatico": False, "lote": None}
    texto = automatico.activar(con, principal, "Inmobiliaria", 100_000, 200)
    assert "con el lote inmobiliarias" in texto and "búsquedas nuevas de «inmobiliaria»" in texto
    c = automatico.config(con)
    assert (c["activo"], c["lote_id"], c["consulta"], c["min_poblacion"], c["cada"]) == (1, principal, "inmobiliaria",
                                                                                          100_000, 200)
    total = con.execute("SELECT COUNT(*) FROM maps_busquedas").fetchone()[0]
    assert total > 10 and {f[0] for f in con.execute("SELECT DISTINCT consulta FROM maps_busquedas")} == {"inmobiliaria"}
    automatico.activar(con, principal, "inmobiliaria", 100_000, 200)  # repetir no duplica búsquedas
    assert con.execute("SELECT COUNT(*) FROM maps_busquedas").fetchone()[0] == total
    assert automatico.orden(con) == {"automatico": True, "lote": principal}
    automatico.desactivar(con)
    assert automatico.orden(con) == {"automatico": False, "lote": None}
    monkeypatch.setattr("radar.automatico.contacto", lambda: None)
    with pytest.raises(ErrorRadar, match="RADAR_CONTACTO"):
        automatico.activar(con, principal)
    with pytest.raises(ErrorRadar, match="No existe"):
        automatico.activar(con, 999)


def test_las_busquedas_de_maps_con_error_vuelven_a_la_cola(con, principal):
    automatico.activar(con, principal, "inmobiliaria", 400_000, 200)  # València y Murcia: 21 puntos cada una
    b = tareas(con, None)[0]["busqueda_id"]
    guardar_busqueda(con, b, {"estado": "error", "motivo": "no salió la lista"})
    assert automatico.reintentar_maps(con) == 0  # hace menos de 2 horas
    luego = datetime.now(timezone.utc) + timedelta(hours=3)
    for intento in range(3):
        assert automatico.reintentar_maps(con, luego) == 1
        guardar_busqueda(con, b, {"estado": "error", "motivo": "otra vez"})
    assert automatico.reintentar_maps(con, luego) == 0  # tras 3 intentos queda como fallida
    estado = automatico.estado_maps(con, "inmobiliaria")
    assert (estado["fallidas"], estado["terminado"]) == (1, False)


def test_lo_nuevo_de_maps_entra_solo_en_el_lote_principal_sin_repetidos(con, principal, monkeypatch):
    lanzados = []

    def empezar(lote_id, **opciones):  # el enriquecimiento de verdad descargaría las webs
        lanzados.append((lote_id, opciones))
        enriquecimiento._trabajos[lote_id] = SimpleNamespace(estado="terminado", error="", lote_id=lote_id)

    monkeypatch.setattr(enriquecimiento, "empezar", empezar)
    monkeypatch.setattr(enriquecimiento, "_trabajos", {})
    automatico.activar(con, principal, "inmobiliaria", 400_000, 20)
    m = automatico.motor()
    en_principal = lambda: con.execute("SELECT COUNT(*) FROM lote_empresas WHERE lote_id = ?",  # noqa: E731
                                       (principal,)).fetchone()[0]
    lotes_antes = con.execute("SELECT COUNT(*) FROM lotes").fetchone()[0]
    busquedas = [t["busqueda_id"] for t in tareas(con, None)]
    guardar_busqueda(con, busquedas[0], {"estado": "resultados", "completa": True, "negocios": negocios(15)})
    m.vuelta(con)
    assert m.barrido.estado == "esperando" and "15 de 20" in m.barrido.detalle and en_principal() == 2
    # La segunda búsqueda repite 5 negocios de la primera (mismo enlace) y trae uno con la web de uno ya en el lote.
    repetido_web = {"nombre": "Pisos Sol Centro", "web": "https://pisos-sol-ejemplo.es/",
                    "url": "https://www.google.com/maps/place/PS/data=!4m7!3m6!1s0xd63ffff:0x0000ffff"}
    guardar_busqueda(con, busquedas[1], {"estado": "resultados", "completa": True,
                                         "negocios": negocios(5, 10) + negocios(10, 15) + [repetido_web]})
    m.vuelta(con)  # 25 nuevos ≥ 20: entran directamente en el lote principal
    assert en_principal() == 27  # 2 + 25: ni los 5 repetidos ni el de la misma web se duplican
    assert con.execute("SELECT COUNT(*) FROM lotes").fetchone()[0] == lotes_antes  # ningún lote aparte
    assert any("25 negocios nuevos de Maps entran en inmobiliarias: 25 empresas nuevas" in a["texto"] for a in m.avisos)
    m.vuelta(con)  # después se enriquece el lote principal
    assert lanzados == [(principal, {"con_red": True, "exportar": False})]  # gratis y sin exportar
    m.vuelta(con)  # terminado
    assert automatico.config(con)["por_enriquecer"] == 0
    assert any("Enriquecimiento de inmobiliarias terminado." == a["texto"] for a in m.avisos)

    # Al terminar el barrido de Maps entra lo que quede, aunque no llegue a 20.
    guardar_busqueda(con, busquedas[2], {"estado": "resultados", "completa": True, "negocios": negocios(3, 40)})
    m.vuelta(con)
    assert en_principal() == 27
    with con:
        con.execute("UPDATE maps_busquedas SET estado = 'hecha' WHERE estado = 'pendiente'")
    for _ in range(3):  # meter, enriquecer, terminar
        m.vuelta(con)
    assert en_principal() == 30 and len(lanzados) == 2
    m.vuelta(con)
    assert m.barrido.estado == "terminado"


def test_lo_que_quedaba_en_un_lote_de_barrido_pasa_solo_al_principal(con, principal, tmp_path):
    automatico.activar(con, principal, "inmobiliaria", 400_000, 20)
    ruta = tmp_path / "b.csv"
    ruta.write_text('"Business","Website"\n"Casa Luna","casa-luna-ejemplo.es"\n', encoding="utf-8")
    importar_csv(con, ruta, "mafix", "inmobiliarias-barrido")
    barrido = con.execute("SELECT id FROM lotes WHERE nombre = 'inmobiliarias-barrido'").fetchone()[0]
    with con:
        con.execute("UPDATE automatico SET barrido_id = ? WHERE id = 1", (barrido,))
    m = automatico.motor()
    m.vuelta(con)
    assert con.execute("SELECT COUNT(*) FROM lote_empresas WHERE lote_id = ?", (principal,)).fetchone()[0] == 3
    c = automatico.config(con)
    assert c["barrido_id"] is None and c["por_enriquecer"] == 1


def test_el_barrido_espera_si_hay_otro_enriquecimiento(con, principal, monkeypatch):
    monkeypatch.setattr(enriquecimiento, "_trabajos", {99: SimpleNamespace(estado="en_curso", lote_id=99)})
    automatico.activar(con, principal, "inmobiliaria", 400_000, 20)
    guardar_busqueda(con, tareas(con, None)[0]["busqueda_id"],
                     {"estado": "resultados", "completa": True, "negocios": negocios(25)})
    m = automatico.motor()
    m.vuelta(con)
    assert m.barrido.estado == "esperando" and "otro enriquecimiento" in m.barrido.detalle


def test_el_barrido_no_reimporta_lo_que_no_se_enlaza_ni_otros_tipos(con, principal, monkeypatch):
    """Si un negocio importado se quedara sin empresa, no se vuelve a importar en cada vuelta (un CSV por minuto)."""
    from radar import maps

    importados = []

    def crear_lote(con, nombre, cliente, consulta=None, ciudad=None):  # importa sin enlazar nada
        importados.append(consulta)
        with con:
            con.execute("INSERT OR IGNORE INTO lotes (nombre, cliente, creado_en) VALUES (?, ?, 'x')", (nombre, cliente))
        return SimpleNamespace(empresas_nuevas=0, empresas_reutilizadas=0, duplicadas_en_archivo=0, ya_en_lote=0), None

    monkeypatch.setattr(maps, "crear_lote", crear_lote)
    monkeypatch.setattr(enriquecimiento, "_trabajos", {})
    monkeypatch.setattr(enriquecimiento, "empezar", lambda lote_id, **_o: enriquecimiento._trabajos.__setitem__(
        lote_id, SimpleNamespace(estado="terminado", error="", lote_id=lote_id)))
    automatico.activar(con, principal, "inmobiliaria", 400_000, 20)
    m = automatico.motor()
    with con:
        con.execute("UPDATE maps_busquedas SET estado = 'hecha'")
    with con:  # una búsqueda de otro tipo de negocio, hecha a mano: no entra en el barrido
        con.execute("INSERT INTO maps_busquedas (consulta, ciudad, zona, lat, lon, zoom, estado, creada_en)"
                    " VALUES ('fontanero', 'Murcia', 'centro', 37.98, -1.13, 15, 'pendiente', 'x')")
    otra = con.execute("SELECT id FROM maps_busquedas WHERE consulta = 'fontanero'").fetchone()[0]
    guardar_busqueda(con, otra, {"estado": "resultados", "completa": True, "negocios": negocios(5, 100)})
    m.vuelta(con)
    assert importados == [] and m.barrido.estado == "terminado"  # los 5 fontaneros no cuentan
    with con:
        con.execute("UPDATE maps_busquedas SET estado = 'hecha' WHERE consulta = 'fontanero'")
    busqueda = con.execute("SELECT id FROM maps_busquedas WHERE consulta = 'inmobiliaria' LIMIT 1").fetchone()[0]
    with con:
        con.execute("UPDATE maps_busquedas SET estado = 'pendiente' WHERE id = ?", (busqueda,))
    guardar_busqueda(con, busqueda, {"estado": "resultados", "completa": True, "negocios": negocios(3)})
    for _ in range(4):  # meter, enriquecer, terminar y otra vuelta: no se vuelve a importar
        m.vuelta(con)
    assert importados == ["inmobiliaria"]  # una sola vez, y solo las inmobiliarias
    assert m.barrido.estado == "terminado"


def test_fusionar_lotes(con, principal, tmp_path):
    ruta = tmp_path / "otro.csv"
    ruta.write_text('"Business","Website"\n"Pisos Sol","pisos-sol-ejemplo.es"\n"Locales Luna","luna-ejemplo.es"\n',
                    encoding="utf-8")
    importar_csv(con, ruta, "mafix", "otro")
    otro = con.execute("SELECT id FROM lotes WHERE nombre = 'otro'").fetchone()[0]
    assert fusionar(con, otro, principal) == (1, 1)  # Pisos Sol ya estaba
    assert con.execute("SELECT COUNT(*) FROM lote_empresas WHERE lote_id = ?", (principal,)).fetchone()[0] == 3
    with pytest.raises(ErrorRadar, match="distintos"):
        fusionar(con, principal, principal)
    with con:
        con.execute("INSERT INTO lotes (nombre, cliente, creado_en) VALUES ('ajeno', 'otro-cliente', '2026-12-09')")
    ajeno = con.execute("SELECT id FROM lotes WHERE nombre = 'ajeno'").fetchone()[0]
    with pytest.raises(ErrorRadar, match="clientes distintos"):
        fusionar(con, ajeno, principal)


def test_panel_del_modo_automatico(con, principal):
    panel = TestClient(crear_app("tok"), base_url=BASE)
    panel.get("/?t=tok")
    texto = panel.get("/automatico").text
    assert "Encender el modo automático" in texto and "inmobiliarias (mafix, 2 empresas)" in texto
    r = panel.post("/automatico/activar", data={"lote": str(principal), "consulta": "inmobiliaria",
                                                "min_poblacion": "400000", "cada": "200"})
    assert r.status_code == 200 and "Modo automático encendido con el lote inmobiliarias" in r.text
    assert "Apagar el modo automático" in r.text and "Meta (Biblioteca de anuncios)" in r.text
    # Los negocios nuevos de Maps que esperan a la siguiente tanda se ven antes de entrar en el lote (2026-12-10).
    from radar.maps import guardar_negocio, negocio_valido
    with con:
        guardar_negocio(con, negocio_valido({"nombre": "Pisos Esperando", "web": "https://pisos-esperando.es/", "telefono": "968000111",
                              "url": "https://www.google.com/maps/place/P/data=!4m7!3m6!1s0x77:0x88",
                              "tipo": "Inmobiliaria", "estado": "abierto"}),
                        busqueda_id=con.execute("SELECT MIN(id) FROM maps_busquedas").fetchone()[0])
    texto = panel.get("/automatico").text
    assert "1 de 200 negocios nuevos para la siguiente tanda" in texto
    assert "Pisos Esperando" in texto and "pisos-esperando.es/" in texto
    estado = panel.get("/automatico/estado").json()
    assert estado["meta"]["pendientes"] == 2 and estado["maps"]["total"] == 42
    extension = TestClient(crear_app("otro"), base_url=BASE)
    assert extension.get("/api/extension/orden").status_code == 401
    orden = extension.get("/api/extension/orden", headers={"Authorization": f"Bearer {token()}"}).json()
    assert orden == {"automatico": True, "lote": principal}
    r = panel.post("/automatico/parar")
    assert "Modo automático apagado" in r.text
    r = panel.post("/automatico/activar", data={"lote": "", "consulta": "x"})
    assert "Elige el lote principal" in r.text
    assert panel.post("/automatico/activar", data={"lote": str(principal)},
                      headers={"Origin": "https://otra-web.example"}).status_code == 403


def test_fusionar_desde_herramientas(con, principal, tmp_path):
    ruta = tmp_path / "otro.csv"
    ruta.write_text('"Business","Website"\n"Locales Luna","luna-ejemplo.es"\n', encoding="utf-8")
    importar_csv(con, ruta, "mafix", "otro")
    otro = con.execute("SELECT id FROM lotes WHERE nombre = 'otro'").fetchone()[0]
    panel = TestClient(crear_app("tok"), base_url=BASE)
    panel.get("/?t=tok")
    assert "Fusionar lotes" in panel.get("/herramientas").text
    r = panel.post("/herramientas/fusionar", data={"origen": str(otro), "destino": str(principal)})
    assert "Marca la casilla" in r.text
    r = panel.post("/herramientas/fusionar", data={"origen": str(otro), "destino": str(principal), "confirmo": "si"})
    assert "Fusionados: 1 empresas nuevas en este lote" in r.text


def test_meta_se_recupera_sola_de_los_errores(con, principal, carpeta_datos, monkeypatch):
    from radar.anuncios_meta import Bloqueo, PideCuenta
    from radar.db import conectar

    automatico.activar(con, principal, "inmobiliaria", 400_000, 200)
    m = automatico.motor()
    m._abrir = lambda: conectar(carpeta_datos / "radar.db")
    pasos = iter([RuntimeError("se cortó la conexión"), PideCuenta("https://www.facebook.com/login"),
                  Bloqueo("la Biblioteca no enseña ni los anuncios de X"), 0])
    esperas = []

    async def tanda(_con, _lote):
        paso = next(pasos)
        if isinstance(paso, Exception):
            raise paso
        return paso

    reloj = [0.0]

    def dormir(segundos):  # el tiempo pasa de golpe
        esperas.append(segundos)
        reloj[0] += segundos
        if len(esperas) == 4:
            m._cerrar.set()

    monkeypatch.setattr(automatico.time, "monotonic", lambda: reloj[0])

    monkeypatch.setattr(m, "_meta_tanda", tanda)
    monkeypatch.setattr(m, "dormir", dormir)
    m._hilo_meta()
    assert esperas == [automatico.ESPERAS[0], automatico.PIDE_CUENTA_HORAS * 3600,
                       automatico.META_BLOQUEO_HORAS * 3600, automatico.META_EN_VACIO]
    textos = [a["texto"] for a in reversed(m.avisos) if a["parte"] == "meta"]
    assert re.fullmatch(r"Parada: error \(se cortó la conexión\)\. Sigue sola a las \d\d:\d\d; mientras, las demás"
                        r" partes siguen\.", textos[0])
    assert textos[1] == "Sigue: ha pasado la espera."
    assert textos[2].startswith("Parada: Facebook pide iniciar sesión o verificar") and "no se esquiva" in textos[2]
    assert textos[3] == "Sigue: ha pasado la espera."
    assert textos[4].startswith("Parada: Facebook no enseña resultados: la Biblioteca no enseña")


def test_otra_parte_no_acorta_la_espera_de_meta(con, principal, monkeypatch):
    """Si el barrido despierta al motor mientras Meta espera las 6 horas de Facebook, Meta sigue esperando."""
    m = automatico.motor()
    reloj = [0.0]
    esperas = []

    def dormir(segundos):  # a la mitad de cada espera, otra parte despierta al motor
        esperas.append(segundos)
        reloj[0] += segundos / 2

    monkeypatch.setattr(m, "dormir", dormir)
    monkeypatch.setattr(automatico.time, "monotonic", lambda: reloj[0])
    m.pausar(m.meta, "meta", "Facebook pide iniciar sesión", 3600)
    assert reloj[0] >= 3600 and esperas[:2] == [3600, 1800]
    assert m.avisos[0]["texto"] == "Sigue: ha pasado la espera."


def test_un_lote_principal_que_se_llama_maps_vale(con, tmp_path, monkeypatch):
    """El lote real de inmobiliarias se llama «inmobiliarias-maps»: no se confunde con el de barrido."""
    monkeypatch.setattr("radar.automatico.contacto", lambda: "pruebas@ejemplo.es")
    monkeypatch.setattr(automatico, "_motor", automatico.Motor())
    ruta = tmp_path / "m.csv"
    ruta.write_text(CSV, encoding="utf-8")
    importar_csv(con, ruta, "mafix", "inmobiliarias-maps")
    lote_id = con.execute("SELECT id FROM lotes WHERE nombre = 'inmobiliarias-maps'").fetchone()[0]
    assert "con el lote inmobiliarias-maps" in automatico.activar(con, lote_id, "inmobiliaria", 400_000, 200)
    panel = TestClient(crear_app("tok"), base_url=BASE)
    panel.get("/?t=tok")
    assert "inmobiliarias-maps (mafix, 2 empresas)" in panel.get("/automatico").text or "inmobiliarias-maps</a>" in panel.get(
        "/automatico").text
    with con:
        con.execute("INSERT INTO lotes (nombre, cliente, creado_en) VALUES ('inmobiliarias-maps-barrido', 'mafix', 'x')")
    barrido = con.execute("SELECT id FROM lotes WHERE nombre = 'inmobiliarias-maps-barrido'").fetchone()[0]
    with pytest.raises(ErrorRadar, match="lote de barrido"):
        automatico.activar(con, barrido)


def test_el_panel_dice_a_que_hora_sigue_una_extension_parada(con, principal):
    panel = TestClient(crear_app("tok"), base_url=BASE)
    panel.get("/?t=tok")
    automatico.activar(con, principal, "inmobiliaria", 400_000, 200)
    r = panel.post("/api/extension/estado", headers={"Authorization": f"Bearer {token()}"},
                   json={"extension": "maps", "corriendo": False, "aviso": "Google pide comprobar que no eres un robot.",
                         "reanuda": "a las 18:40", "registro": []})
    assert r.json() == {"ok": True}
    texto = panel.get("/automatico").text
    assert "Google pide comprobar que no eres un robot." in texto and "sigue sola a las 18:40" in texto
    assert "con el modo automático sigue sola a las 18:40" in panel.get("/maps").text
    assert "Permitir avisos en el escritorio" in texto


def test_con_el_modo_automatico_maps_barre_primero_la_zona(con, principal):
    panel = TestClient(crear_app("tok"), base_url=BASE)
    cabecera = {"Authorization": f"Bearer {token()}"}
    with con:  # una empresa del lote con su ficha de Maps sin leer
        con.execute("UPDATE empresas SET extra_json = ? WHERE id = (SELECT MIN(empresa_id) FROM lote_empresas"
                    " WHERE lote_id = ?)", ('{"Google Maps URL": "https://www.google.com/maps/place/P1/data=!4m7!3m6'
                                            '!1s0xd630001:0x00000001"}', principal))
    automatico.activar(con, principal, "inmobiliaria", 400_000, 200)
    tipos = [t["tipo"] for t in panel.get(f"/api/extension/maps/cola?lote={principal}", headers=cabecera).json()["tareas"]]
    assert tipos[0] == "buscar" and tipos[-1] == "ficha"
    automatico.desactivar(con)
    tipos = [t["tipo"] for t in panel.get(f"/api/extension/maps/cola?lote={principal}", headers=cabecera).json()["tareas"]]
    assert tipos[0] == "ficha" and tipos[-1] == "buscar"  # a mano, como siempre


def test_dos_fichas_de_maps_con_el_mismo_telefono_son_una_empresa(con, principal):
    """Un mismo negocio con dos fichas en Maps (una con web y otra sin ella) entra una sola vez."""
    from radar.maps import crear_lote, negocios_nuevos

    automatico.activar(con, principal, "inmobiliaria", 400_000, 20)
    dobles = [{"nombre": "Inmo Romana", "web": None, "telefono": "965 00 00 01",
               "url": "https://www.google.com/maps/place/R1/data=!4m7!3m6!1s0xd63aaa1:0x0000aaa1"},
              {"nombre": "Inmoromana SL", "web": "https://inmoromana-ejemplo.es/", "telefono": "+34 965 000 001",
               "url": "https://www.google.com/maps/place/R2/data=!4m7!3m6!1s0xd63aaa2:0x0000aaa2"},
              {"nombre": "Raco Inmobiliaria", "web": None, "telefono": "965 00 00 02",
               "url": "https://www.google.com/maps/place/R3/data=!4m7!3m6!1s0xd63aaa3:0x0000aaa3"},
              {"nombre": "Racó Inmobiliario", "web": None, "telefono": "965000002",
               "url": "https://www.google.com/maps/place/R4/data=!4m7!3m6!1s0xd63aaa4:0x0000aaa4"}]
    guardar_busqueda(con, tareas(con, None)[0]["busqueda_id"],
                     {"estado": "resultados", "completa": True, "negocios": dobles})
    assert [f["Business"] for f in negocios_nuevos(con, "inmobiliaria")] == ["Inmoromana SL", "Raco Inmobiliaria"]
    crear_lote(con, "inmobiliarias", "mafix", consulta="inmobiliaria")
    assert con.execute("SELECT COUNT(*) FROM lote_empresas WHERE lote_id = ?", (principal,)).fetchone()[0] == 4
    assert negocios_nuevos(con, "inmobiliaria") == []  # las otras dos fichas quedan enlazadas por el teléfono
