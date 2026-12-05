-- Datos de la empresa que pueden venir en el CSV: provincia, código postal y empleados (texto tal cual,
-- p. ej. "6-10"). La provincia efectiva se calcula al puntuar (src/radar/zonas.py).
ALTER TABLE empresas ADD COLUMN provincia TEXT;
ALTER TABLE empresas ADD COLUMN codigo_postal TEXT;
ALTER TABLE empresas ADD COLUMN empleados TEXT;
