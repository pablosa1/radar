-- Webs propuestas por un buscador (SerpApi) para las empresas sin web (docs/01, paso 1b; docs/05).
-- Se rehace webs_buscadas para admitir el método 'buscador'.
CREATE TABLE webs_buscadas_nueva (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    dominio     TEXT NOT NULL,
    resultado   TEXT NOT NULL,   -- encontrada, por_confirmar, no_coincide, no_existe, sin_respuesta, robots, aparcada,
                                 -- rechazada; con el buscador también consulta (la búsqueda hecha) y error
    confianza   TEXT,
    detalle     TEXT,
    metodo      TEXT NOT NULL CHECK (metodo IN ('nombre', 'buscador', 'manual')),
    buscada_en  TEXT NOT NULL
);
INSERT INTO webs_buscadas_nueva SELECT id, empresa_id, dominio, resultado, confianza, detalle, metodo, buscada_en
FROM webs_buscadas;
DROP TABLE webs_buscadas;
ALTER TABLE webs_buscadas_nueva RENAME TO webs_buscadas;
CREATE INDEX idx_webs_buscadas_empresa ON webs_buscadas(empresa_id, buscada_en);
