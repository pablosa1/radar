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
| Registro MX | `dnspython` (licencia ISC) | Python no trae consulta de MX: proveedor de correo de cada dominio (docs/06, ampliación 2; aprobado el 2026-12-08) |
| Navegador (opcional) | `playwright` + Chromium, extra `navegador` de `pyproject.toml` | Solo `radar renderizar`: las webs hechas con JavaScript (docs/06, ampliación 8; aprobado el 2026-12-08). Cientos de MB: `pip install -e .[navegador]` y `python -m playwright install chromium` |
| Entorno | `uv` o `venv` + `pip`, con `pyproject.toml` | Instalación reproducible |

Las webs que solo se ven con JavaScript (Wix, algunas de Squarespace) dan menos datos y se marcan con la señal `WEB_JS`. Desde el 2026-12-08, `radar renderizar` las abre con Chromium sin ventana (solo esas) y guarda lo que pintan como una portada nueva, marcada con la cabecera `x-radar-navegador`; las señales y `radar decisores` leen esa. Repetir `radar perfil --forzar` la deja sin pintar.

## Estructura de carpetas

```
radar/
├─ pyproject.toml
├─ .env.example            # claves (sin valores reales)
├─ .gitignore              # .env, datos/, exportaciones/
├─ README.md · CAMBIOS.md · CLAUDE.md
├─ docs/                   # 00_pipeline.md (esquema) y 01–06
├─ clientes/
│  └─ mafix.yaml           # ficha del cliente
├─ datos/                  # radar.db (en modo WAL: con radar.db-wal y radar.db-shm), caché de páginas, token de la extensión (no se sube a git)
├─ exportaciones/          # CSV de cada lote (no se sube a git)
├─ extension-instagram/    # extensión de Chrome/Edge que lee Instagram (ver más abajo)
├─ scripts/
│  ├─ generar_datos_geo.mjs  # genera municipios.csv y provincias.json una vez (npm); Radar no depende de npm
│  ├─ generar_poblacion.py   # genera poblacion_municipios.csv desde una consulta de Wikidata (una vez)
│  └─ arranque_windows.ps1   # tarea de Windows que abre Radar al iniciar sesión (o -Quitar)
├─ src/radar/
│  ├─ cli.py               # comandos (typer)
│  ├─ config.py            # rutas, .env y carga de la ficha
│  ├─ ficha.py             # validación de la ficha del cliente (pydantic)
│  ├─ db.py                # conexión y migraciones
│  ├─ migraciones/         # 001_inicial.sql … 017_motor.sql
│  ├─ errores.py           # ErrorRadar: errores que se explican al usuario
│  ├─ csv_entrada.py       # lectura de CSV (separador y codificación)
│  ├─ importar.py          # CSV → empresas y lote
│  ├─ dominios.py          # normalización de dominios, redes y directorios
│  ├─ exclusion.py         # lista de exclusión central
│  ├─ buscar_web.py        # web de las empresas sin web (nombre, SerpApi, web de su marca)
│  ├─ descarga/
│  │  ├─ cliente.py        # httpx, límites, reintentos, User-Agent
│  │  ├─ robots.py
│  │  └─ cache.py          # páginas guardadas con fecha y hash
│  ├─ perfil.py            # portada, robots.txt, sitemap y GTM; redirección a su dominio nuevo
│  ├─ senales/
│  │  ├─ catalogo.py       # registro de señales
│  │  ├─ contexto.py       # lo descargado de una empresa, para las señales
│  │  ├─ ejecucion.py      # radar senales
│  │  ├─ informe.py        # radar informe
│  │  ├─ presencia.py · publicidad.py · redes.py · empleo.py
│  │  ├─ descarte.py       # tipo de negocio y sector
│  │  ├─ contacto.py       # señales de contacto (las calcula radar decisores)
│  │  ├─ estudio.py        # señales del estudio de redes (las anota una persona)
│  │  ├─ instagram.py      # señales de las métricas de Instagram (se calculan al puntuar)
│  │  └─ meta.py           # señales de la Biblioteca de anuncios de Meta (se calculan al puntuar)
│  ├─ tipo_negocio.py      # tipo de negocio por puntos (nombre, CSV, dominio, portada)
│  ├─ decisores.py
│  ├─ nombres.py           # nombres y apellidos españoles
│  ├─ emails.py            # extracción, genéricos, formato y candidatos
│  ├─ fuentes/             # otras fuentes de quien decide (docs/03, apartado 1b) y SerpApi
│  │  ├─ cliente.py        # HTTP común: reintentos, tiempo agotado, la clave nunca en un mensaje
│  │  ├─ librebor.py       # API de LibreBOR (BORME): por NIF, por slug, búsqueda y saldo
│  │  ├─ borme.py          # qué cargos deciden y qué sociedad es la buscada
│  │  ├─ boe.py            # índice propio del BORME con los datos abiertos del BOE (gratis)
│  │  ├─ hunter.py         # búsqueda por dominio de Hunter
│  │  ├─ serpapi.py        # búsqueda de webs con SerpApi (buscar_web --buscador)
│  │  └─ ejecucion.py      # plan, tope de créditos, consultas y reparto con decisores.reprocesar
│  ├─ verificacion.py      # radar verificar: plan, tope, caché y plan B
│  ├─ verificadores/
│  │  ├─ base.py
│  │  ├─ reoon.py · zerobounce.py · hunter.py · reacher.py
│  ├─ estudio_redes.py     # cola, formulario y señales del estudio de redes
│  ├─ instagram_extension.py  # cola de la extensión y comprobación de lo que manda
│  ├─ instagram_busqueda.py   # cuentas encontradas por el nombre
│  ├─ instagram_metricas.py   # métricas de cada cuenta y medianas del lote
│  ├─ meta_metricas.py        # métricas de los anuncios de Meta de cada empresa y medianas del lote
│  ├─ automatico.py           # modo automático: Meta, barrido de Maps, tandas al lote principal y orden a las extensiones
│  ├─ fusion.py               # fusionar lotes del mismo cliente
│  ├─ direcciones.py       # dirección física con lo ya descargado (docs/03, apartado 5)
│  ├─ geo.py               # municipios, códigos postales y centroides (INE/IGN), sin red
│  ├─ zonas.py             # provincia de cada empresa, para las zonas de servicio
│  ├─ puntuacion.py        # grupo, contacto, tipo, servicio y plan B
│  ├─ motor.py             # puntuación guardada siempre al día (migración 017)
│  ├─ estado.py            # radar estado y la lista de lotes
│  ├─ enriquecimiento.py   # todo el pipeline desde el panel, con lo que cambia en cada paso
│  ├─ exportar.py
│  ├─ olvidar.py           # radar olvidar (derecho de supresión)
│  ├─ datos/               # YAML de patrones: tecnologías, cargos, nombres, genéricos, tipos de negocio,
│  │                       # webs aparcadas, plataformas; municipios.csv (INE/IGN)
│  └─ panel/
│     ├─ app.py            # rutas, seguridad (token, origen) y API de la extensión
│     ├─ datos.py          # consultas de cada pantalla
│     ├─ templates/
│     └─ static/           # radar.css, mapa.js + provincias.json (IGN), filtros.js, enriquecer.js
└─ tests/
   ├─ fixtures/            # HTML inventado que imita casos reales (sin datos personales)
   └─ test_*.py
```

## Base de datos

Principio, igual que en Sellbird: **cada dato es una fila con su origen y su fecha**. Los datos de empresa se comparten entre clientes; la puntuación es de cada cliente.

```sql
lotes(id, nombre, cliente, archivo_origen, creado_en)

empresas(id, dominio UNIQUE, nombre, municipio, sector, telefono, fuente,
         provincia, codigo_postal, empleados, extra_json, estado_perfil, perfil_en, perfil_detalle, creado_en)

lote_empresas(lote_id, empresa_id, fila_original_json,
              PRIMARY KEY(lote_id, empresa_id))

paginas(id, empresa_id, url, tipo,            -- portada, robots, sitemap, gtm, equipo, aviso_legal...
        estado_http, descargada_en, hash, ruta_cache)

observaciones(id, empresa_id, senal, valor_json, evidencia, url_origen,
              confianza, observada_en)
              -- se conserva el historial; la vista "senales_actuales" toma la última por señal

personas(id, empresa_id, nombre_completo, nombre, apellido1, apellido2,
         cargo, prioridad_cargo, es_probable_dueno, metodo_extraccion,
         confianza, url_origen, extraida_en,
         fuente,                                     -- web (NULL en filas antiguas), csv, borme, hunter
         detalle)                                    -- evidencia de la fuente

emails(id, empresa_id, persona_id NULL, email UNIQUE, tipo,  -- personal | generico
       origen,                                                -- publicado | deducido
       patron, estado_verificacion, verificador, verificado_en, detalle,
       fuente)                                                -- web | hunter (NULL si es deducido)

candidatos(id, empresa_id, fuente,                  -- csv | borme | hunter
           nombre_completo, nombre, apellido1, apellido2, cargo,
           email, detalle, url_origen, obtenido_en)  -- lo que trae cada fuente; decisores lo junta

consultas(id, empresa_id, servicio,                 -- librebor | hunter | boe
          consulta, resultado, detalle, lote_id, consultada_en)
          -- consultas de pago ya hechas: no se repiten sin --forzar (las de boe "no encontrada"
          -- se repiten siempre: son gratis y el índice crece)

-- Índice propio del BORME: solo sociedades, ningún nombre de persona
borme_documentos(id, fecha, provincia, url_html, url_pdf, estado, indexado_en)  -- indexado | robots
borme_revisados(fecha, provincia, revisado_en)              -- días ya mirados (reanudar)
borme_sociedades(hoja, provincia, nombre, extinguida, ultima_fecha)   -- hoja registral: MU-112795
borme_nombres(clave, hoja)                                  -- razón social actual y anteriores
borme_apariciones(documento, numero, hoja, cargos)          -- anuncios; cargos = trae nombramientos o ceses

creditos(id, verificador, email_id, cantidad, lote_id, gastado_en)
          -- verificador: reoon, zerobounce, hunter, reacher, librebor o hunter-dominio

exclusiones(id, tipo, valor, motivo, origen, creada_en)      -- tipo: dominio | email

puntuaciones(lote_id, empresa_id, cliente, grupo, motivo, puntuada_en,
             contacto, tipo, puntos,                -- contacto: listo | plan_b | por_verificar | arriesgado | generico | sin_email
             PRIMARY KEY(lote_id, empresa_id))
puntuaciones_lote(lote_id PK, version, huella, puntuada_en)  -- con qué versión del motor y qué ficha se puntuó
motor(id = 1, version)                               -- la suben disparadores con cada cambio de los datos

revisiones_manuales(id, empresa_id, campo, valor, nota, autor, revisada_en)

redes_revisadas(id, empresa_id, red,                -- instagram | facebook | tiktok
                perfil_url, tiene_perfil, ultima_publicacion, publicaciones_90d,
                videos_90d, seguidores, calidad,    -- buena | mejorable | pobre
                nota, autor, revisada_en)           -- estudio de redes a mano (docs/02); cuenta la última de cada red

webs_buscadas(id, empresa_id, dominio, resultado,   -- encontrada | por_confirmar | marca | no_coincide | no_existe | ...
              confianza, detalle, metodo, buscada_en,  -- metodo: nombre, buscador (SerpApi), manual (panel) o instagram
              url)                                     -- la página que coincide si no es la portada (la de su oficina)

instagram_lecturas(id, empresa_id, usuario,        -- lo que lee la extensión de Instagram
                   resultado, detalle, leida_en,    -- resultado: leida | privada | no_existe
                   datos_json)                      -- cifras de la cuenta y de sus publicaciones (métricas de la ficha)

instagram_busquedas(id, empresa_id, consulta, cuentas, encajan, buscada_en)  -- búsquedas por el nombre (extensión)
instagram_candidatos(id, empresa_id, usuario, nombre,  -- solo las cuentas que encajan con el nombre
                     resultado, detalle, creado_en)    -- resultado: propuesta | confirmada | descartada

exportaciones(id, lote_id, archivo, email_id, exportada_en,
              persona_id)                            -- a quién iba (también con el genérico del plan B)

direcciones(empresa_id PK, calle, codigo_postal, municipio, provincia, lat, lon,
            precision,                               -- exacta (coordenadas de su web) | municipio (centro del término)
            metodo, confianza, evidencia, url_origen, notas, obtenida_en)   -- schema | mapa | texto | maps; una por empresa

maps_busquedas(id, consulta, ciudad, zona, lat, lon, zoom,  -- un tipo de negocio en un punto de una ciudad
               estado, encontrados, nuevos, detalle,      -- estado: pendiente | hecha | error
               creada_en, hecha_en)
maps_negocios(id, id_maps UNIQUE, nombre, url, web,       -- base propia de Google Maps: uno por ficha (0x…:0x…)
              telefono, direccion, tipo, estado,          -- estado: abierto | cerrado_temporal | cerrado_definitivo
              lat, lon, empresa_id, busqueda_id,          -- empresa_id: la de Radar, si ya está (ficha, web o teléfono)
              ficha_en, visto_en, creado_en)
maps_sin_ficha(empresa_id PK, motivo, mirada_en)          -- su enlace de Maps ya no lleva a ningún negocio
anuncios_meta_busquedas(empresa_id PK, resultado, anuncios, detalle, intentos, buscada_en)
                                            -- empresas ya buscadas en la Biblioteca de Meta (con, sin anuncios o error)
automatico(id = 1, activo, lote_id, barrido_id, consulta, min_poblacion, cada, cambiado_en, por_enriquecer)  -- modo automático (barrido_id, sin uso desde la 023)

ejecuciones(id, fase, lote_id, inicio, fin, procesadas, errores, resumen_json)
```

Las migraciones son archivos SQL numerados (`001_inicial.sql`, …) aplicados al arrancar, con la versión guardada en `PRAGMA user_version`. La `005_fuentes_personas.sql` añade `candidatos`, `consultas` y las columnas `fuente` y `detalle`; la `006_indice_borme.sql`, las tablas `borme_*` y el servicio `boe`; la `007_exportar_persona.sql`, `exportaciones.persona_id`; la `009_buscar_web.sql`, `empresas.sin_web_origen` (por qué la fila no traía web: señal `SIN_WEB_MAPS`), `empresas.web_encontrada` y la tabla `webs_buscadas`; la `010_buscador.sql` admite el método `buscador` (SerpApi; su gasto va a `creditos` como `serpapi`); las `011` a `013` crearon y cambiaron `instagram_api` (la API oficial de Instagram, que se quitó el mismo día) y la `014_instagram_lecturas.sql` la sustituye por `instagram_lecturas`, solo con lo leído por la extensión; la `015_marca_e_instagram_busqueda.sql` añade `empresas.web_marca` (sin web propia: la página de su oficina en la web de su marca), `webs_buscadas.url` y el método `instagram`, e `instagram_busquedas` e `instagram_candidatos`; la `016_direcciones.sql`, la tabla `direcciones` (era la 009 en su rama; se renumeró al integrarla); la `018_correo.sql`, `correo_dominios` (proveedor de correo de cada dominio por su MX, guardado 90 días: src/radar/correo.py); la `019_maps.sql`, la extensión de Google Maps: `maps_busquedas`, `maps_negocios` y `maps_sin_ficha` (con disparadores del motor: una empresa cuya propia ficha está cerrada definitivamente sale descartada; un negocio enlazado solo por la web o el teléfono no la descarta) y el método `maps` en `direcciones` y en `webs_buscadas` (src/radar/maps.py); las `020` y `021`, `anuncios_meta` y `anuncios_meta_segmentos` (docs/08); la `022_meta_y_automatico.sql`, `anuncios_meta_busquedas` (con las empresas que ya tenían anuncios), los disparadores del motor en las dos tablas de Meta, la tabla `automatico` y `maps_busquedas.intentos`; la `023_automatico_directo.sql`, `automatico.por_enriquecer` (lo nuevo de Maps entra directamente en el lote principal); la `024_rejilla_recursiva.sql`, `maps_busquedas.padre_id` y `nivel`; la `025_metodo_telefono.sql`, el método `telefono` en `webs_buscadas` (y el resultado `comprobada`: una propuesta que Radar comprobó y asignó); la `026_emails_buscador.sql`, `busquedas_email` y `emails_buscador` (`radar buscar-emails`, src/radar/buscar_emails.py); la `017_motor.sql`, el motor de la tabla: la tabla `motor` con una versión que suben disparadores en cada cambio de los datos de las empresas, `puntuaciones_lote` (con qué versión y ficha se puntuó cada lote) y las columnas `contacto`, `tipo` y `puntos` de `puntuaciones` (src/radar/motor.py).

**Extensión de Instagram** (`extension-instagram/`, Chrome, Manifest V3, JavaScript sin dependencias): `background.js` recorre la cola y habla con el panel; `gancho.js` (en la página) copia las respuestas JSON de Instagram; `contenido.js` las lee con `parser.js` cuando se lo piden y hace las búsquedas por el nombre (abre `instagram.com/explore/`, pulsa el botón de búsqueda, escribe en la barra y devuelve los 3 primeros resultados); `popup.*` es la ventana de la extensión. Pruebas en el navegador: `pruebas/pruebas.html` y `pruebas/contenido.html`. El panel le abre `/api/extension/lotes`, `/api/extension/cola?lote=N` (perfiles por leer y, después, búsquedas por el nombre), `POST /api/extension/instagram` y `POST /api/extension/instagram/busqueda` (las cuentas de una búsqueda por el nombre; lo comprueba `radar/instagram_busqueda.py`) con su propio token (`datos/token_extension.txt`, en la cabecera `Authorization`; no abre el resto del panel) y la página `/extension` con las instrucciones. Lo recibido se comprueba en `radar/instagram_extension.py` antes de guardarlo.

**Extensión de Meta** (`extension-meta/`, 2026-12-10, decisión del usuario; reglas en docs/05): `background.js` pide al panel una empresa cada 10–15 s (`GET /api/extension/meta/siguiente?lote=N`: la primera pendiente o, tras 20 «sin anuncios» seguidos, el testigo), abre cada una de sus búsquedas y manda el texto (`POST /api/extension/meta/busqueda`); si hay anuncios suyos con «Transparencia de la UE», `contenido.js` abre sus «Detalles del anuncio» (uno cada 10 s, los 20 más recientes) y manda cada texto con su identificador (`POST /api/extension/meta/cifras`). Todo lo lee `radar/meta_extension.py` con las funciones de `anuncios_meta` (tarjetas, anunciante, detalle, guardar, anotar). Mientras la extensión pidió trabajo hace menos de 10 minutos, el hilo de Meta del modo automático no abre el navegador invisible. Pruebas: `pruebas/contenido.html` y `pruebas/automatico.html`.

**Extensión de Google Maps** (`extension-maps/`, Chrome, Manifest V3, JavaScript sin dependencias; decidida por el usuario el 2026-12-09 con el visto bueno del abogado, reglas en docs/05): `background.js` recorre la cola (una página cada 5 s y sin tope diario, ambos desde el 2026-12-10) y habla con el panel; `lector.js` lee la ficha (sus `data-item-id`: dirección, web, teléfono; el botón de la categoría; «Cerrado permanentemente» o «temporalmente» fuera de las reseñas) y cada resultado de una lista (líneas «tipo · dirección» y «horario · teléfono»), sin valoraciones, reseñas ni horarios; `contenido.js` espera a que cargue la página y, en las búsquedas, se desplaza por la lista hasta el final; `popup.*` es la ventana. Pruebas en el navegador: `pruebas/pruebas.html` y `pruebas/contenido.html`. Usa el mismo token que la de Instagram: `GET /api/extension/maps/cola?lote=N` (primero las fichas de las empresas del lote sin leer en 90 días; después las búsquedas pendientes; el lote es opcional), `POST /api/extension/maps/ficha` y `POST /api/extension/maps/busqueda`. Lo comprueba y guarda `radar/maps.py`: de cada negocio solo nombre, enlace (sin parámetros), web, teléfono, dirección, tipo, estado y coordenadas. La página `/maps` del panel prepara las búsquedas (tipos de negocio, ciudad del INE, radio y separación: una rejilla de puntos del centro hacia fuera), enseña la base y crea un lote con los negocios abiertos que aún no están en Radar (CSV con las columnas del de Google Maps en `exportaciones/maps/`, importado con `importar_csv`; si el lote ya existe, se añaden a él).

## Ficha del cliente

Un archivo YAML por cliente en `clientes/`, validado al cargarlo (`src/radar/ficha.py`). La ficha real de
Mafix, con lo que dijo en la entrevista y por qué, está en `clientes/mafix.yaml`. Resumen de los campos:

```yaml
cliente: mafix
oferta: ...
servicios:                       # lo que vende, cada uno con su zona y su oferta de entrada
  - nombre: Sistema de captación
    provincias: []               # vacío = toda España (Meta Ads en remoto)
    solo_sectores_objetivo: true
    senales: [RUNNING_META_ADS, RUNNING_GOOGLE_ADS]   # por qué le encaja
    oferta_entrada: "Calculadora de resultados en 20 minutos"
  - nombre: Sistema de contenido
    provincias: [Murcia, Alicante, Almería, Valencia, Albacete]   # grabación presencial
    senales: [REDES_ABANDONADAS, SIN_REELS, SIN_VIDEO, SIN_INSTAGRAM]
    oferta_entrada: "Auditoría gratis de redes con el planning del próximo mes"
senales_clave: [RUNNING_META_ADS, RUNNING_GOOGLE_ADS, HIRING_ROLE, REDES_ABANDONADAS, SIN_REDES, CONTENIDO_POBRE]
requisitos_a: [SECTOR_OBJETIVO]  # además de una señal clave, para el grupo A
senales_apoyo: [SIN_VIDEO, BLOG_STALE, SIN_INSTAGRAM]
pesos: {SECTOR_OBJETIVO: 3, LIKELY_OWNER: 2, SIN_INSTAGRAM: 2, SIN_REELS: 2, IG_INTERACCION_BAJA: 2, INCUMBENT_AGENCY: -1}
umbral_b: 8                      # encaje mínimo para B
empleados: {min: 5, max: 50}     # si el CSV trae empleados
descartar_si: []                 # señales que descartan (ninguna para Mafix)
sectores_objetivo: {clínica dental: [clínica dental, dentista], inmobiliaria: [inmobiliaria]}   # tipos de negocio
sectores_descartados: {hostelería: [restaurante, bar, cafetería]}   # se informa; ya no descarta
palabras_vacante: [community manager, marketing, redes sociales]
cargos_preferidos:               # orden de prioridad
  - [propietario, dueño, fundador, gerente, director general]
  - [marketing, comunicación]
max_personas_por_empresa: 2
exportar_grupos: [A, B]
aceptar_arriesgados: false
alternativa_generico: true       # plan B: genérico a la atención de quien decide (smartlead_generico.csv)
plantillas:                      # qué plantilla de Smartlead lleva cada empresa: la primera que encaja (docs/07)
  - id: meta_anuncios            # sale en la columna `plantilla` de smartlead.csv
    nombre: Anuncios en Meta que no funcionan o que dejó
    alguna: [[META_LO_DEJO, META_CAMPANAS_CORTAS, META_ALCANCE_BAJO]]  # una de cada lista; también `senales`, `sin` y `grupos`
    propone: Sistema de captación    # solo si ese servicio le es posible; entonces es el que se le propone
municipios: []                   # filtro general; mejor la zona de cada servicio
```

**Plantillas.** Se prueban en orden y se queda la primera que encaja, así que las concretas van primero y cada servicio acaba con una de reserva. Cada regla puede pedir `servicio` (el propuesto), `propone` (ese servicio tiene que serle posible por zona y sector y, si la plantilla se elige, pasa a ser el propuesto, con su oferta de entrada: el texto y la oferta van de la mano), `senales` (todas), `alguna` (al menos una; con varias listas, una de cada), `sin` (ninguna) y `grupos`; una señal de confianza baja no cuenta. El `id` sale en la columna `plantilla` de `smartlead.csv` y `smartlead_generico.csv` (el plan B usa el mismo `id` con su propia versión del texto). En el panel se filtra por plantilla y la ficha de la empresa dice cuál le toca; al exportar, Radar avisa de las filas sin plantilla. `ninguna` no puede ser un `id` (es el filtro de las que no tienen). Los casos, en palabras para quien escribe los textos, en docs/07.

**Cifras para el email** (`dato_1`, `dato_2`, después de `plantilla`): dos frases listas para pegar, sacadas de la nota de las señales de la empresa con las frases de `src/radar/datos/datos_email.yaml` (src/radar/datos_email.py). Primero las señales de su plantilla, luego la principal y luego el resto por peso; las de confianza baja no se dicen. Vacías en las descartadas.

La provincia sale de la columna `provincia` del CSV, del código postal (`codigo_postal` o `cp`) o del
municipio (lista parcial en `src/radar/datos/provincias.yaml`). Un dato que falta nunca descarta.

## Comandos

```
radar iniciar                               # crea datos/radar.db y aplica migraciones
radar importar empresas.csv --cliente mafix --lote murcia-clinicas-01
radar exclusiones importar exclusiones.csv  # columnas: tipo, valor, motivo
radar exclusiones anadir dominio ejemplo.es --motivo "pidió baja"
radar buscar-web --lote murcia-clinicas-01                # web de las empresas sin web, por su nombre (gratis)
radar buscar-web --lote murcia-clinicas-01 --buscador serpapi --max-creditos 50   # y con SerpApi (de pago)
radar perfil --lote murcia-clinicas-01
radar renderizar --lote murcia-clinicas-01                # portadas hechas con JavaScript, con Chromium (gratis)
radar senales --lote murcia-clinicas-01
radar decisores --lote murcia-clinicas-01
radar direcciones --lote murcia-clinicas-01               # dirección física con lo ya descargado (sin peticiones)
radar indexar-borme --provincias Murcia,Alicante          # índice propio del BORME (gratis; horas la 1.ª vez)
radar indexar-borme --lote murcia-clinicas-01 [--desde 2015-01-01] [--hasta ...]  # provincias del lote
radar borme --lote murcia-clinicas-01                     # administradores en el índice propio (gratis);
                                                          # antes pone al día los días nuevos (--sin-actualizar)
radar borme --probar                                      # credenciales de LibreBOR en el sandbox (gratis)
radar borme --lote murcia-clinicas-01 --librebor --max-creditos 20   # vía LibreBOR (de pago)
radar hunter --lote murcia-clinicas-01 --max-creditos 10  # búsqueda por dominio (de pago, último recurso)
radar verificar --lote murcia-clinicas-01 --verificador reoon --max-creditos 100
radar buscar-instagram --lote murcia-clinicas-01 --max-creditos 50   # Instagram con SerpApi (de pago)
radar buscar-emails --lote murcia-clinicas-01 --max-creditos 50      # emails de las que no tienen, con SerpApi (de pago)
radar redes --lote murcia-clinicas-01 [--limite 20]       # cola del estudio de redes (se rellena en el panel)
radar puntuar --lote murcia-clinicas-01
radar exportar --lote murcia-clinicas-01
radar todo --lote murcia-clinicas-01 --max-creditos 100   # todas las fases en orden
           [--borme | --max-creditos-borme 20] [--max-creditos-hunter 10] [--max-creditos-buscador 50]
           # borme (índice propio o LibreBOR) y hunter solo si se dan
radar estado --lote murcia-clinicas-01                   # resumen de cada fase
radar olvidar --email persona@ejemplo.es                    # borra a una persona (derecho de supresión)
radar panel                                                 # abre el panel en 127.0.0.1
```

Todas las fases admiten `--limite N` (procesar solo N empresas) y `--forzar` (ignorar la caché o repetir las consultas ya hechas). `borme` y `hunter` admiten además `--todas` (también las empresas con persona pero sin ningún email de persona verificado) y `--si` (no pedir confirmación).

## Panel local

- Solo escucha en `127.0.0.1`, con un token aleatorio en la URL, como Sellbird.
- Se abre con doble clic en `Abrir Radar.bat` (`radar panel`), que hace de vigilante: si el panel se cae por un error (código distinto de 0 y de 2), lo vuelve a abrir a los 30 segundos. `scripts/arranque_windows.ps1` crea la tarea «Radar» del Programador de tareas de Windows, que abre ese archivo al iniciar sesión (con `-Quitar`, la borra): este ordenador hace de servidor (decisión del usuario del 2026-12-09: GitHub y Vercel no sirven, porque Instagram necesita la sesión del navegador, Maps y Facebook bloquean las IP de servidores y la base tiene datos personales). La dirección con el token se guarda en
  `datos/panel_abierto.txt` mientras está abierto: un segundo doble clic abre ese mismo panel en vez de fallar por el
  puerto ocupado. Desde el 2026-12-09 (pedido por el usuario) todo se puede hacer desde el panel, sin comandos.
- Solo lectura, salvo exclusiones, revisiones manuales, el estudio de redes, las webs encontradas a mano, exportar,
  importar un CSV, el índice del BORME, borrar a una persona, Google Maps y el enriquecimiento de un lote. El enriquecimiento pasa todo el pipeline; lo que gasta créditos (SerpApi, LibreBOR,
  Hunter, verificar) solo con un tope mayor que 0 en el formulario y la casilla que confirma el gasto.

Pantallas:

1. **Lotes**: lista con el avance de cada fase, créditos gastados y número de empresas por grupo (siempre al día: motor de la tabla). Debajo, **Importar un CSV** (`static/importar.js`): el archivo va tal cual en el cuerpo de `POST /lotes/importar?cliente=&lote=&archivo=` (sin multipart, como mucho 30 MB), se escribe en `datos/importados/`, se importa con `importar_csv` (misma detección de codificación y separador que `radar importar`) y se borra: no queda copia.
2. **Empresas del lote**: tabla con un buscador (nombre, web, municipio, provincia, código postal y dirección) y filtros por grupo, señal, tipo de negocio, contacto, estado del email, municipio, provincia, servicio y plantilla. Cada filtro admite varios valores (desplegable con casillas, `?grupo=A&grupo=B`): dentro de un filtro basta con uno (A o B) y entre filtros se cumplen todos; con varias señales se elige si basta con alguna o hacen falta todas (`senal_modo=todas`). Columnas: nombre, dominio (y dirección, si la hay), tipo, grupo, señales clave (etiquetas), persona, email y estado. Encima, un **mapa** propio (`mapa.js`, SVG sin teselas ni servicios externos): las provincias del IGN y un punto por empresa con el color de su grupo, en su dirección exacta si su web da coordenadas o en el centro de su municipio (más claro) si no. Clic en una provincia filtra por ella; "Filtrar por esta zona" filtra por lo que se ve tras acercar o moverse (parámetro `zona=sur,oeste,norte,este`). Canarias va en un recuadro. El mapa no lleva datos de personas.
   **Métricas** (2026-12-10, pedidas por el usuario; `datos.metricas_lote`): entre los filtros y el mapa, cuatro cifras (empresas, con web, anuncian en Meta, listas para escribir) y barras horizontales de las empresas que deja el filtro, las mismas de la tabla y el mapa: grupo, señales más frecuentes (las 12 primeras), provincia, municipio, tipo de negocio, análisis de la web, Meta, Instagram (y sus seguidores), contacto y estado del email. Un clic en una barra añade ese filtro a los que ya hay. HTML y CSS servidos por el panel, sin librerías de gráficas.
3. **Ficha de empresa**: todas las señales con su evidencia y un enlace a la URL de origen, personas, emails, historial, formulario de revisión manual (anuncios activos, apertura reciente), enlace a su estudio de redes, las métricas de Instagram y, desde el 2026-12-09, **Anuncios en Meta** (`meta_de` en `panel/datos.py`): anuncios activos y terminados, días sin anunciar, anuncios nuevos en 90 días, duración media, alcance por anuncio frente a la mediana del lote, edad y sexo a los que más llega, textos distintos, anuncios por mes, conclusiones en frases y la lista de sus anuncios con enlace a cada uno en la Biblioteca.
4. **Estudio de redes**: la cola de cada lote (primero las pendientes y caducadas, por grupo y encaje), con el enlace a cada perfil (el anotado, el que enlaza su web o una búsqueda ya preparada que abre la persona) y un formulario corto por red (perfil, última publicación, publicaciones y reels en 90 días, seguidores, calidad y nota). Al guardar pasa a la siguiente; si hay un error, vuelve con lo escrito.
5. **Buscar webs** (en cada lote): las empresas que llegaron sin web, con las webs por confirmar (botón "Es su web"), un campo para pegar la web y la búsqueda ya preparada que abre la persona.
6. **Exclusiones**: buscar, añadir e importar.
7. **Créditos**: gasto por verificador y por lote.
8. **Exportar**: botón por lote que genera los CSV (tres, y el del plan B si la ficha lo activa).
9. **Enriquecimiento de datos** (`/lotes/<id>/enriquecer`): parte de la tabla del lote y, con el botón "Empezar enriquecimiento", pasa una a una todas las fases en el orden de `radar todo`: buscar webs con su nombre → [buscador SerpApi] → perfil de la web → [webs con JavaScript, Chromium] → señales → decisores y emails (y otra vez las señales) → direcciones → [Instagram con SerpApi] → [BORME con el índice propio] → [LibreBOR] → [Hunter] → [verificar emails] → puntuación → exportar. Las de pago solo entran con un tope mayor que 0 (como mucho esos créditos, igual que `--max-creditos`) y la casilla "Sé que … se gastan créditos reales" marcada; si se quedan sin saldo o dan errores, el trabajo para, y si solo llegan al tope, sigue. El BORME propio entra si se marca (por defecto sí); las webs con JavaScript, si se marca (sin Playwright instalado, el paso dice que no se hizo y el resto sigue). Instagram con SerpApi (`tope_instagram`, servicio `instagram`) propone cuentas para las empresas sin Instagram conocido, como `radar buscar-instagram`. Antes de empezar comprueba que cada servicio con tope tenga su clave en `.env`. La búsqueda de Instagram por el nombre no está: la hace la extensión, en el navegador (decidido por el usuario el 2026-12-07). Cada dato que cambia (web, señales, persona, email, dirección, tipo de negocio, contacto y grupo) se marca en la tabla con el valor de antes tachado y el nuevo resaltado, y sale en la columna "Cambios"; los pasos se ven avanzar (pendiente, en marcha, hecho, con su resumen). Antes de empezar dice cuántas peticiones hará. Sin `RADAR_CONTACTO` solo se pueden hacer los pasos sin internet. Corre en un hilo con su propia conexión, uno a la vez en todo el panel; "Parar" para al terminar el paso en marcha (una fase a medias dejaría datos a medias). El navegador pregunta el estado cada segundo (`/lotes/<id>/enriquecer/estado`, JSON) y enseña los cambios de uno en uno.

10. **Extensión** (`/extension`): instrucciones para instalar la extensión de Instagram, su token y **cómo va**. Las dos extensiones mandan su estado tras cada cambio (`POST /api/extension/estado`: corriendo, posición en la cola, hechas, errores, aviso de parada y las 8 últimas líneas del registro); el panel lo guarda en memoria y lo enseña en «Extensión» y en «Google Maps» (si «corría» y lleva 5 minutos sin noticias, avisa de que quizá se cerró Chrome). Se arrancan y se paran con su botón en Chrome; desde el modo automático (pantalla 13), además, cada minuto preguntan `GET /api/extension/orden` y, si está encendido, arrancan solas con el lote principal. Tras una parada se reanudan solas pasado un rato según el motivo: errores seguidos, 15 min; el panel no respondía, 2 min; captcha o tráfico inusual de Google, 3 h; aviso de cookies o inicio de sesión, 2 h; Instagram pide iniciar sesión, 2 h; pide verificar la cuenta, 6 h; tope del día de Maps, al día siguiente. Al parar calculan a qué hora seguirán («a las 18:40»), lo mandan al panel (que lo enseña junto al aviso) y lo notifican en el escritorio (permiso `notifications`, icono `icono.png`); al reanudarse solas lo vuelven a notificar. Un fallo de una sola página no para nada: se anota y esa ficha o búsqueda vuelve a la cola. Una parada a mano no se reanuda sola y no se notifica. Con el modo automático encendido para ese lote, la cola de Maps pone primero las búsquedas de la zona y después las fichas del lote. Si Chrome se cerró a medias (la cola «corre» pero lleva 5 min sin avanzar y sin alarma), sigue donde se quedó. Con la cola vacía vuelven a preguntar cada 10 min (pruebas: `pruebas/automatico.html` de cada extensión).
11. **Google Maps** (`/maps`): ver «Extensión de Google Maps» más arriba.
12. **Herramientas** (`/herramientas`): el **índice propio del BORME** (`src/radar/tarea_borme.py`, lo mismo que `radar indexar-borme`: provincias escritas o las de un lote, desde/hasta y de 1 a 4 peticiones por segundo; corre en un hilo, uno a la vez, con sus avisos al día cada 5 s en `/herramientas/borme/estado`, y «Parar» lo corta al empezar el día siguiente; lo indexado queda guardado), **fusionar lotes** (`src/radar/fusion.py`: las empresas de un lote pasan a otro del mismo cliente sin repetir y el de origen queda vacío; lo analizado va con cada empresa y el motor rehace la puntuación) y **borrar a una persona** (lo mismo que `radar olvidar`, con una casilla que confirma que no se puede deshacer).
13. **Automático** (`/automatico`, `src/radar/automatico.py`, decidido por el usuario el 2026-12-09): se elige el lote principal, el tipo de negocio de Maps, desde cuántos habitantes cuenta un municipio (20.000) y cada cuántos negocios nuevos entran en el lote (200). Al encenderlo se preparan las búsquedas de Maps en los municipios de las provincias de los servicios de la ficha con esa población (`datos/poblacion_municipios.csv`, padrón del INE vía Wikidata, `scripts/generar_poblacion.py`), con una rejilla de 1 a 21 puntos según el tamaño (Mafix: 91 municipios, 247 búsquedas). **Rejilla recursiva** (2026-12-10, decisión del usuario: Maps es la fuente principal): una búsqueda cuya lista no llega al final (con 15 negocios o más) se divide en cuatro con un zoom más, cada una en un cuarto de su vista (`maps.dividir`), hasta el zoom 18 (`MAX_NIVEL` = 3). El supervisor divide también las hechas antes (`maps.refinar`). En la primera vuelta, 408 de las 423 búsquedas no llegaron al final (27 negocios de media, cuando Maps llega a enseñar 120). **Solo donde rinde** (2026-12-10, decisión del usuario): con más zoom Maps no acota la lista a lo que se ve (el nivel 1 daba 50 negocios por búsqueda y 0,5 nuevos; el 97 % se volvía a dividir), así que una búsqueda con menos de 2 negocios nuevos no se divide (`MIN_NUEVOS_PARA_DIVIDIR`) y el supervisor quita de la cola las hijas pendientes de una así y las de una zona cuyas dos hermanas ya hechas no trajeron nada nuevo entre las dos (`maps.podar`, `HERMANAS_PARA_PODAR`); la cola va por turnos entre zonas (la primera hija de cada una, luego la segunda), para que la poda llegue antes que la extensión. La extensión pide la cola de nuevo cada 25 búsquedas (`REFRESCAR`), y una búsqueda que ya no existe se guarda sin error. Con el panel abierto (`radar panel` lo arranca; las pruebas no) trabajan dos hilos: **Meta** recorre el lote principal en la Biblioteca de anuncios (las empresas sin buscar y las que dieron error hace más de 6 h, hasta 3 veces), reinicia el navegador cada 50 empresas y, si algo falla, espera 1, 5, 15 o 30 minutos y sigue; si Facebook pide iniciar sesión, espera 6 h. El **supervisor**, cada minuto, vuelve a poner en cola las búsquedas de Maps con error (pasadas 2 h, hasta 3 veces), importa los negocios nuevos de Maps directamente al lote principal cuando hay 200 (o los que queden al terminar el barrido) y después enriquece el lote con los pasos gratis y sin exportar (lo ya hecho se reutiliza; espera si hay otro enriquecimiento en marcha; si falla, lo repite 2 veces). `automatico.por_enriquecer` recuerda que falta enriquecer aunque se cierre el panel. Solo entran los negocios del tipo de negocio del barrido y ninguno que ya esté en Radar (por web, teléfono o enlace de su ficha: `maps.empresa_de`); dos fichas de Maps con el mismo teléfono entran como una sola empresa (la que tiene web) y uno que no llega a enlazarse no se vuelve a importar. Hasta el 2026-12-09 lo nuevo iba a un lote de barrido aparte que se fusionaba cada 200; si quedara algo en él, la primera vuelta lo pasa al principal. La configuración se guarda en la tabla `automatico`: al volver a abrir el panel sigue donde estaba. La página enseña cómo va cada parte y los últimos avisos (cada 10 s, `/automatico/estado`).
   **Esperando a entrar** (2026-12-10, pedido por el usuario): en «Barrido de Maps», cuántos negocios nuevos de Maps esperan a la siguiente tanda (de `cada`) y una tabla con ellos, los más recientes primero (`automatico.esperando`, los mismos que cuenta el barrido).
   **Meta y el testigo** (2026-12-10): una página de la Biblioteca sin resultados no se distingue de una empresa que de verdad no anuncia. Tras 20 «sin anuncios» seguidos se busca el testigo (la empresa con más anuncios guardados, `anuncios_meta.testigo`); si tampoco le salen, es un bloqueo: esas 20 vuelven a la cola y Meta se para 4 horas (`META_BLOQUEO_HORAS`). `radar anuncios-meta` hace lo mismo y se para.

Diseño (desde el 2026-12-09, pedido por el usuario): estilo de app de iOS, todo en `static/radar.css`. Fondo gris claro, tarjetas blancas redondeadas para tablas, filtros y datos, azul del sistema para enlaces y botones, la barra superior translúcida con las secciones como un control segmentado y la letra del sistema. Grupos por color: A verde, B azul, C naranja, descartada gris (los mismos en el mapa). Antes era sobrio en blanco, negro y grises.

## Pruebas

- Pruebas unitarias por señal, con HTML real guardado en `tests/fixtures/` (al menos un positivo y un negativo por señal).
- Pruebas de nombres españoles y formatos de email con casos difíciles: nombres compuestos, partículas, tildes y "ñ".
- Verificadores, LibreBOR, Hunter y el BOE probados con respuestas simuladas. **Ninguna prueba gasta créditos ni sale a internet.**
- Una prueba de punta a punta con 5 empresas ficticias servidas desde HTML local.
