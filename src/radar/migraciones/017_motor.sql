-- Motor de la tabla (src/radar/motor.py): cada cambio en los datos de las empresas sube `motor.version`. La
-- puntuación guardada de un lote recuerda con qué versión y con qué ficha se hizo, y se rehace sola en cuanto se
-- lee si ya no es la actual. Así la lista de lotes, el enriquecimiento, la tabla y las exportaciones dicen lo mismo.
CREATE TABLE motor (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL
);
INSERT INTO motor (id, version) VALUES (1, 1);

CREATE TABLE puntuaciones_lote (
    lote_id     INTEGER PRIMARY KEY REFERENCES lotes(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,   -- motor.version al empezar a puntuar
    huella      TEXT NOT NULL,      -- de la ficha y de las reglas de puntuación
    puntuada_en TEXT NOT NULL
);

ALTER TABLE puntuaciones ADD COLUMN contacto TEXT;  -- listo, plan_b, por_verificar, arriesgado, generico, sin_email
ALTER TABLE puntuaciones ADD COLUMN tipo TEXT;      -- tipo de negocio
ALTER TABLE puntuaciones ADD COLUMN puntos INTEGER;

CREATE TRIGGER motor_observaciones_insert AFTER INSERT ON observaciones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_observaciones_update AFTER UPDATE ON observaciones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_observaciones_delete AFTER DELETE ON observaciones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_emails_insert AFTER INSERT ON emails BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_emails_update AFTER UPDATE ON emails BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_emails_delete AFTER DELETE ON emails BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_personas_insert AFTER INSERT ON personas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_personas_update AFTER UPDATE ON personas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_personas_delete AFTER DELETE ON personas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_revisiones_manuales_insert AFTER INSERT ON revisiones_manuales BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_revisiones_manuales_update AFTER UPDATE ON revisiones_manuales BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_revisiones_manuales_delete AFTER DELETE ON revisiones_manuales BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_redes_revisadas_insert AFTER INSERT ON redes_revisadas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_redes_revisadas_update AFTER UPDATE ON redes_revisadas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_redes_revisadas_delete AFTER DELETE ON redes_revisadas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_instagram_lecturas_insert AFTER INSERT ON instagram_lecturas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_instagram_lecturas_update AFTER UPDATE ON instagram_lecturas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_instagram_lecturas_delete AFTER DELETE ON instagram_lecturas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_instagram_candidatos_insert AFTER INSERT ON instagram_candidatos BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_instagram_candidatos_update AFTER UPDATE ON instagram_candidatos BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_instagram_candidatos_delete AFTER DELETE ON instagram_candidatos BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_exclusiones_insert AFTER INSERT ON exclusiones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_exclusiones_update AFTER UPDATE ON exclusiones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_exclusiones_delete AFTER DELETE ON exclusiones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_direcciones_insert AFTER INSERT ON direcciones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_direcciones_update AFTER UPDATE ON direcciones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_direcciones_delete AFTER DELETE ON direcciones BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_lote_empresas_insert AFTER INSERT ON lote_empresas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_lote_empresas_update AFTER UPDATE ON lote_empresas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_lote_empresas_delete AFTER DELETE ON lote_empresas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_empresas_insert AFTER INSERT ON empresas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_empresas_update AFTER UPDATE ON empresas BEGIN UPDATE motor SET version = version + 1; END;
CREATE TRIGGER motor_empresas_delete AFTER DELETE ON empresas BEGIN UPDATE motor SET version = version + 1; END;
