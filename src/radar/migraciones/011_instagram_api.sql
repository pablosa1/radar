-- Consultas a la API oficial de Instagram (Business Discovery; docs/02, "Estudio de redes").
-- Si la API ve la cuenta (profesional), sus cifras van a redes_revisadas con autor 'api-instagram'.
-- Si no la ve (personal o inexistente), queda aquí y la empresa va a revisión manual.
CREATE TABLE instagram_api (
    id            INTEGER PRIMARY KEY,
    empresa_id    INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    usuario       TEXT NOT NULL,
    resultado     TEXT NOT NULL CHECK (resultado IN ('profesional', 'no_la_ve', 'error')),
    detalle       TEXT,
    consultada_en TEXT NOT NULL
);
CREATE INDEX idx_instagram_api_empresa ON instagram_api(empresa_id, consultada_en);
