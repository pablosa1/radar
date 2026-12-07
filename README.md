# Radar

Herramienta interna. Recibe un CSV con las webs de las empresas que se van a contactar y devuelve, para cada una:

1. **Señales** detectadas en su web (anuncios, tecnología, vacantes, redes, web abandonada…) y en un **estudio de sus redes** que hace una persona guiada por el panel (si publica, cada cuánto, si hace reels, calidad del contenido).
2. **Quién decide** (nombre y cargo), sacado de las páginas públicas de la propia empresa y del CSV si lo trae. Para las que no dan ningún nombre: los administradores del **BORME**, gratis con un índice propio de los datos abiertos del BOE (o, de pago, vía LibreBOR), y como último recurso y con tope de créditos la búsqueda por dominio de **Hunter**.
3. **Su email**, deducido del formato de la empresa y **verificado** antes de exportarlo.
4. Un **grupo A, B o C** según la ficha del cliente, y un CSV listo para importar en Smartlead. Con el plan B de la ficha, otro CSV para escribir al genérico (info@) a la atención de quien decide cuando su email no se puede usar.

Todo se guarda en una base SQLite local y se consulta en un **panel local** en el navegador.

Radar **no envía emails** ni escribe mensajes. El envío sigue en Smartlead, con los buzones de Zapmail.

## Origen

Toma como referencia funcional cuatro piezas del proyecto open source [Sellbird](https://github.com/ethanplusai/sellbird): perfil de la web, señales, decisores y verificación de email. **No se copia su código**, porque Sellbird tiene licencia AGPL-3.0 (ver [docs/05_cumplimiento.md](docs/05_cumplimiento.md)). Se reescribe desde cero, adaptado a España y a la ficha de cada cliente.

## Documentos

| Documento | Contenido |
| --- | --- |
| [docs/01_especificacion.md](docs/01_especificacion.md) | Qué hace, flujo completo, entrada y salidas (CSV) |
| [docs/02_senales.md](docs/02_senales.md) | Catálogo de señales: qué significan y cómo se detectan |
| [docs/03_decisores_y_emails.md](docs/03_decisores_y_emails.md) | Cómo se encuentra a quien decide, su email y cómo se verifica |
| [docs/04_arquitectura.md](docs/04_arquitectura.md) | Stack, módulos, base de datos, ficha de cliente, comandos y panel |
| [docs/05_cumplimiento.md](docs/05_cumplimiento.md) | robots.txt, ritmo de peticiones, datos personales, licencias y costes |
| [docs/06_ampliaciones.md](docs/06_ampliaciones.md) | Ampliaciones posibles, con lo que ganan, lo que cuestan y lo que necesitan |
| [PROMPT_INICIO.md](PROMPT_INICIO.md) | Prompt para arrancar el proyecto en una sesión nueva de Claude Code |
| [CAMBIOS.md](CAMBIOS.md) | Qué se ha añadido o modificado en cada fase |

## Puesta en marcha (Windows, PowerShell)

Requiere Python 3.12. Desde la carpeta `radar`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m radar iniciar
.\.venv\Scripts\python.exe -m pytest -q
```

Se ejecuta siempre con `.\.venv\Scripts\python.exe -m radar <comando>`. El lanzador `radar.exe` lo bloquea el Control de aplicaciones de Windows.

Panel: `.\.venv\Scripts\python.exe -m radar panel` abre el navegador en 127.0.0.1 con un token nuevo (Ctrl+C para cerrarlo).

Empresas sin web (el CSV sale de Google Maps: sin web en su ficha = señal `SIN_WEB_MAPS`): `.\.venv\Scripts\python.exe -m radar buscar-web --lote <lote>` prueba dominios formados con su nombre y, con `--buscador serpapi --max-creditos N` (clave `SERPAPI_API_KEY` en `.env`), las webs que propone SerpApi (su portada y la página exacta del resultado); cada web se cruza con los datos de su fila y solo se asigna sola si coincide su teléfono, o su nombre con su código postal o su calle. Una oficina de franquicia cuyo teléfono sale en la página de su oficina en la web de su marca (compartida con otra oficina) se guarda como "web de su marca" y no se perfila. Las demás se confirman o se pegan a mano en el panel ("Buscar webs"), donde también salen las cuentas de Instagram que la extensión encontró buscando su nombre. Después, `radar perfil`. El CSV de Google Maps (Business, Category, Phone, Website, Address) se reconoce tal cual.

Estudio de redes (docs/02): `.\.venv\Scripts\python.exe -m radar redes --lote <lote>` lista las empresas por revisar con el enlace a sus perfiles (o una búsqueda que abres tú); se rellena en el panel, en "Estudio de redes". Radar no visita las redes ni busca en Google.

Extensión de Instagram (docs/02; pendiente del abogado, docs/05): lee sola las cuentas de Instagram del lote y sus métricas salen en la ficha de cada empresa. En Chrome o Edge, `chrome://extensions` (o `edge://extensions`) → Modo de desarrollador → Cargar descomprimida → carpeta `extension-instagram`. En la ventana de la extensión pega el panel y el token de la página "Extensión" del panel, inicia sesión en instagram.com, elige el lote y pulsa Empezar (con `radar panel` abierto). Va a un perfil cada 10–15 segundos y se para si Instagram pide iniciar sesión o verificar la cuenta.

Las claves de los verificadores, de LibreBOR (`LIBREBOR_ACCESS_ID` y `LIBREBOR_ACCESS_KEY`) y de Hunter van en `.env` (copia `.env.example`). `.env`, `datos/` y `exportaciones/` no se suben a git.

Buscar a quien decide fuera de la web (docs/03, apartado 1b):

```powershell
.\.venv\Scripts\python.exe -m radar indexar-borme --lote <lote>
.\.venv\Scripts\python.exe -m radar borme --lote <lote>
.\.venv\Scripts\python.exe -m radar borme --probar
.\.venv\Scripts\python.exe -m radar borme --lote <lote> --librebor --max-creditos 20
.\.venv\Scripts\python.exe -m radar hunter --lote <lote> --max-creditos 10
```

`indexar-borme` descarga del BOE el BORME de las provincias del lote (gratis; la primera vez, unas 2–3 horas por provincia desde 2009; se puede cortar con Ctrl+C y seguir otro día) y `borme` busca ahí a los administradores. `--probar` comprueba las credenciales en el sandbox de LibreBOR, gratis. Los dos de pago enseñan el plan, la estimación y el saldo, y piden confirmación antes de gastar.

Plan B (`alternativa_generico: true` en la ficha): `radar verificar` comprueba también el genérico de las empresas cuyo decisor no tiene un email utilizable, y `radar exportar` las saca en `smartlead_generico.csv`, para una campaña aparte "a la atención de".

## Pendiente de decidir

- [ ] Verificador por defecto: Reoon (600 comprobaciones gratis al mes) o Reacher autoalojado, que es el que propone el plan piloto. Ya están los cuatro; `radar verificar` usa Reoon si no se elige otro (docs/03).
- [x] Sitemaps índice: hasta 3 sub-sitemaps por empresa, parando al contar 300 páginas. Límite por empresa subido a 13 peticiones (docs/05). Sin tramos de tamaño por ahora: para Mafix la web no es el foco.
- [x] Portadas con bloqueo antibots o que responden 401/403: estado propio `bloqueada_antibots`, para revisarlas a mano.
- [ ] Revisar los patrones de señales con más webs reales (`src/radar/datos/patrones_senales.yaml` y `tecnologias.yaml`).
- [x] Descargar la página de empleo en la fase 4, para que `HIRING_ROLE` pueda decidir. Hecho: la descarga `radar decisores`.
- [x] Qué significa "encaja en el segmento" para el grupo B: encaje por pesos de señales en la ficha (`pesos`, `umbral_b`). Para Mafix lo propuso Claude por delegación del usuario; está explicado en `clientes/mafix.yaml`.
- [x] Añadir `uvicorn` como dependencia para servir el panel: aprobado y anotado en docs/04.
- [x] Revisión del abogado: confirmó (diciembre de 2026) que se pueden obtener los emails profesionales de los dueños.
- [ ] Con el abogado: plazo de conservación, evaluación del interés legítimo documentada y uso en email comercial (LSSI) antes del primer envío.
- [ ] Primera indexación real del BORME (`radar indexar-borme`, la lanza el usuario; aún no se ha hecho ninguna petición real al BOE). Empezar corto (`--provincias Murcia --desde 2024-01-01`), revisar los primeros administradores que salen (nombre bien partido, cargo vigente) y luego completar desde 2009 las provincias de los servicios.
- [ ] Mantener el índice del BORME al día: repetir `radar indexar-borme` cada semana (solo descarga los días nuevos), a mano o con una tarea programada (docs/06).
- [ ] Comprobar las condiciones de reutilización de los datos abiertos del BOE (cita de la fuente) antes de usarlos en campañas.
- [ ] LibreBOR y Hunter, solo si el índice propio no basta: antes, `radar borme --probar` y elegir plan de LibreBOR (docs/05).
- [ ] Con el abogado: el plan B (escribir al genérico a la atención de una persona con nombre).
- [ ] Plan B en Smartlead: crear la campaña aparte para `smartlead_generico.csv`, con un texto para un buzón compartido ("¿podéis hacérselo llegar a…?").
- [ ] URL de contacto de Crece para el identificador de RadarBot (ahora es un email; docs/05 pide una URL).
- [x] Estudio de redes (docs/02, hecho el 2026-12-06): `radar redes` y el panel ("Estudio de redes"), señales nuevas y ficha de Mafix cambiada.
- [x] Extensión de Instagram (docs/02, hecha el 2026-12-07): lee sola las cuentas de Instagram del lote, con métricas en la ficha del panel. Probada con unos pocos perfiles reales el 2026-12-07; falta revisarla con el abogado.
- [x] Buscar la web de las empresas sin web en Google Maps (docs/01 paso 1b, hecho el 2026-12-07): `radar buscar-web`, panel "Buscar webs" y señal `SIN_WEB_MAPS`. Con SerpApi desde el mismo día (de pago). También el mismo día: la web de su marca (franquicias) y la búsqueda de su Instagram por el nombre con la extensión. Falta probar la búsqueda de Instagram en el navegador del usuario. Falta la primera búsqueda real sobre un lote (la lanza el usuario).
- [ ] Con el abogado: usar SerpApi, que obtiene los resultados de Google (docs/05, "Buscadores").
- [ ] Respuesta al instante a los interesados (idea, docs/06 punto 14): decidir si Radar puede provocar envíos (hoy no envía nada), qué se contesta solo y revisarlo con el abogado.
- [ ] Calendario de llamadas compartido con el cliente (idea, docs/06 punto 13): elegir cómo compartirlo (calendario por API, suscripción `.ics` o página propia).
- [ ] Primer estudio de redes real sobre un lote: revisar unas 20 empresas, comprobar que los umbrales (90 días, 6 publicaciones) separan bien y que la columna `redes` sirve para el primer email.
- [ ] Decidir qué ampliaciones de [docs/06](docs/06_ampliaciones.md) se hacen. La primera propuesta es aprender los formatos de email de nuestras verificaciones y mirar el MX del dominio (necesita `dnspython`: aprobar la dependencia).
- [x] Señales clave de Mafix: confirmadas con la entrevista (diciembre de 2026); ver `clientes/mafix.yaml`.
- [ ] Exclusividad del Departamento de marketing (un negocio por sector y zona): cuando Mafix tenga clientes con exclusividad, añadir sus competidores directos a la lista de exclusión o a la ficha.
- [ ] Importar en la lista de exclusión los clientes actuales de Mafix (dominios), para no contactarlos.
