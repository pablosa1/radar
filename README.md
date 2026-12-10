# Radar

Herramienta interna de Crece para prospección B2B. Recibe un CSV de empresas (normalmente de Google Maps) y devuelve, para cada una:

1. **Su web y sus señales**: anuncios, tecnología, vacantes, redes, web abandonada… y su **tipo de negocio**. Si llegó sin web, la busca.
2. **Sus redes**: métricas de su Instagram con la extensión del navegador y un estudio de redes que hace una persona en el panel.
3. **Quién decide** (nombre y cargo): de las páginas de la propia empresa, del CSV, del BORME (índice propio y gratis, o LibreBOR) o, como último recurso, de Hunter.
4. **Su email**, deducido del formato de la empresa y **verificado** antes de exportarlo.
5. Un **grupo A, B o C** según su potencial para el cliente, un **estado del contacto** aparte y los CSV listos para Smartlead.

Todo se guarda en una base SQLite local y se consulta en un **panel local**. Radar **no envía emails**: el envío sigue en Smartlead.

El esquema del pipeline está en [docs/00_pipeline.md](docs/00_pipeline.md).

Toma como referencia funcional el proyecto open source [Sellbird](https://github.com/ethanplusai/sellbird), sin copiar su código (es AGPL-3.0; ver [docs/05_cumplimiento.md](docs/05_cumplimiento.md)).

## Documentos

| Documento | Contenido |
| --- | --- |
| [docs/00_pipeline.md](docs/00_pipeline.md) | El pipeline de un vistazo: esquema, comandos, costes y qué decide cada cosa |
| [docs/01_especificacion.md](docs/01_especificacion.md) | Qué hace cada paso, entrada, puntuación y salidas (CSV) |
| [docs/02_senales.md](docs/02_senales.md) | Catálogo de señales, métricas de Instagram y estudio de redes |
| [docs/03_decisores_y_emails.md](docs/03_decisores_y_emails.md) | Quién decide, su email, verificación, plan B y direcciones |
| [docs/04_arquitectura.md](docs/04_arquitectura.md) | Stack, módulos, base de datos, ficha de cliente, comandos y panel |
| [docs/05_cumplimiento.md](docs/05_cumplimiento.md) | robots.txt, ritmo de peticiones, datos personales, licencias y costes |
| [docs/06_ampliaciones.md](docs/06_ampliaciones.md) | Ampliaciones posibles, sin hacer |
| [docs/07_casos_de_email.md](docs/07_casos_de_email.md) | Los casos del primer email, explicados para quien escribe los textos, con una empresa de ejemplo |
| [CAMBIOS.md](CAMBIOS.md) | Estado actual y decisiones tomadas |
| [CLAUDE.md](CLAUDE.md) | Reglas del proyecto para Claude Code |

## Puesta en marcha (Windows, PowerShell)

Requiere Python 3.12. Desde la carpeta `radar`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m radar iniciar
.\.venv\Scripts\python.exe -m pytest -q
```

Opcional, para leer las webs hechas con JavaScript (`radar renderizar`; cientos de MB):

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[navegador]"
.\.venv\Scripts\python.exe -m playwright install chromium
```

Se ejecuta siempre con `.\.venv\Scripts\python.exe -m radar <comando>`: el Control de aplicaciones de Windows bloquea el lanzador `radar.exe`.

Las claves van en `.env` (copia `.env.example`): `RADAR_CONTACTO` (identificador de RadarBot), los verificadores, `SERPAPI_API_KEY`, `LIBREBOR_ACCESS_ID` y `LIBREBOR_ACCESS_KEY`, y Hunter. `.env`, `datos/` y `exportaciones/` no se suben a git.

## Uso

**Sin comandos:** doble clic en `Abrir Radar.bat` (en la carpeta de Radar; para tenerlo a mano, clic derecho → Enviar a → Escritorio). Abre una ventana negra, que es el panel, y el navegador. Para cerrar Radar, cierra esa ventana; tras actualizar Radar, ciérrala y vuelve a abrirlo. Si Radar ya estaba abierto, el doble clic abre el mismo panel; si el panel se cae por un error, se vuelve a abrir solo a los 30 segundos. Para que Radar arranque solo al encender el ordenador (este ordenador hace de servidor), ejecuta una vez `powershell -ExecutionPolicy Bypass -File scriptsrranque_windows.ps1` y pon «Suspender» en «Nunca» con el cargador conectado (Configuración → Sistema → Inicio/apagado). Todo se hace desde el panel:

- **Lotes**: importar un CSV (el de Google Maps vale tal cual) y, en cada lote, «enriquecer», que pasa el pipeline entero con un botón. Opcionales: el BORME con el índice propio, las webs con JavaScript (Chromium) y, solo con tope de créditos, SerpApi (webs e Instagram), LibreBOR, Hunter y verificar.
- **Google Maps**: preparar búsquedas por zonas, ver la base de negocios y crear un lote con los nuevos.
- **Automático**: elegir el lote principal y encender el modo automático. Radar busca solo en Meta y en Instagram las empresas que faltan, barre Google Maps por los municipios grandes de la zona del cliente y, cada 200 negocios nuevos, los mete directamente en el lote principal (sin repetir los que ya están: misma web, teléfono o ficha de Maps) y enriquece el lote. Si algo falla, espera y sigue solo. Hace falta dejar abiertos el panel y el navegador (Chrome o Edge, con las dos extensiones).
- **Herramientas**: llenar el índice propio del BORME (se puede parar y seguir otro día), fusionar lotes y borrar a una persona que lo pide.
- **Extensión** y **Google Maps**: cómo va cada extensión. Se arrancan con el botón Empezar de su ventana, en Chrome, o solas con el modo automático.
- Exclusiones, estudio de redes, créditos y exportar, como antes.

Con comandos, lo mismo:

```powershell
.\.venv\Scripts\python.exe -m radar importar lista.csv --cliente mafix --lote murcia-01
.\.venv\Scripts\python.exe -m radar todo --lote murcia-01 --max-creditos 100
.\.venv\Scripts\python.exe -m radar panel
```

`radar todo` pasa todos los pasos en orden; cada uno se puede lanzar suelto (`radar perfil --lote …`, `radar senales --lote …`; la lista completa en [docs/00_pipeline.md](docs/00_pipeline.md) y [docs/04_arquitectura.md](docs/04_arquitectura.md)). Lo que gasta créditos pide siempre `--max-creditos` y confirmación.

**Panel** (`Abrir Radar.bat` o `radar panel`): abre el navegador en 127.0.0.1 con un token nuevo. Tiene la lista de lotes, la tabla de cada lote con mapa y filtros de varios valores, la ficha de cada empresa, el estudio de redes, buscar webs, exclusiones, créditos, exportar y **Enriquecimiento de datos**, que pasa todo el pipeline desde un botón (lo de pago, solo con tope y casilla de confirmación). La tabla se recalcula sola con cada dato nuevo.

**Extensión de Instagram** (pendiente del abogado, docs/05): en Chrome o Edge, `chrome://extensions` (o `edge://extensions`) → Modo de desarrollador → Cargar descomprimida → carpeta `extension-instagram`. En su ventana pega la dirección del panel y el token de la página «Extensión» del panel, inicia sesión en instagram.com, elige el lote y pulsa Empezar (con `radar panel` abierto). Va a un perfil cada 10 segundos y se para si Instagram pide iniciar sesión o verificar la cuenta. Tras actualizarla, recárgala y vuelve a pulsar Empezar.

**Extensión de Meta** (docs/05, desde el 2026-12-10): igual, con la carpeta `extension-meta` y el mismo token. Busca cada empresa del lote en la Biblioteca de anuncios desde tu navegador, con tu sesión de Facebook (en español), una cada 10–15 segundos, y lee el alcance en la UE de sus anuncios. Con el modo automático empieza sola y, mientras trabaja, el navegador invisible no busca. Se para si Facebook pide iniciar sesión, responde «demasiadas peticiones» o no enseña resultados ni a la empresa testigo.

**Extensión de Google Maps** (visto bueno del abogado, docs/05): igual, con la carpeta `extension-maps` y el mismo token (página «Google Maps» del panel). Abre google.com/maps una vez en ese Chrome y responde al aviso de cookies. En el panel, «Google Maps» prepara las búsquedas de un tipo de negocio en una ciudad; en la extensión eliges un lote para completarlo (o ninguno) y pulsas Empezar. Va a una página cada 5 segundos, sin tope diario, y se para si Google pide un captcha (en el modo automático lo vuelve a probar a las 3 horas). Con lo encontrado, «Crear lote» importa los negocios abiertos que aún no están en Radar.

## Pendiente

- [ ] Primera verificación real (la lanza el usuario, con créditos). Verificador por defecto: Reoon (600 gratis al mes) o Reacher autoalojado.
- [ ] Revisar los grupos en el panel con contactos ya verificados y hacer la primera exportación para una campaña.
- [ ] Primer estudio de redes real: unas 20 empresas, comprobar los umbrales (90 días, 6 publicaciones) y que la columna `redes` sirve para el primer email.
- [ ] Probar en el navegador del usuario la búsqueda de Instagram por el nombre.
- [ ] Probar la extensión de Google Maps (docs/06, ampliación 20): completar el lote de inmobiliarias y una búsqueda por zonas; comprobar con un negocio cerrado de verdad cómo lo enseña Maps. Pedanías y barrios por su nombre: con el Nomenclátor del IGN.
- [ ] Con el abogado: confirmar el teléfono y el tipo de negocio de Google Maps (decisión del usuario, no estaban en su lista).
- [ ] Índice del BORME: completar las provincias de los servicios desde 2009 (después, `radar borme` lo pone al día solo). Comprobar las condiciones de reutilización de los datos del BOE.
- [ ] Con el abogado: plazo de conservación, interés legítimo documentado, LSSI, el plan B, SerpApi y la extensión de Instagram (docs/05).
- [ ] Plan B en Smartlead: campaña aparte para `smartlead_generico.csv` con un texto para un buzón compartido.
- [ ] URL de contacto de Crece para el identificador de RadarBot (ahora es un email).
- [ ] Revisar los patrones de señales y de tipos de negocio con más webs reales (`src/radar/datos/`).
- [ ] Mafix: importar sus clientes actuales a la lista de exclusión y, cuando tenga clientes con exclusividad, sus competidores directos.
- [ ] Ampliaciones de [docs/06](docs/06_ampliaciones.md): hechas casi todas el 2026-12-08; esperan decisión 3 (resultados de Smartlead) y 6 (purgar, con el plazo del abogado).
- [ ] Primera vuelta real del modo automático con el lote de inmobiliarias: comprobar en la página «Automático» que Meta, Instagram y Maps avanzan solos, la primera tanda de 200 en el lote principal y que las señales de Meta (umbrales: 30 días sin anunciar, campañas de menos de 14 días, alcance por debajo de la mitad de la mediana) separan bien.
- [ ] Pesos de las señales de Meta en la ficha de Mafix (`META_ANUNCIA_AHORA` como señal clave, `META_LO_DEJO` 2, `META_CAMPANAS_CORTAS` 1, `META_ALCANCE_BAJO` 1): propuesta, a revisar con Mafix y con los primeros datos.
- [ ] Scraper de LinkedIn (decisión del usuario, ya hablada con el abogado; falta dejar por escrito la decisión en docs/05 y CLAUDE.md, que hoy dice «Nada de LinkedIn»).
- [ ] Probar con datos reales `radar renderizar` y `radar buscar-instagram` (este, de pago) en el lote de inmobiliarias.
