-- Personas de otras fuentes además de la web (docs/03_decisores_y_emails.md, apartado 1b):
-- el CSV de entrada, el BORME (vía LibreBOR) y la búsqueda por dominio de Hunter.
ALTER TABLE personas ADD COLUMN fuente TEXT;    -- web (NULL en las filas anteriores), csv, borme o hunter
ALTER TABLE personas ADD COLUMN detalle TEXT;   -- evidencia de la fuente: cargo en el BORME y desde cuándo...
ALTER TABLE emails ADD COLUMN fuente TEXT;      -- web (NULL en las filas anteriores) o hunter

-- Lo que trae cada fuente externa. `radar decisores` lo junta con lo de la web y elige a quién guardar.
CREATE TABLE candidatos (
    id              INTEGER PRIMARY KEY,
    empresa_id      INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    fuente          TEXT NOT NULL CHECK (fuente IN ('csv', 'borme', 'hunter')),
    nombre_completo TEXT NOT NULL,
    nombre          TEXT NOT NULL,         -- ya separado (el BORME escribe primero los apellidos)
    apellido1       TEXT NOT NULL,
    apellido2       TEXT,
    cargo           TEXT,
    email           TEXT,                  -- solo Hunter
    detalle         TEXT,
    url_origen      TEXT,
    obtenido_en     TEXT NOT NULL
);
CREATE INDEX idx_candidatos_empresa ON candidatos(empresa_id, fuente);

-- Consultas de pago ya hechas, también las que no encontraron nada: no se repiten sin --forzar.
-- Sin datos de personas: solo el NIF, la razón social o el dominio consultado.
CREATE TABLE consultas (
    id            INTEGER PRIMARY KEY,
    empresa_id    INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    servicio      TEXT NOT NULL CHECK (servicio IN ('librebor', 'hunter')),
    consulta      TEXT NOT NULL,
    resultado     TEXT NOT NULL,          -- con_personas, sin_personas, no_encontrada, error
    detalle       TEXT,                   -- p. ej. el formato de email que da Hunter
    lote_id       INTEGER REFERENCES lotes(id) ON DELETE SET NULL,
    consultada_en TEXT NOT NULL
);
CREATE INDEX idx_consultas_empresa ON consultas(empresa_id, servicio);
