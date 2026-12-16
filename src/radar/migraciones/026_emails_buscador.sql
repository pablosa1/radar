-- Emails en los resultados del buscador (`radar buscar-emails`, decisión del usuario del 2026-12-12; docs/03).
-- Una búsqueda en SerpApi por empresa sin email: por su dominio ("@dominio"), por su teléfono o por su nombre y
-- municipio. De los textos de los resultados se guardan solo los emails que son de su dominio o llevan su nombre.

CREATE TABLE busquedas_email (
    empresa_id  INTEGER PRIMARY KEY REFERENCES empresas(id) ON DELETE CASCADE,
    metodo      TEXT NOT NULL CHECK (metodo IN ('dominio', 'telefono', 'nombre')),
    consulta    TEXT NOT NULL,
    resultados  INTEGER NOT NULL DEFAULT 0,  -- resultados que devolvió el buscador
    estado      TEXT NOT NULL CHECK (estado IN ('hecha', 'error')),
    buscada_en  TEXT NOT NULL
);

CREATE TABLE emails_buscador (
    id           INTEGER PRIMARY KEY,
    empresa_id   INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    email        TEXT NOT NULL,
    url          TEXT,            -- la página del resultado donde sale
    encontrado_en TEXT NOT NULL,
    UNIQUE (empresa_id, email)
);
CREATE INDEX idx_emails_buscador_empresa ON emails_buscador(empresa_id);
