-- Esquema inicial de Radar (docs/04_arquitectura.md).
-- Cada dato es una fila con su origen y su fecha. Fechas en texto ISO 8601 (UTC).

CREATE TABLE lotes (
    id             INTEGER PRIMARY KEY,
    nombre         TEXT NOT NULL UNIQUE,
    cliente        TEXT NOT NULL,
    archivo_origen TEXT,
    creado_en      TEXT NOT NULL
);

CREATE TABLE empresas (
    id            INTEGER PRIMARY KEY,
    dominio       TEXT UNIQUE,            -- NULL si la fila no trae una web utilizable
    nombre        TEXT,
    municipio     TEXT,
    sector        TEXT,
    telefono      TEXT,
    fuente        TEXT,
    extra_json    TEXT,                   -- columnas no reconocidas del CSV
    estado_perfil TEXT,                   -- NULL = pendiente; ok, sin_web, caida, no_encontrada...
    perfil_en     TEXT,
    creado_en     TEXT NOT NULL
);

CREATE TABLE lote_empresas (
    lote_id            INTEGER NOT NULL REFERENCES lotes(id) ON DELETE CASCADE,
    empresa_id         INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    fila_original_json TEXT NOT NULL,
    PRIMARY KEY (lote_id, empresa_id)
);

CREATE TABLE paginas (
    id            INTEGER PRIMARY KEY,
    empresa_id    INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    url           TEXT NOT NULL,
    tipo          TEXT NOT NULL,          -- portada, robots, sitemap, gtm, equipo, aviso_legal...
    estado_http   INTEGER,
    descargada_en TEXT NOT NULL,
    hash          TEXT,
    ruta_cache    TEXT
);
CREATE INDEX idx_paginas_empresa ON paginas(empresa_id, tipo);

CREATE TABLE observaciones (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    senal       TEXT NOT NULL,
    valor_json  TEXT,
    evidencia   TEXT,
    url_origen  TEXT,
    confianza   TEXT CHECK (confianza IN ('alta', 'media', 'baja')),
    observada_en TEXT NOT NULL
);
CREATE INDEX idx_observaciones_empresa ON observaciones(empresa_id, senal, observada_en);

-- Se conserva el historial; esta vista toma la última observación de cada señal.
CREATE VIEW senales_actuales AS
SELECT o.*
FROM observaciones o
WHERE o.id = (
    SELECT o2.id FROM observaciones o2
    WHERE o2.empresa_id = o.empresa_id AND o2.senal = o.senal
    ORDER BY o2.observada_en DESC, o2.id DESC
    LIMIT 1
);

CREATE TABLE personas (
    id                INTEGER PRIMARY KEY,
    empresa_id        INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    nombre_completo   TEXT NOT NULL,
    nombre            TEXT,
    apellido1         TEXT,
    apellido2         TEXT,
    cargo             TEXT,
    prioridad_cargo   INTEGER,
    es_probable_dueno INTEGER NOT NULL DEFAULT 0,
    metodo_extraccion TEXT CHECK (metodo_extraccion IN ('schema', 'tarjeta', 'frase', 'aviso_legal')),
    confianza         TEXT CHECK (confianza IN ('alta', 'media', 'baja')),
    url_origen        TEXT,
    extraida_en       TEXT NOT NULL
);
CREATE INDEX idx_personas_empresa ON personas(empresa_id);

CREATE TABLE emails (
    id                  INTEGER PRIMARY KEY,
    empresa_id          INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    persona_id          INTEGER REFERENCES personas(id) ON DELETE CASCADE,
    email               TEXT NOT NULL UNIQUE,
    tipo                TEXT NOT NULL CHECK (tipo IN ('personal', 'generico')),
    origen              TEXT NOT NULL CHECK (origen IN ('publicado', 'deducido')),
    patron              TEXT,
    estado_verificacion TEXT CHECK (estado_verificacion IN ('verificado', 'arriesgado', 'invalido', 'desconocido')),
    verificador         TEXT,
    verificado_en       TEXT,
    detalle             TEXT
);
CREATE INDEX idx_emails_empresa ON emails(empresa_id);

CREATE TABLE creditos (
    id          INTEGER PRIMARY KEY,
    verificador TEXT NOT NULL,
    email_id    INTEGER REFERENCES emails(id) ON DELETE SET NULL,
    cantidad    REAL NOT NULL,
    lote_id     INTEGER REFERENCES lotes(id) ON DELETE SET NULL,
    gastado_en  TEXT NOT NULL
);

CREATE TABLE exclusiones (
    id        INTEGER PRIMARY KEY,
    tipo      TEXT NOT NULL CHECK (tipo IN ('dominio', 'email')),
    valor     TEXT NOT NULL,
    motivo    TEXT,
    origen    TEXT,
    creada_en TEXT NOT NULL,
    UNIQUE (tipo, valor)
);

CREATE TABLE puntuaciones (
    lote_id     INTEGER NOT NULL REFERENCES lotes(id) ON DELETE CASCADE,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    cliente     TEXT NOT NULL,
    grupo       TEXT NOT NULL CHECK (grupo IN ('A', 'B', 'C', 'descartada')),
    motivo      TEXT,
    puntuada_en TEXT NOT NULL,
    PRIMARY KEY (lote_id, empresa_id)
);

CREATE TABLE revisiones_manuales (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    campo       TEXT NOT NULL,
    valor       TEXT,
    nota        TEXT,
    autor       TEXT,
    revisada_en TEXT NOT NULL
);

CREATE TABLE exportaciones (
    id            INTEGER PRIMARY KEY,
    lote_id       INTEGER NOT NULL REFERENCES lotes(id) ON DELETE CASCADE,
    archivo       TEXT NOT NULL,
    email_id      INTEGER REFERENCES emails(id) ON DELETE SET NULL,
    exportada_en  TEXT NOT NULL
);

CREATE TABLE ejecuciones (
    id           INTEGER PRIMARY KEY,
    fase         TEXT NOT NULL,
    lote_id      INTEGER REFERENCES lotes(id) ON DELETE CASCADE,
    inicio       TEXT NOT NULL,
    fin          TEXT,
    procesadas   INTEGER NOT NULL DEFAULT 0,
    errores      INTEGER NOT NULL DEFAULT 0,
    resumen_json TEXT
);
