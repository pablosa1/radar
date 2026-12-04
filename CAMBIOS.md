# Cambios

## Estado actual

- **Hecho:** fases 0 y 1.
- **Siguiente:** fase 2, descarga y perfil (ver PROMPT_INICIO.md). Antes hace falta la URL de contacto del identificador y 5 webs reales de prueba (README, "Pendiente de decidir").

## Decisiones tomadas

No están en los documentos de `docs/`. No cambiarlas sin hablarlo.

- **Exclusiones:** no se guardan en la empresa. Se calculan cruzando la tabla `exclusiones` cada vez. Una exclusión de dominio cubre sus subdominios.
- **Webs que son redes o directorios** (Instagram, TheFork, Google…): la fila cuenta como `sin_web`. La lista está en `src/radar/datos/plataformas_no_web.yaml`.
- **Filas sin web:** empresa con `dominio` vacío, reconocida por su fila original para no duplicarla al reimportar.
- **Dominios con tildes:** se guardan siempre en Unicode (`cañabar.es`), aunque lleguen en punycode (`xn--…`).
- **Columna `web`:** también se reconoce si se llama `url`, `website`, `página web` o `sitio web`.
- **`--cliente`:** aún no se comprueba que exista la ficha. Se hará en la fase 6.
- **Proceso:** cada fase se revisa con la skill `code-review` antes del commit y se anota aquí.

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
