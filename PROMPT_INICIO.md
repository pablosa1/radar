# Prompts de inicio

## Retomar el proyecto (lo normal a partir de ahora)

Copia esto en una sesión nueva de Claude Code abierta en la carpeta `radar/`:

```
Retomamos Radar. Responde siempre en español.
Lee README.md (puesta en marcha y pendientes), CAMBIOS.md (estado actual y decisiones tomadas), la sección "Reglas que no se negocian" y "Cómo trabajar" del prompt de inicio de más abajo en PROMPT_INICIO.md, y los documentos de docs/ que afecten a la siguiente fase.
Comprueba que el entorno funciona (pytest pasa; la suite completa tarda unos 8 minutos). Dime en 5 líneas dónde estamos, qué toca ahora y qué necesitas de mí. No empieces la fase sin mi visto bueno.
No lances ninguna ejecución real (webs, BOE, LibreBOR, Hunter, verificadores) sin preguntarme. Las ampliaciones posibles están en docs/06_ampliaciones.md.
Al cerrar cada fase: revisa los cambios con la skill code-review, corrige, añade la fase a CAMBIOS.md, haz commit y súbelo.
```

## Empezar desde cero (ya usado para las fases 0 y 1)

Copia el bloque de abajo en una sesión nueva de Claude Code abierta en la carpeta `radar/`.

---

```
Vamos a construir Radar, una herramienta interna en Python para mi agencia de prospección B2B (Crece). Responde siempre en español.

## Contexto
Recibe un CSV con las webs de empresas y, para cada una:
1. Analiza su web con 3 peticiones (portada, robots.txt, sitemap) y detecta señales.
2. Encuentra hasta 2 personas que deciden, leyendo sus páginas públicas (equipo, nosotros, aviso legal).
3. Deduce su email a partir del formato de la empresa y lo verifica con un proveedor (Reoon por defecto).
4. Puntúa en grupos A/B/C según la ficha del cliente y exporta un CSV para Smartlead.
5. Guarda todo en SQLite y lo muestra en un panel local.
No envía emails ni usa IA.

La especificación completa está en la carpeta docs/. Antes de escribir nada, lee en este orden: README.md, docs/01_especificacion.md, docs/02_senales.md, docs/03_decisores_y_emails.md, docs/04_arquitectura.md y docs/05_cumplimiento.md. Esos documentos mandan. Si algo no está claro o se contradice, pregúntame en vez de suponer.

## Reglas que no se negocian
- No copies código, prompts ni archivos de datos de Sellbird (github.com/ethanplusai/sellbird): es AGPL-3.0. Úsalo solo como referencia de qué hacer, nunca de cómo está escrito.
- Respeta robots.txt, usa el identificador RadarBot y el ritmo de docs/05_cumplimiento.md. Nada de LinkedIn, Google Maps ni visitar redes sociales.
- Ninguna prueba sale a internet ni gasta créditos: usa fixtures de HTML y respuestas HTTP simuladas.
- Para la API de cada verificador, consulta su documentación oficial; no inventes endpoints ni campos. Si no puedes consultarla, déjalo preparado detrás de la interfaz y avísame.
- Claves solo en .env (crea .env.example sin valores). datos/, exportaciones/ y .env fuera de git.
- Pregúntame antes de: instalar Python o cualquier programa del sistema, añadir una dependencia que no esté en docs/04_arquitectura.md, gastar créditos reales, o borrar archivos.
- Estoy en Windows con PowerShell: los comandos y rutas deben funcionar ahí.
- Código simple y legible, con nombres en español como en los documentos. Cada señal en su función, registrada en el catálogo, con los patrones en YAML.

## Cómo trabajar
Por fases. Al terminar cada una, para, enséñame qué hiciste, cómo probarlo (comandos exactos) y qué queda pendiente. No empieces la siguiente sin mi visto bueno.

Fase 0. Entorno: comprueba si hay Python 3.12 instalado (si no, dime cómo instalarlo y espera). Crea pyproject.toml, la estructura de carpetas de docs/04_arquitectura.md, .gitignore, .env.example y git init.
Hecho cuando: `radar --help` funciona y `pytest` pasa (aunque haya pocas pruebas).

Fase 1. Base de datos e importación: esquema y migraciones, `radar iniciar`, `radar importar` (detección de separador y codificación, normalización de dominios, duplicados, lotes) y exclusiones.
Hecho cuando: importar un CSV de ejemplo con 10 filas (incluye duplicados, filas sin web y separador `;`) da el resultado esperado y `radar estado` lo resume.

Fase 2. Descarga y perfil: cliente HTTP con robots.txt, ritmo, reintentos y caché; `radar perfil` con los estados de docs/01_especificacion.md y el contenedor de GTM.
Hecho cuando: las pruebas con fixtures cubren cada estado del perfil y una ejecución real con `--limite 5` sobre webs que yo te dé funciona (pregúntame antes de lanzarla).

Fase 3. Señales: catálogo y todas las señales de docs/02_senales.md salvo las de contacto, cada una con evidencia, url_origen y confianza, y al menos una prueba positiva y una negativa.
Hecho cuando: `radar senales` llena la tabla observaciones y un informe por empresa muestra cada señal con su evidencia.

Fase 4. Decisores y email: páginas internas, extracción de personas, nombres españoles, emails publicados y genéricos, formato y candidato.
Hecho cuando: las pruebas de nombres compuestos, partículas, tildes y formatos de email pasan, y `radar decisores` funciona sobre fixtures.

Fase 5. Verificación: interfaz común, Reoon primero y luego ZeroBounce, Hunter y Reacher; estimación previa, --max-creditos, caché de 90 días y registro de créditos.
Hecho cuando: todo funciona con respuestas simuladas. La primera prueba real con créditos la lanzo yo.

Fase 6. Puntuación y exportación: ficha de cliente YAML validada (empieza con clientes/mafix.yaml de docs/04_arquitectura.md), grupos con su motivo, los tres CSV y registro de exportaciones. Comando `radar todo` y `radar olvidar`.
Hecho cuando: ningún email excluido, inválido o sin verificar sale en smartlead.csv (con prueba que lo demuestre).

Fase 7. Panel: FastAPI + Jinja2 en 127.0.0.1 con token, las 6 pantallas de docs/04_arquitectura.md, diseño sobrio en blanco, negro y grises.
Hecho cuando: puedo recorrer un lote, filtrar por señal y grupo, ver la evidencia de cada dato, añadir una exclusión y una revisión manual, y exportar.

Empieza leyendo los documentos. Dime en 5 líneas qué has entendido y cualquier duda o contradicción que veas. Luego arranca la fase 0.
```
