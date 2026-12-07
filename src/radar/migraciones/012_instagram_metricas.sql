-- Lo que dio la API de Instagram en cada consulta de una cuenta profesional: cifras de la cuenta y de sus
-- 50 últimas publicaciones (fecha, tipo, "me gusta", comentarios, vistas de reels, enlace, nº de hashtags).
-- Con esto se calculan las métricas de la ficha de la empresa (radar/instagram_metricas.py).
ALTER TABLE instagram_api ADD COLUMN datos_json TEXT;
