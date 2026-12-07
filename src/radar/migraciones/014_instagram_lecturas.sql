-- Se quita la API oficial de Instagram (decidido por el usuario el 2026-12-07): las cuentas solo se leen con
-- la extensión (extension-instagram/). La tabla instagram_api pasa a instagram_lecturas, con lo leído por
-- la extensión. Las migraciones 011 a 013 quedan como historia.
CREATE TABLE instagram_lecturas (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    usuario     TEXT NOT NULL,
    resultado   TEXT NOT NULL CHECK (resultado IN ('leida', 'privada', 'no_existe')),
    detalle     TEXT,
    leida_en    TEXT NOT NULL,
    datos_json  TEXT
);
INSERT INTO instagram_lecturas (id, empresa_id, usuario, resultado, detalle, leida_en, datos_json)
    SELECT id, empresa_id, usuario, resultado, detalle, consultada_en, datos_json FROM instagram_api
    WHERE origen = 'extension' AND resultado IN ('leida', 'privada', 'no_existe');
DROP TABLE instagram_api;
CREATE INDEX idx_instagram_lecturas_empresa ON instagram_lecturas(empresa_id, leida_en);
