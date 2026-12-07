"""Métricas de Instagram de la ficha (radar/instagram_metricas.py), con datos como los que guarda la extensión."""

from datetime import date, timedelta

import pytest

from radar.instagram_metricas import MedianasLote, analizar, lecturas

HOY = date(2026, 12, 6)


def medio(dias, tipo="imagen", likes=10, comentarios=1, vistas=None):
    return {"fecha": (HOY - timedelta(days=dias)).isoformat(), "tipo": tipo, "video": tipo in ("reel", "video"),
            "likes": likes, "comentarios": comentarios, "vistas": vistas, "enlace": None, "hashtags": 1}


def test_analisis_de_una_cuenta_activa():
    medios = [medio(d, "reel", 50, 5, 1000) for d in (2, 9, 16)] + [medio(d) for d in (23, 30, 37, 60, 75, 100)]
    m = analizar({"usuario": "aclinica", "seguidores": 1000, "publicaciones": 120, "medios": medios}, HOY)
    assert (m.analizadas, m.ultima, m.dias_sin_publicar) == (9, HOY - timedelta(days=2), 2)
    assert (m.publicaciones_30d, m.publicaciones_90d, m.reels_90d, m.pct_reels_90d) == (5, 8, 3, 38)
    assert round(m.por_semana_90d, 2) == 0.62
    assert m.interaccion_media == pytest.approx((3 * 55 + 6 * 11) / 9)
    assert m.tasa_interaccion == pytest.approx(m.interaccion_media / 1000 * 100)
    assert m.vistas_medias_reels == 1000
    formatos = {f.tipo: f for f in m.formatos}
    assert (formatos["reel"].interaccion_media, formatos["imagen"].interaccion_media) == (55, 11)
    assert "Reels: 5 veces más interacción que imágenes." in m.lecturas
    assert sum(n for _, n in m.meses) == 9 and len(m.meses) == 6 and m.meses[-1][0] == "dic 26"
    assert [p.fecha for p in m.destacadas] == [HOY - timedelta(days=d) for d in (2, 9, 16)]
    assert not m.privada and not m.parcial


def test_analisis_de_una_cuenta_parada_y_con_me_gusta_ocultos():
    medios = [medio(d, likes=None) for d in (120, 130, 140)]
    m = analizar({"usuario": "b", "seguidores": 300, "publicaciones": 3, "medios": medios}, HOY)
    assert m.publicaciones_90d == 0 and m.hueco_maximo_90d is None and m.likes_ocultos
    assert m.interaccion_media is None and m.tasa_interaccion is None
    assert m.lecturas[0] == "Cuenta parada: la última publicación es de hace 120 días."
    assert 'Oculta los "me gusta": la interacción no se puede medir.' in m.lecturas
    vacia = analizar({"usuario": "c", "seguidores": 0, "publicaciones": 0, "medios": []}, HOY)
    assert vacia.lecturas == ["No tiene ninguna publicación."] and vacia.ultima is None


def test_cuenta_privada_y_lectura_parcial():
    privada = analizar({"usuario": "p", "seguidores": 80, "publicaciones": 12, "privada": True, "medios": []}, HOY)
    assert privada.lecturas == ["Cuenta privada: solo se ven sus seguidores y cuántas publicaciones tiene."]
    medios = [medio(d) for d in range(1, 13)]
    m = analizar({"usuario": "x", "seguidores": 500, "publicaciones": 300, "parcial": True, "medios": medios}, HOY)
    assert m.parcial and "Publica 0,9 o más veces por semana de media (últimos 90 días)." in m.lecturas
    viejas = analizar({"usuario": "x", "seguidores": 500, "publicaciones": 300, "parcial": True,
                       "medios": [medio(d) for d in (5, 200)]}, HOY)
    assert not viejas.parcial  # la más antigua leída es de hace más de 90 días: la cuenta de 90 días es completa


def test_lecturas_comparan_con_la_mediana_del_lote():
    medios = [medio(d, likes=20, comentarios=0) for d in (5, 20, 40)]
    m = analizar({"usuario": "a", "seguidores": 1000, "publicaciones": 3, "medios": medios}, HOY)  # 2 %
    assert "Interacción en la mediana del lote (2 % frente a 2,05 %, 5 cuentas)." in lecturas(m, MedianasLote(5, 900, 3, 2.05))
    assert "Interacción por debajo de la mediana del lote (2 % frente a 4 %, 5 cuentas)." in lecturas(
        m, MedianasLote(5, 900, 3, 4.0))
    assert "Publica menos que la mediana del lote (3 frente a 10 en 90 días)." in lecturas(m, MedianasLote(5, 900, 10, 2))
    assert not any("mediana" in x for x in lecturas(m, MedianasLote(2, 900, 10, 4.0)))  # con menos de 3 cuentas, no
