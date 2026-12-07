-- La extensión de Instagram (extension-instagram/) también guarda aquí lo que lee de cada perfil, con
-- origen 'extension'. Resultados nuevos: 'leida' (perfil público leído), 'privada' (solo se ven sus
-- cifras) y 'no_existe' (la cuenta enlazada no existe). SQLite no cambia un CHECK: se rehace la tabla.
CREATE TABLE instagram_api_nueva (
    id            INTEGER PRIMARY KEY,
    empresa_id    INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    usuario       TEXT NOT NULL,
    resultado     TEXT NOT NULL CHECK (resultado IN ('profesional', 'no_la_ve', 'error',
                                                     'leida', 'privada', 'no_existe')),
    detalle       TEXT,
    consultada_en TEXT NOT NULL,
    datos_json    TEXT,
    origen        TEXT NOT NULL DEFAULT 'api' CHECK (origen IN ('api', 'extension'))
);
INSERT INTO instagram_api_nueva (id, empresa_id, usuario, resultado, detalle, consultada_en, datos_json)
    SELECT id, empresa_id, usuario, resultado, detalle, consultada_en, datos_json FROM instagram_api;
DROP TABLE instagram_api;
ALTER TABLE instagram_api_nueva RENAME TO instagram_api;
CREATE INDEX idx_instagram_api_empresa ON instagram_api(empresa_id, consultada_en);
