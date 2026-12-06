-- Plan B (docs/01, apartado 9): a quién iba dirigida cada fila exportada, también cuando el email es el
-- genérico de la empresa (smartlead_generico.csv). Así no se escribe dos veces a la misma persona por
-- dos caminos, y `radar olvidar` con el genérico sabe a quién se nombró.
ALTER TABLE exportaciones ADD COLUMN persona_id INTEGER REFERENCES personas(id) ON DELETE SET NULL;
UPDATE exportaciones SET persona_id = (SELECT m.persona_id FROM emails m WHERE m.id = exportaciones.email_id);
