-- Rejilla recursiva de Google Maps (decisión del usuario, 2026-12-10: Maps es la fuente principal y hay que
-- sacarle todas las inmobiliarias de la zona). Una búsqueda cuya lista no llega al final (Maps enseña unas 120,
-- y en una pestaña que no se ve, a menudo solo las 20 primeras) se divide en cuatro con un zoom más: cada una
-- cubre un cuarto de la vista de su madre. Se repite hasta MAX_NIVEL (src/radar/maps.py).
ALTER TABLE maps_busquedas ADD COLUMN padre_id INTEGER REFERENCES maps_busquedas(id);
ALTER TABLE maps_busquedas ADD COLUMN nivel INTEGER NOT NULL DEFAULT 0;
