# Radar · instrucciones para Claude Code

Herramienta interna de prospección B2B de Crece: de una lista de empresas (CSV de Google Maps) a contactos verificados y agrupados por potencial. Qué hace y cómo está montado: [README.md](README.md), [docs/00_pipeline.md](docs/00_pipeline.md) y el resto de [docs/](docs/). Estado y decisiones: [CAMBIOS.md](CAMBIOS.md).

Responde siempre en español.

## Reglas que no se negocian

- No copies código, prompts ni archivos de datos de Sellbird (github.com/ethanplusai/sellbird): es AGPL-3.0. Úsalo solo como referencia de qué hacer, nunca de cómo está escrito.
- Respeta robots.txt, el identificador RadarBot y el ritmo de [docs/05_cumplimiento.md](docs/05_cumplimiento.md). Nada de LinkedIn. Google Maps solo lo lee la extensión de Maps (decidido por el usuario el 2026-12-09 con el visto bueno del abogado) y solo la información pública del negocio: nombre, web, dirección, teléfono, tipo de negocio y si está cerrado; nunca reseñas, fotos, horarios ni datos de personas. Las redes sociales solo las lee la extensión de Instagram (decisión del usuario, pendiente del abogado) o una persona en el panel. Excepción decidida por el usuario el 2026-12-09, con el permiso del abogado confirmado por escrito (documento fuera del repo): la Biblioteca de anuncios de Meta (`facebook.com/ads/library`) la lee `radar anuncios-meta` o, desde el 2026-12-10 (decisión del usuario con la confirmación del abogado), la extensión de Meta en el navegador del usuario; van a una empresa cada 10–15 segundos y solo guarda la información pública de los anuncios (estado, fechas, identificador y cifras de alcance e impresiones). Ese permiso cubre que el robots.txt de facebook.com tiene `Disallow: /` para todos los robots; es la única ruta que se visita en contra de robots.txt y no se amplía a ninguna otra de Facebook.
- Ninguna prueba sale a internet ni gasta créditos: fixtures de HTML y respuestas HTTP simuladas (`respx`).
- Para la API de cada proveedor (verificadores, LibreBOR, Hunter, SerpApi), su documentación oficial; no inventes endpoints ni campos.
- Claves solo en `.env` (`.env.example` sin valores). `datos/`, `exportaciones/` y `.env` fuera de git.
- **Pregunta antes de:** instalar Python o cualquier programa del sistema, añadir una dependencia que no esté en [docs/04_arquitectura.md](docs/04_arquitectura.md), gastar créditos reales, borrar archivos o lanzar una ejecución real (webs, BOE, LibreBOR, Hunter, SerpApi, verificadores).
- Windows con PowerShell: los comandos y rutas deben funcionar ahí. Se ejecuta con `.\.venv\Scripts\python.exe -m radar <comando>`: el Control de aplicaciones de Windows bloquea `radar.exe`.
- Código simple y legible, con nombres en español como en los documentos. Cada señal en su función, registrada en el catálogo, con los patrones en YAML (`src/radar/datos/`).

## Cómo trabajar

- Antes de cada commit, revisa los cambios con la skill `code-review` y corrige lo que salga. Anota en [CAMBIOS.md](CAMBIOS.md) lo que cambie el estado o una decisión, y actualiza el documento de `docs/` que toque.
- Git, ramas, PRs e issues: ver «Git y GitHub» más abajo. Nunca hagas push sin que te lo pidan.
- La suite completa tarda unos 15 minutos: lánzala en segundo plano. `pytest tests/test_x.py` para lo que toques.
- Después de cambiar el código o una migración, reinicia el panel (`radar panel`): un panel viejo falla contra la base de datos nueva.
- La extensión de Instagram escribe en `datos/radar.db` mientras lee: no hagas copias ni lecturas largas de la base de datos mientras trabaja.
- Las ampliaciones posibles, sin hacer, están en [docs/06_ampliaciones.md](docs/06_ampliaciones.md): cada una se decide antes con el usuario.

## Git y GitHub

Trabajan dos personas y una no conoce git: **el agente lleva el repo por ella** y, después de cada paso de git, le dice en una o dos frases sencillas qué ha hecho y dónde está (rama, enlace al PR o al issue), sin jerga. Si algo no está claro (cambios que no son tuyos, un conflicto, una rama rara), para y pregunta: nunca lo arregles tirando el trabajo de nadie.

Repositorio `github.com/pablosa1/radar`, rama principal `main`. Para GitHub, la CLI `gh`. No hay CI: las pruebas se pasan en local.

**Al empezar**
1. `git status` y `git fetch origin`. Si hay cambios sin commit que no son de esta sesión, pregunta de quién son antes de tocar nada.
2. Si estás en `main` sin cambios: `git pull --ff-only`.
3. Crea una rama por tarea desde `main` al día: `<persona>/<tema-corto>` (`pablo/filtros-tabla`, `companero/mapa-zonas`) o la `claude/…` que ponga la herramienta. Nunca se trabaja ni se hace commit directamente en `main`.

**Commits**
- Pequeños y de una sola cosa. Mensaje en español: primera línea de 72 caracteres como mucho que diga qué cambia ("Filtros de varios valores en la tabla del lote"); debajo, por qué y lo que haya que saber. Termina con la línea `Co-Authored-By` que indique la herramienta.
- Añade los archivos por su nombre y revisa `git diff --staged` antes del commit. Nunca `git add -A` a ciegas.
- Nunca al repo: `.env`, `datos/`, `exportaciones/`, `.claude/`, claves ni datos personales (CSV de empresas reales, exportaciones).
- Antes del commit: las pruebas de lo que tocas, la skill `code-review` y los documentos al día (CAMBIOS.md y `docs/`).

**Pull requests**
- Solo se sube una rama (`git push -u origin <rama>`) cuando la persona lo pide. Después se abre el PR contra `main` con `gh pr create`: título en español y una descripción con *qué cambia*, *por qué*, *cómo probarlo* (comandos exactos), *migraciones nuevas* y *riesgos o pendientes*. Enlaza el issue con `Closes #N`.
- Antes de pedir la fusión: trae `main` a la rama (`git fetch origin` y `git merge origin/main`, sin rebase en ramas ya subidas), resuelve los conflictos sin perder el trabajo de nadie y vuelve a pasar las pruebas.
- **Migraciones:** si `main` ya tiene una con tu número, renumera la tuya a la siguiente libre (`migrar` salta cualquier número ≤ `user_version`, y una repetida no se aplicaría nunca).
- Fusiona solo cuando la persona lo diga (`gh pr merge --merge --delete-branch`). Después: `git switch main`, `git pull --ff-only` y reinicia el panel si cambió código o migraciones.

**Issues**
- Un bug o una tarea concreta va a un issue (`gh issue create`), en español: qué pasa o qué se quiere, cómo reproducirlo y qué se espera. Etiquetas: `bug`, `mejora`, `decisión` (la tiene que tomar el usuario) o `abogado`; si no existen, pregunta antes de crearlas.
- Lo pendiente del proyecto en general sigue en el README; las ampliaciones, en docs/06.

**Nunca sin que la persona lo pida expresamente:** `git push --force`, `git reset --hard`, `git clean`, `git branch -D`, `git checkout -- <archivo>` o `git restore` sobre cambios ajenos, reescribir el historial de `main`, cerrar issues o PRs de otro, ni fusionar.

**Base de datos:** `datos/radar.db` es local de cada persona y no se comparte por git. Las migraciones se aplican solas al ejecutar Radar; los datos de un lote se pasan con el CSV, no con la base de datos.

## Retomar en una sesión nueva

Lee README.md, CAMBIOS.md (estado actual y decisiones) y los documentos de `docs/` que afecten a lo que toca. Comprueba que el entorno funciona (`pytest` en segundo plano), di en 5 líneas dónde estamos y qué necesitas, y no empieces sin visto bueno.
