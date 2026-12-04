-- Cabeceras HTTP útiles de cada página (servidor, tecnología...), para detectar herramientas.
ALTER TABLE paginas ADD COLUMN cabeceras_json TEXT;
