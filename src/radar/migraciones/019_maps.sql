-- Extensión de Google Maps (decidida por el usuario el 2026-12-09 con el visto bueno del abogado; docs/05).
-- Base propia de negocios de Google Maps: uno por ficha (su identificador), sin repetir. Solo información pública
-- del negocio: nombre, enlace, web, teléfono, dirección, tipo, si está cerrado y sus coordenadas. Nada de reseñas,
-- valoraciones, fotos, horarios ni personas.

-- Búsquedas de un tipo de negocio en un punto de una ciudad (Maps solo enseña lo que hay cerca de donde se busca:
-- una ciudad entera se recorre punto a punto). La extensión las hace en orden.
CREATE TABLE maps_busquedas (
    id          INTEGER PRIMARY KEY,
    consulta    TEXT NOT NULL,              -- tipo de negocio: "inmobiliaria"
    ciudad      TEXT NOT NULL,              -- municipio del INE donde se busca
    zona        TEXT NOT NULL,              -- "centro", "3 km al norte"…
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    zoom        INTEGER NOT NULL,
    estado      TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'hecha', 'error')),
    encontrados INTEGER,                    -- negocios en la lista
    nuevos      INTEGER,                    -- de ellos, los que no estaban en la base
    detalle     TEXT,
    creada_en   TEXT NOT NULL,
    hecha_en    TEXT,
    UNIQUE (consulta, lat, lon)
);

CREATE TABLE maps_negocios (
    id          INTEGER PRIMARY KEY,
    id_maps     TEXT NOT NULL UNIQUE,       -- identificador de la ficha (0x…:0x…), sale en su enlace
    nombre      TEXT NOT NULL,
    url         TEXT NOT NULL,              -- enlace a su ficha de Google Maps
    web         TEXT,
    telefono    TEXT,
    direccion   TEXT,
    tipo        TEXT,                       -- el tipo de negocio que pone Maps ("Agencia inmobiliaria")
    estado      TEXT NOT NULL DEFAULT 'abierto'
                CHECK (estado IN ('abierto', 'cerrado_temporal', 'cerrado_definitivo')),
    lat         REAL,
    lon         REAL,
    empresa_id  INTEGER REFERENCES empresas(id) ON DELETE SET NULL,        -- la empresa de Radar, si se sabe
    busqueda_id INTEGER REFERENCES maps_busquedas(id) ON DELETE SET NULL,  -- la primera búsqueda que lo trajo
    ficha_en    TEXT,                       -- cuándo se leyó su ficha entera (con la dirección completa)
    visto_en    TEXT NOT NULL,              -- la última vez que salió
    creado_en   TEXT NOT NULL
);
CREATE INDEX idx_maps_negocios_empresa ON maps_negocios(empresa_id);

-- Empresas de un lote cuya ficha de Maps ya no lleva a ningún negocio: no se vuelve a abrir en cada vuelta.
CREATE TABLE maps_sin_ficha (
    empresa_id INTEGER PRIMARY KEY REFERENCES empresas(id) ON DELETE CASCADE,
    motivo     TEXT NOT NULL,
    mirada_en  TEXT NOT NULL
);

-- Un negocio cerrado definitivamente descarta a su empresa al puntuar: cambia el motor de la tabla (017).
CREATE TRIGGER motor_maps_negocios_insert AFTER INSERT ON maps_negocios WHEN NEW.empresa_id IS NOT NULL
    BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_maps_negocios_update AFTER UPDATE OF estado, empresa_id ON maps_negocios
    BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_maps_negocios_delete AFTER DELETE ON maps_negocios WHEN OLD.empresa_id IS NOT NULL
    BEGIN UPDATE motor SET version = version + 1; END;

-- direcciones: método 'maps' (la dirección de su ficha de Google Maps, con sus coordenadas exactas).
CREATE TABLE direcciones_nueva (
    empresa_id    INTEGER PRIMARY KEY REFERENCES empresas(id) ON DELETE CASCADE,
    calle         TEXT,
    codigo_postal TEXT,
    municipio     TEXT,
    provincia     TEXT,
    lat           REAL,
    lon           REAL,
    precision     TEXT CHECK (precision IN ('exacta', 'municipio')),
    metodo        TEXT NOT NULL CHECK (metodo IN ('schema', 'mapa', 'texto', 'maps')),
    confianza     TEXT,
    evidencia     TEXT,
    url_origen    TEXT,
    notas         TEXT,
    obtenida_en   TEXT NOT NULL
);
INSERT INTO direcciones_nueva SELECT * FROM direcciones;
DROP TABLE direcciones;
ALTER TABLE direcciones_nueva RENAME TO direcciones;
CREATE TRIGGER motor_direcciones_insert AFTER INSERT ON direcciones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_direcciones_update AFTER UPDATE ON direcciones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_direcciones_delete AFTER DELETE ON direcciones BEGIN UPDATE motor SET version = version + 1; END;

-- webs_buscadas: método 'maps' (la web que pone su ficha de Google Maps).
CREATE TABLE webs_buscadas_nueva (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    dominio     TEXT NOT NULL,
    resultado   TEXT NOT NULL,
    confianza   TEXT,
    detalle     TEXT,
    metodo      TEXT NOT NULL CHECK (metodo IN ('nombre', 'buscador', 'manual', 'instagram', 'maps')),
    buscada_en  TEXT NOT NULL,
    url         TEXT
);
INSERT INTO webs_buscadas_nueva SELECT * FROM webs_buscadas;
DROP TABLE webs_buscadas;
ALTER TABLE webs_buscadas_nueva RENAME TO webs_buscadas;
CREATE INDEX idx_webs_buscadas_empresa ON webs_buscadas(empresa_id, buscada_en);
