# 04. Arquitectura

## Stack

| Pieza | Elección | Por qué |
| --- | --- | --- |
| Lenguaje | Python 3.12 | Lo más sencillo para descargar y analizar webs; funciona en Windows |
| Peticiones HTTP | `httpx` (asíncrono) | Concurrencia controlada, tiempos de espera, redirecciones |
| Análisis HTML | `beautifulsoup4` + `lxml` | Tolerante con HTML mal formado, muy conocido |
| robots.txt | `urllib.robotparser` (librería estándar) o `protego` si hace falta soporte de comodines | Respetar robots.txt es obligatorio |
| Base de datos | SQLite con `sqlite3` de la librería estándar | Un solo archivo, sin servidor |
| Configuración | `pydantic` + `PyYAML` | Validar la ficha del cliente y dar errores claros |
| Línea de comandos | `typer` | Comandos y ayuda en pocas líneas |
| Panel | `FastAPI` + plantillas `Jinja2` + HTML/CSS sin compilación, servido con `uvicorn` | Sin Node ni paso de build |
| Pruebas | `pytest` + `respx` para simular HTTP | Pruebas sin internet |
| Entorno | `uv` o `venv` + `pip`, con `pyproject.toml` | Instalación reproducible |

Sin Playwright ni navegador en la versión 1. Las webs que solo se ven con JavaScript (Wix, algunas de Squarespace) dan menos datos, y se marcan con el aviso `web_js`.

## Estructura de carpetas

```
radar/
├─ pyproject.toml
├─ .env.example            # claves de verificadores (sin valores reales)
├─ .gitignore              # .env, datos/, exportaciones/
├─ README.md
├─ docs/
├─ clientes/
│  └─ mafix.yaml           # ficha del cliente
├─ datos/                  # radar.db y caché (no se sube a git)
├─ exportaciones/
├─ src/radar/
│  ├─ cli.py               # comandos
│  ├─ config.py            # ajustes generales + carga de la ficha
│  ├─ db.py                # conexión, esquema y migraciones
│  ├─ importar.py          # CSV → empresas y lote
│  ├─ dominios.py          # normalización de dominios
│  ├─ exclusion.py         # lista de exclusión central
│  ├─ descarga/
│  │  ├─ cliente.py        # httpx, límites, reintentos, User-Agent
│  │  ├─ robots.py
│  │  └─ cache.py          # páginas guardadas con fecha y hash
│  ├─ perfil.py            # 3 peticiones + GTM
│  ├─ senales/
│  │  ├─ catalogo.py       # registro de señales
│  │  ├─ presencia.py
│  │  ├─ publicidad.py
│  │  ├─ redes.py
│  │  ├─ empleo.py
│  │  └─ descarte.py
│  ├─ decisores.py
│  ├─ nombres.py           # nombres y apellidos españoles
│  ├─ emails.py            # extracción, genéricos, formato y candidatos
│  ├─ verificadores/
│  │  ├─ base.py
│  │  ├─ reoon.py
│  │  ├─ zerobounce.py
│  │  ├─ hunter.py
│  │  └─ reacher.py
│  ├─ puntuacion.py
│  ├─ exportar.py
│  ├─ datos/               # YAML de patrones: tecnologías, cargos, nombres, genéricos, frases de agencia
│  └─ panel/
│     ├─ app.py
│     ├─ templates/
│     └─ static/
└─ tests/
   ├─ fixtures/            # HTML, robots.txt y sitemaps reales guardados
   └─ test_*.py
```

## Base de datos

Principio, igual que en Sellbird: **cada dato es una fila con su origen y su fecha**. Los datos de empresa se comparten entre clientes; la puntuación es de cada cliente.

```sql
lotes(id, nombre, cliente, archivo_origen, creado_en)

empresas(id, dominio UNIQUE, nombre, municipio, sector, telefono, fuente,
         extra_json, estado_perfil, perfil_en, creado_en)

lote_empresas(lote_id, empresa_id, fila_original_json,
              PRIMARY KEY(lote_id, empresa_id))

paginas(id, empresa_id, url, tipo,            -- portada, robots, sitemap, gtm, equipo, aviso_legal...
        estado_http, descargada_en, hash, ruta_cache)

observaciones(id, empresa_id, senal, valor_json, evidencia, url_origen,
              confianza, observada_en)
              -- se conserva el historial; la vista "senales_actuales" toma la última por señal

personas(id, empresa_id, nombre_completo, nombre, apellido1, apellido2,
         cargo, prioridad_cargo, es_probable_dueno, metodo_extraccion,
         confianza, url_origen, extraida_en)

emails(id, empresa_id, persona_id NULL, email UNIQUE, tipo,  -- personal | generico
       origen,                                                -- publicado | deducido
       patron, estado_verificacion, verificador, verificado_en, detalle)

creditos(id, verificador, email_id, cantidad, lote_id, gastado_en)

exclusiones(id, tipo, valor, motivo, origen, creada_en)      -- tipo: dominio | email

puntuaciones(lote_id, empresa_id, cliente, grupo, motivo, puntuada_en,
             PRIMARY KEY(lote_id, empresa_id))

revisiones_manuales(id, empresa_id, campo, valor, nota, autor, revisada_en)

exportaciones(id, lote_id, archivo, email_id, exportada_en)

ejecuciones(id, fase, lote_id, inicio, fin, procesadas, errores, resumen_json)
```

Las migraciones son archivos SQL numerados (`001_inicial.sql`, …) aplicados al arrancar, con la versión guardada en `PRAGMA user_version`.

## Ficha del cliente

Un archivo YAML por cliente en `clientes/`. Ejemplo para Mafix (valores provisionales hasta la entrevista):

```yaml
cliente: mafix
nombre: Mafix Studios
oferta: Gestión de redes sociales y Meta Ads por cuota mensual, con contenido (fotos y reels)

senales_clave:            # cualquiera de estas → grupo A
  - RUNNING_META_ADS
  - RUNNING_GOOGLE_ADS
  - HIRING_ROLE
  - revision_manual:redes_abandonadas

senales_apoyo:            # se muestran y se exportan, no cambian el grupo
  - SIN_VIDEO
  - BLOG_STALE
  - COPYRIGHT_ANTIGUO
  - SIN_INSTAGRAM
  - NO_ONLINE_BOOKING
  - INCUMBENT_AGENCY

descartar_si:
  - ES_COMPETIDOR
  - NO_WEBSITE

palabras_competidor: [agencia de marketing, marketing digital, social media, community manager, agencia de publicidad]
palabras_vacante:    [community manager, marketing, redes sociales, social media, contenido, fotógrafo, diseñador]

cargos_preferidos:        # orden de prioridad
  - [propietario, propietaria, dueño, dueña, fundador, fundadora, socio, socia, gerente, ceo, director general, directora general]
  - [marketing, comunicación, redes sociales]
  - [chef ejecutivo, director de sala, directora de sala, director de operaciones]

max_personas_por_empresa: 2
exportar_grupos: [A, B]
aceptar_arriesgados: false
municipios: [Murcia]      # vacío = sin filtro
```

## Comandos

```
radar iniciar                               # crea datos/radar.db y aplica migraciones
radar importar empresas.csv --cliente mafix --lote murcia-hosteleria-01
radar exclusiones importar exclusiones.csv  # columnas: tipo, valor, motivo
radar exclusiones anadir dominio ejemplo.es --motivo "pidió baja"
radar perfil --lote murcia-hosteleria-01
radar senales --lote murcia-hosteleria-01
radar decisores --lote murcia-hosteleria-01
radar verificar --lote murcia-hosteleria-01 --verificador reoon --max-creditos 100
radar puntuar --lote murcia-hosteleria-01
radar exportar --lote murcia-hosteleria-01
radar todo --lote murcia-hosteleria-01 --max-creditos 100   # todas las fases en orden
radar estado --lote murcia-hosteleria-01                   # resumen de cada fase
radar olvidar --email persona@ejemplo.es                    # borra a una persona (derecho de supresión)
radar panel                                                 # abre el panel en 127.0.0.1
```

Todas las fases admiten `--limite N` (procesar solo N empresas) y `--forzar` (ignorar la caché).

## Panel local

- Solo escucha en `127.0.0.1`, con un token aleatorio en la URL, como Sellbird.
- Solo lectura, salvo exclusiones y revisiones manuales.

Pantallas:

1. **Lotes**: lista con el avance de cada fase, créditos gastados y número de empresas por grupo.
2. **Empresas del lote**: tabla con filtros por grupo, señal, estado del email y municipio. Columnas: nombre, dominio, grupo, señales clave (etiquetas), persona, email y estado.
3. **Ficha de empresa**: todas las señales con su evidencia y un enlace a la URL de origen, personas, emails, historial y formulario de revisión manual (redes abandonadas, anuncios activos, apertura reciente).
4. **Exclusiones**: buscar, añadir e importar.
5. **Créditos**: gasto por verificador y por lote.
6. **Exportar**: botón por lote que genera los tres CSV.

Diseño: sobrio, en blanco, negro y grises, en la línea de la web de Crece. Tablas legibles, sin adornos.

## Pruebas

- Pruebas unitarias por señal, con HTML real guardado en `tests/fixtures/` (al menos un positivo y un negativo por señal).
- Pruebas de nombres españoles y formatos de email con casos difíciles: nombres compuestos, partículas, tildes y "ñ".
- Verificadores probados con respuestas simuladas. **Ninguna prueba gasta créditos ni sale a internet.**
- Una prueba de punta a punta con 5 empresas ficticias servidas desde HTML local.
