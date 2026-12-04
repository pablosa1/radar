# Cambios

## Fase 1 · Base de datos e importación
- **Añadido:** base de datos SQLite con migraciones (`radar iniciar`).
- **Añadido:** `radar importar`: detecta codificación y separador, normaliza dominios, quita duplicados y no duplica al reimportar.
- **Añadido:** lista de exclusión de dominios y emails (`radar exclusiones importar | anadir`).
- **Añadido:** `radar estado`: lista los lotes o resume uno.
- **Añadido:** las webs que son redes o directorios cuentan como "sin web" (`src/radar/datos/plataformas_no_web.yaml`).
- **Modificado:** `.gitignore` solo ignora `datos/` y `exportaciones/` de la raíz.

## Fase 0 · Entorno
- **Añadido:** `pyproject.toml`, estructura de carpetas, `.env.example` y `.gitignore`.
- **Añadido:** línea de comandos con todos los comandos previstos. Se ejecuta con `python -m radar`, porque Windows bloquea `radar.exe`.
