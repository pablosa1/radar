-- Análisis de la Biblioteca de anuncios de Meta y modo automático (decididos por el usuario el 2026-12-09).

-- Qué empresas ya se han buscado en la Biblioteca y con qué resultado: así el modo automático sigue por las que
-- faltan y no repite las hechas. Una empresa sin anuncios también queda anotada (es un dato: no anuncia).
CREATE TABLE anuncios_meta_busquedas (
    empresa_id INTEGER PRIMARY KEY REFERENCES empresas(id) ON DELETE CASCADE,
    resultado  TEXT NOT NULL CHECK (resultado IN ('con_anuncios', 'sin_anuncios', 'error')),
    anuncios   INTEGER NOT NULL DEFAULT 0,
    detalle    TEXT,
    intentos   INTEGER NOT NULL DEFAULT 1,   -- errores seguidos: tras 3, la empresa ya no se reintenta sola
    buscada_en TEXT NOT NULL
);

-- Las empresas con anuncios guardados antes de esta tabla ya se buscaron.
INSERT INTO anuncios_meta_busquedas (empresa_id, resultado, anuncios, buscada_en)
SELECT empresa_id, 'con_anuncios', COUNT(*), MAX(visto_en) FROM anuncios_meta GROUP BY empresa_id;

-- Los anuncios cambian la puntuación (señales META_*): que el motor lo sepa (017_motor.sql).
CREATE TRIGGER motor_anuncios_meta_insert AFTER INSERT ON anuncios_meta BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_anuncios_meta_update AFTER UPDATE ON anuncios_meta BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_anuncios_meta_delete AFTER DELETE ON anuncios_meta BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_anuncios_meta_busquedas_insert AFTER INSERT ON anuncios_meta_busquedas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_anuncios_meta_busquedas_update AFTER UPDATE ON anuncios_meta_busquedas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_anuncios_meta_busquedas_delete AFTER DELETE ON anuncios_meta_busquedas BEGIN UPDATE motor SET version = version + 1; END;

-- Modo automático (src/radar/automatico.py): una sola fila. Con `activo`, el panel recorre el lote principal con
-- Meta e Instagram mientras queden empresas sin analizar, barre Google Maps por los municipios grandes de la zona
-- del cliente y fusiona lo nuevo con el lote principal cada `cada` empresas.
CREATE TABLE automatico (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    activo        INTEGER NOT NULL DEFAULT 0,
    lote_id       INTEGER REFERENCES lotes(id) ON DELETE SET NULL,   -- lote principal
    barrido_id    INTEGER REFERENCES lotes(id) ON DELETE SET NULL,   -- lote aparte de lo nuevo de Maps
    consulta      TEXT NOT NULL DEFAULT 'inmobiliaria',              -- tipo de negocio que se busca en Maps
    min_poblacion INTEGER NOT NULL DEFAULT 20000,                    -- municipios «grandes»: desde estos habitantes
    cada          INTEGER NOT NULL DEFAULT 200,                      -- empresas del barrido por fusión
    cambiado_en   TEXT
);
INSERT INTO automatico (id) VALUES (1);

-- Búsquedas de Maps que dieron error: el modo automático las vuelve a poner en cola (hasta 3 veces).
ALTER TABLE maps_busquedas ADD COLUMN intentos INTEGER NOT NULL DEFAULT 0;
