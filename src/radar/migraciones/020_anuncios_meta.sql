-- Biblioteca de anuncios de Meta (decidida por el usuario el 2026-12-09, con el permiso del abogado confirmado por
-- escrito; docs/05). Solo información pública de cada anuncio: estado, fechas, identificador de la biblioteca y las
-- cifras de la sección «Transparencia de la UE». Nada de texto de la marca ni de personas.

CREATE TABLE anuncios_meta (
    id               INTEGER PRIMARY KEY,
    empresa_id       INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    biblioteca_id    TEXT NOT NULL UNIQUE,   -- «Identificador de la biblioteca», sale en cada anuncio
    estado           TEXT NOT NULL CHECK (estado IN ('activo', 'inactivo')),
    inicio           TEXT,                   -- fecha de inicio (AAAA-MM-DD)
    fin              TEXT,                   -- fecha de fin, si ya no se muestra
    transparencia_ue INTEGER NOT NULL DEFAULT 0,  -- 1 si el anuncio tiene la sección «Transparencia de la UE»
    alcance_ue       TEXT,                   -- tal como lo muestra Meta («23.550» o un rango)
    impresiones_ue   TEXT,                   -- idem, si la sección las trae
    visto_en         TEXT NOT NULL
);

CREATE INDEX idx_anuncios_meta_empresa ON anuncios_meta (empresa_id);
