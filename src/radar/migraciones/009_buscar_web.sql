-- Webs que no venían en el CSV (docs/01, paso 1b; docs/02, SIN_WEB_MAPS).
-- El CSV sale de Google Maps: si la columna web viene vacía, el negocio no tiene web en su ficha de Maps.
-- Es una señal en sí misma, y además Radar intenta encontrar su web a partir del nombre.
ALTER TABLE empresas ADD COLUMN sin_web_origen TEXT;   -- por qué no traía web: sin web, web inválida, red social o directorio (...)
ALTER TABLE empresas ADD COLUMN web_encontrada TEXT;   -- cómo se encontró después: nombre (automático) o manual
UPDATE empresas SET sin_web_origen = 'sin web' WHERE dominio IS NULL AND estado_perfil = 'sin_web';

-- Cada dominio probado o propuesto. Se conserva el historial.
CREATE TABLE webs_buscadas (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    dominio     TEXT NOT NULL,
    resultado   TEXT NOT NULL,   -- encontrada, por_confirmar, no_coincide, no_existe, sin_respuesta, robots, aparcada, rechazada
    confianza   TEXT,            -- alta (su teléfono está en la web) o media (nombre y municipio)
    detalle     TEXT,
    metodo      TEXT NOT NULL CHECK (metodo IN ('nombre', 'manual')),
    buscada_en  TEXT NOT NULL
);
CREATE INDEX idx_webs_buscadas_empresa ON webs_buscadas(empresa_id, buscada_en);
