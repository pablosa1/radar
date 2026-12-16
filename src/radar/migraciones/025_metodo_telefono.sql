-- webs_buscadas: método 'telefono' (la web de otra empresa o negocio de Google Maps con el mismo teléfono;
-- queda por confirmar y Radar la comprueba sola: radar buscar-web). Decisión del usuario, 2026-12-12.
CREATE TABLE webs_buscadas_nueva (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    dominio     TEXT NOT NULL,
    resultado   TEXT NOT NULL,   -- además de los de antes, 'comprobada': propuesta que Radar comprobó y asignó
    confianza   TEXT,
    detalle     TEXT,
    metodo      TEXT NOT NULL CHECK (metodo IN ('nombre', 'buscador', 'manual', 'instagram', 'maps', 'telefono')),
    buscada_en  TEXT NOT NULL,
    url         TEXT
);
INSERT INTO webs_buscadas_nueva SELECT * FROM webs_buscadas;
DROP TABLE webs_buscadas;
ALTER TABLE webs_buscadas_nueva RENAME TO webs_buscadas;
CREATE INDEX idx_webs_buscadas_empresa ON webs_buscadas(empresa_id, buscada_en);
