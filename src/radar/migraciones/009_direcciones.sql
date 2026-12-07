-- Dirección física de cada empresa, sacada de su propia web (docs/03, apartado 4; src/radar/direcciones.py).
-- Una fila por empresa: la última vez que se miró. Con su origen, su evidencia y su fecha.
-- De un aviso legal de un autónomo no se guarda la calle (minimización, docs/05).
CREATE TABLE direcciones (
    empresa_id    INTEGER PRIMARY KEY REFERENCES empresas(id) ON DELETE CASCADE,
    calle         TEXT,
    codigo_postal TEXT,
    municipio     TEXT,                  -- nombre oficial del INE
    provincia     TEXT,
    lat           REAL,
    lon           REAL,
    precision     TEXT CHECK (precision IN ('exacta', 'municipio')),  -- coordenadas de la web o centro del municipio
    metodo        TEXT NOT NULL CHECK (metodo IN ('schema', 'mapa', 'texto')),
    confianza     TEXT,
    evidencia     TEXT,
    url_origen    TEXT,
    notas         TEXT,
    obtenida_en   TEXT NOT NULL
);
