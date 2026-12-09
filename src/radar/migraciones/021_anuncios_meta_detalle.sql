-- Biblioteca de anuncios de Meta: anunciante y texto de cada anuncio, y el desglose de su alcance en la UE por
-- ubicación, edad y sexo (docs/08). Solo anuncios cuyo anunciante es la empresa.

ALTER TABLE anuncios_meta ADD COLUMN anunciante TEXT;   -- la página que paga el anuncio, como sale en la búsqueda
ALTER TABLE anuncios_meta ADD COLUMN texto TEXT;        -- el texto del anuncio tal como lo muestra su tarjeta

-- «Alcance por ubicación, edad y sexo»: una fila por combinación que muestra Meta.
CREATE TABLE anuncios_meta_segmentos (
    id            INTEGER PRIMARY KEY,
    anuncio_id    INTEGER NOT NULL REFERENCES anuncios_meta(id) ON DELETE CASCADE,
    ubicacion     TEXT NOT NULL,      -- «España», «Alicante, España»…
    rango_edad    TEXT NOT NULL,      -- «18-24», «65+»…
    sexo          TEXT NOT NULL,      -- «Hombre», «Mujer», «Desconocido»
    alcance       INTEGER,            -- número exacto; NULL si Meta lo muestra como rango
    alcance_texto TEXT NOT NULL       -- tal como sale en la página
);

CREATE INDEX idx_anuncios_meta_segmentos_anuncio ON anuncios_meta_segmentos (anuncio_id);
