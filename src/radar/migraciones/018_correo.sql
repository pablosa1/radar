-- Proveedor de correo de cada dominio, por su registro MX (src/radar/correo.py; docs/06, ampliación 2).
-- Una consulta DNS por dominio, que no toca la web de la empresa. Sirve para no deducir ni verificar emails en
-- dominios que no reciben correo y para separar los formatos aprendidos por proveedor.
CREATE TABLE correo_dominios (
    dominio       TEXT PRIMARY KEY,
    proveedor     TEXT NOT NULL,   -- google, microsoft, un hosting conocido, otro, sin_mx, sin_correo o no_existe
    mx            TEXT,            -- servidores MX, separados por comas, por prioridad
    consultado_en TEXT NOT NULL
);
