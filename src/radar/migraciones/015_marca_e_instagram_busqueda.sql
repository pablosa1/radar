-- Empresas sin web propia (decidido por el usuario el 2026-12-07):
-- 1. Web de su marca: una oficina de franquicia o cadena (p. ej. Solvia) no tiene web propia; usa la de su
--    marca, que puede ser también la web de otra empresa del lote. Se guarda la página de su oficina, sin
--    perfilarla (daría los decisores y emails de la central).
-- 2. Búsqueda de su Instagram por el nombre, con la extensión de Instagram: las cuentas que encajan con el
--    nombre quedan propuestas; se confirman solas si su teléfono sale en el perfil, o a mano en el panel.
ALTER TABLE empresas ADD COLUMN web_marca TEXT;   -- URL de la página de su oficina en la web de su marca

-- webs_buscadas: método 'instagram' (la web que enlaza su Instagram) y la URL exacta de la página probada.
CREATE TABLE webs_buscadas_nueva (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    dominio     TEXT NOT NULL,
    resultado   TEXT NOT NULL,   -- encontrada, por_confirmar, no_coincide, no_existe, sin_respuesta, robots, aparcada,
                                 -- rechazada, marca (web de su marca); con el buscador también consulta y error
    confianza   TEXT,
    detalle     TEXT,
    metodo      TEXT NOT NULL CHECK (metodo IN ('nombre', 'buscador', 'manual', 'instagram')),
    buscada_en  TEXT NOT NULL,
    url         TEXT             -- la página que coincide, si no es la portada (p. ej. la de su oficina)
);
INSERT INTO webs_buscadas_nueva (id, empresa_id, dominio, resultado, confianza, detalle, metodo, buscada_en)
    SELECT id, empresa_id, dominio, resultado, confianza, detalle, metodo, buscada_en FROM webs_buscadas;
DROP TABLE webs_buscadas;
ALTER TABLE webs_buscadas_nueva RENAME TO webs_buscadas;
CREATE INDEX idx_webs_buscadas_empresa ON webs_buscadas(empresa_id, buscada_en);

-- Cada búsqueda de Instagram por el nombre (una por empresa, salvo que se repita a mano).
CREATE TABLE instagram_busquedas (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    consulta    TEXT NOT NULL,
    cuentas     INTEGER NOT NULL,   -- cuentas que salieron en la búsqueda
    encajan     INTEGER NOT NULL,   -- de ellas, las que encajan con el nombre
    buscada_en  TEXT NOT NULL
);
CREATE INDEX idx_instagram_busquedas_empresa ON instagram_busquedas(empresa_id);

-- Cuentas de Instagram que encajan con el nombre de una empresa (solo esas: nada de las demás).
CREATE TABLE instagram_candidatos (
    id          INTEGER PRIMARY KEY,
    empresa_id  INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    usuario     TEXT NOT NULL,
    nombre      TEXT,               -- nombre de la cuenta
    resultado   TEXT NOT NULL CHECK (resultado IN ('propuesta', 'confirmada', 'descartada')),
    detalle     TEXT,
    creado_en   TEXT NOT NULL,
    UNIQUE (empresa_id, usuario)
);
