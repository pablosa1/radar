-- Estudio de redes (docs/02_senales.md, apartado "Estudio de redes"; docs/01, paso 7b).
-- Lo anota una persona que mira el perfil público del negocio en su navegador: Radar no visita redes.
-- Solo cifras y fechas de la cuenta del negocio, nunca de sus seguidores. Se conserva el historial:
-- cuenta la última fila de cada empresa y red.
CREATE TABLE redes_revisadas (
    id                 INTEGER PRIMARY KEY,
    empresa_id         INTEGER NOT NULL REFERENCES empresas(id) ON DELETE CASCADE,
    red                TEXT NOT NULL CHECK (red IN ('instagram', 'facebook', 'tiktok')),
    perfil_url         TEXT,                  -- NULL si no tiene perfil en esa red
    tiene_perfil       INTEGER NOT NULL CHECK (tiene_perfil IN (0, 1)),
    ultima_publicacion TEXT,                  -- AAAA-MM-DD
    publicaciones_90d  INTEGER CHECK (publicaciones_90d >= 0),
    videos_90d         INTEGER CHECK (videos_90d >= 0),  -- reels o vídeos
    seguidores         INTEGER CHECK (seguidores >= 0),
    calidad            TEXT CHECK (calidad IN ('buena', 'mejorable', 'pobre')),
    nota               TEXT,
    autor              TEXT,
    revisada_en        TEXT NOT NULL
);
CREATE INDEX idx_redes_revisadas_empresa ON redes_revisadas(empresa_id, red, revisada_en);
