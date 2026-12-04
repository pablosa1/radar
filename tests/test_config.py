import os

from radar.config import cargar_env


def test_cargar_env(tmp_path, monkeypatch):
    for clave in ("RADAR_A", "RADAR_B", "RADAR_C", "RADAR_D", "RADAR_VACIA"):
        monkeypatch.delenv(clave, raising=False)
    monkeypatch.setenv("RADAR_D", "del entorno")
    env = tmp_path / ".env"
    env.write_text(
        "# comentario\n"
        "RADAR_A=a@b.es  # el mío\n"
        'RADAR_B="valor # con almohadilla"\n'
        "RADAR_C=https://x.es/#ancla\n"
        "RADAR_D=del archivo\n"
        "RADAR_VACIA=\n",
        encoding="utf-8",
    )
    cargar_env(env)
    assert os.environ["RADAR_A"] == "a@b.es"
    assert os.environ["RADAR_B"] == "valor # con almohadilla"
    assert os.environ["RADAR_C"] == "https://x.es/#ancla"
    assert os.environ["RADAR_D"] == "del entorno"  # no se pisa lo que ya existe
    assert "RADAR_VACIA" not in os.environ


def test_ficha_del_cliente(tmp_path, monkeypatch):
    from radar.config import cargar_ficha

    (tmp_path / "mafix.yaml").write_text("cliente: mafix\n", encoding="utf-8")
    monkeypatch.setenv("RADAR_CLIENTES", str(tmp_path))
    assert cargar_ficha("mafix") == {"cliente": "mafix"}
    assert cargar_ficha("Mafix") == {"cliente": "mafix"}  # el nombre del lote puede venir en mayúsculas
    assert cargar_ficha("otro") is None
    assert cargar_ficha("../mafix") is None
