-- Índice propio del BORME con los datos abiertos del BOE (docs/03_decisores_y_emails.md, apartado 1b).
-- Solo sociedades: ningún nombre de persona. Los cargos se leen del documento del BOE al consultar
-- una empresa del lote (radar borme), no se guardan aquí.

-- Documentos de la sección A (actos inscritos), uno por provincia y día.
CREATE TABLE borme_documentos (
    id          TEXT PRIMARY KEY,              -- BORME-A-2025-229-30
    fecha       TEXT NOT NULL,                 -- 2025-12-01
    provincia   TEXT NOT NULL,                 -- nombre normalizado (zonas.py)
    url_html    TEXT NOT NULL,
    url_pdf     TEXT,
    estado      TEXT NOT NULL CHECK (estado IN ('indexado', 'robots')),  -- robots: robots.txt no deja leerlo
    indexado_en TEXT NOT NULL
);

-- Días ya revisados por provincia (con boletín o sin él): para reanudar sin repetir.
CREATE TABLE borme_revisados (
    fecha       TEXT NOT NULL,
    provincia   TEXT NOT NULL,
    revisado_en TEXT NOT NULL,
    PRIMARY KEY (fecha, provincia)
);

-- Sociedades, por su hoja registral ("MU-112795"), que no cambia aunque cambie el nombre.
CREATE TABLE borme_sociedades (
    hoja         TEXT PRIMARY KEY,
    provincia    TEXT NOT NULL,
    nombre       TEXT NOT NULL,               -- la última razón social publicada
    extinguida   INTEGER NOT NULL DEFAULT 0,
    ultima_fecha TEXT NOT NULL
);

-- Todas las razones sociales que ha tenido cada sociedad, normalizadas (fuentes/borme.py, clave_razon).
CREATE TABLE borme_nombres (
    clave TEXT NOT NULL,
    hoja  TEXT NOT NULL REFERENCES borme_sociedades(hoja) ON DELETE CASCADE,
    PRIMARY KEY (clave, hoja)
);

-- En qué anuncio sale cada sociedad, y si ese anuncio trae cargos (nombramientos, ceses, socio único,
-- disolución, extinción): solo esos se vuelven a leer al consultar.
CREATE TABLE borme_apariciones (
    documento TEXT NOT NULL REFERENCES borme_documentos(id) ON DELETE CASCADE,
    numero    INTEGER NOT NULL,
    hoja      TEXT NOT NULL REFERENCES borme_sociedades(hoja) ON DELETE CASCADE,
    cargos    INTEGER NOT NULL,
    PRIMARY KEY (documento, numero)
);
CREATE INDEX idx_borme_apariciones_hoja ON borme_apariciones(hoja, cargos);

-- consultas admite el índice propio ('boe'). SQLite no cambia un CHECK: se rehace la tabla.
CREATE TABLE consultas_nueva (
    id            INTEGER PRIMARY KEY,
    empresa_id    INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    servicio      TEXT NOT NULL CHECK (servicio IN ('librebor', 'hunter', 'boe')),
    consulta      TEXT NOT NULL,
    resultado     TEXT NOT NULL,          -- con_personas, sin_personas, no_encontrada, error
    detalle       TEXT,
    lote_id       INTEGER REFERENCES lotes(id) ON DELETE SET NULL,
    consultada_en TEXT NOT NULL
);
INSERT INTO consultas_nueva SELECT id, empresa_id, servicio, consulta, resultado, detalle, lote_id, consultada_en
    FROM consultas;
DROP TABLE consultas;
ALTER TABLE consultas_nueva RENAME TO consultas;
CREATE INDEX idx_consultas_empresa ON consultas(empresa_id, servicio);
