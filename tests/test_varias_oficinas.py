"""VARIAS_OFICINAS (ampliación 19): direcciones con calle en dos o más municipios, en sus páginas de contacto."""

from test_senales import BASE, contexto, pagina, senal

DOS = """<html><body><h1>Nuestras oficinas</h1>
<p>Oficina Murcia: Avenida de la Libertad 12, 30001 Murcia</p>
<p>Oficina Molina: Calle Mayor 3, 30500 Molina de Segura</p></body></html>"""
UNA = "<html><body><p>Calle Mayor 3, 30500 Molina de Segura</p><p>Tel. 968 000 000</p></body></html>"


def con_contacto(html):
    ctx = contexto()
    ctx.internas = [pagina("contacto", f"{BASE}/contacto/", html)]
    return ctx


def test_varias_oficinas():
    obs = senal("VARIAS_OFICINAS", con_contacto(DOS))
    assert obs.valor == ["Molina de Segura", "Murcia"] and "2 municipios" in obs.evidencia
    assert senal("VARIAS_OFICINAS", con_contacto(UNA)).valor is False


def test_sin_pagina_de_contacto_no_se_sabe():
    assert senal("VARIAS_OFICINAS", contexto()).valor is None


def test_una_franquicia_con_muchas_oficinas_no_alarga_la_nota():
    calles = "".join(f"<p>Calle Mayor {i}, {cp}</p>" for i, cp in enumerate(
        ["30001 Murcia", "30500 Molina de Segura", "30800 Lorca", "30201 Cartagena", "30400 Caravaca de la Cruz",
         "30510 Yecla", "30530 Cieza"]))
    obs = senal("VARIAS_OFICINAS", con_contacto(f"<html><body>{calles}</body></html>"))
    assert len(obs.valor) == 7 and obs.evidencia.endswith("y 2 más")
