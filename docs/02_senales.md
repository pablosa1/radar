# 02. Catálogo de señales

Sellbird recoge 29 señales. Radar implementa las que se pueden sacar **de la propia web de la empresa, gratis y sin Google Maps**, más unas cuantas propias pensadas para España y para clientes como Mafix. Las de redes sociales salen de un **estudio de redes manual** guiado por Radar (apartado al final).

## Reglas comunes

- Cada señal es una función independiente registrada en un catálogo: `id`, nombre en español, descripción, fase de la que depende y si cuesta créditos.
- Recibe lo ya descargado (portada, robots.txt, sitemap, contenedor de GTM, páginas internas) y **no hace peticiones propias**.
- Devuelve: `valor` (sí/no, número, texto o lista), `evidencia` (fragmento de hasta 200 caracteres o URL), `url_origen` y `confianza` (`alta`, `media` o `baja`).
- Si no se puede decidir (por ejemplo, la web no cargó), devuelve `desconocido`, no `no`.
- Añadir una señal nueva = un archivo nuevo + sus pruebas. No se toca el resto.
- Las listas de patrones (huellas de tecnologías, palabras de cargos, frases de crédito de agencia) van en archivos de datos (YAML), no en el código, para ampliarlas sin programar.

## Señales incluidas

### Presencia web

| id | Qué indica | Cómo se detecta | Valor |
| --- | --- | --- | --- |
| `NO_WEBSITE` | No tiene web utilizable | Estado del perfil: `sin_web`, `no_encontrada`, `caida`, `aparcada` (también una portada vacía, sin HTML) | sí/no |
| `SIN_WEB_MAPS` | Sin web en Google Maps | La fila del CSV (sacado de Google Maps) no trae web, o trae una red social o un directorio. Sigue siendo cierta aunque después se le encuentre la web (docs/01, paso 1b): su ficha de Maps no lleva a nadie a esa web. Excepción: si es una oficina que usa la web de su marca (franquicia o cadena), dice no, porque no es un negocio sin web (decidido por el usuario el 2026-12-07) | sí/no |
| `FICHA_SIN_DATOS` | Ficha sin datos | Una ficha de Google Maps (su enlace en el CSV o leída por la extensión) sin web ni red social, sin teléfono y sin dirección, ni en el CSV ni en la ficha. Suelen ser negocios cerrados. No se le busca web ni Instagram; la ficha de Mafix la descarta (decidido por el usuario el 2026-12-12) | sí/no |
| `NO_ES_NEGOCIO` | No es un negocio | Sin web y con un tipo de Google Maps de edificio o urbanización (`patrones_senales.yaml`, `ficha_maps`). Igual que la anterior: no se busca y Mafix la descarta | sí/no |
| `AGENTE_INDIVIDUAL` | Agente individual | El nombre del negocio es el de una persona, quitada la coletilla («Asesora inmobiliaria», «Real Estate», « - Remax…»; `agente_individual` en `patrones_senales.yaml`): empieza por un nombre de pila y no lleva palabras como casa, villa o home. Para separar agentes de empresas en la tabla | sí/no |
| `SITE_PAGE_COUNT` | Tamaño de la web | Número de URLs en el sitemap. Si es un índice, se leen sus sub-sitemaps (primero el del blog o las entradas, después el de inmuebles) hasta contar 300 páginas o leer 3 sub-sitemaps; el primero de inmuebles se lee aunque ya haya 300. El perfil los descarga; la señal solo cuenta | número exacto si hay menos de 300 y se leyó todo; `300+`; o `al menos N` si se acabó el tope |
| `TECH_STACK` | Herramientas que usa | Huellas en HTML, cabeceras y scripts: CMS (WordPress, Wix, Shopify, Squarespace, Webflow, PrestaShop, Joomla), analítica (GA4, GTM, Hotjar), marketing (HubSpot, Mailchimp, Klaviyo), reservas (TheFork, CoverManager, OpenTable, Booksy, Treatwell, Calendly), pedidos (Glovo, Just Eat, Uber Eats), chat (WhatsApp, Tidio) | lista |
| `NO_SCHEMA_MARKUP` | SEO técnico descuidado | Ningún `<script type="application/ld+json">` ni microdatos en la portada | sí/no |
| `BLOCKS_AI_CRAWLERS` | Bloquean a la IA | robots.txt prohíbe GPTBot, ClaudeBot, CCBot, Google-Extended o PerplexityBot | sí/no |
| `BLOG_STALE` | Web abandonada | La fecha más reciente de las entradas de blog en el sitemap (`lastmod` en rutas tipo `/blog/`, `/noticias/`, `/post/`) tiene más de 180 días. Configurable | sí/no + fecha |
| `COPYRIGHT_ANTIGUO` *(propia)* | Web sin actualizar | El año del pie (`© 2019`, también detrás del nombre: `© Ejemplo S.L 2019`) es anterior al año actual menos 1 | sí/no + año |
| `INCUMBENT_AGENCY` | Agencia que les hizo la web | Frases en el pie: "diseñado por", "desarrollado por", "diseño web", "diseño y maquetación", "impulsado por", "web by", "made by", "powered by", "création du site"… (lista en `patrones_senales.yaml`) + enlace externo. Se guarda el nombre y el dominio de la agencia | texto |
| `CARTERA_GRANDE` *(propia, inmobiliarias; 2026-12-08)* | Mucha cartera | Fichas de inmueble en el sitemap: URLs con una ruta de inmueble (`/inmueble/`, `/propiedad/`, `/property/`, `/ficha/`…) seguida de algo con un número (también en la consulta: `/inmueble/?v=1234`), las que tienen forma de ficha de algunos programas de inmobiliarias (`/es/casa-con-piscina-es1234567.html`), o todas las de un sub-sitemap de inmuebles (`property-sitemap.xml`, `sitemap-posttype-realty.1.xml`; no las taxonomías como `property_city`). La misma ficha en varios idiomas cuenta una vez (se cuenta cada idioma y vale el mayor). 50 o más. Si quedan sub-sitemaps de inmuebles sin leer, «al menos N» y, si no llega a 50, desconocido | sí/no + número |
| `CARTERA_ACTIVA` *(propia, inmobiliarias)* | Cartera que se mueve | 5 fichas o más con `lastmod` en los últimos 30 días. No se cuenta (desconocido) si la mayoría no trae fecha, si todas tienen la misma o si con 20 o más el 90 % es reciente: la web pone la fecha del día. Confianza media: un cambio de precio también mueve la fecha | sí/no + número |
| `CAPTA_PROPIETARIOS` *(propia, inmobiliarias)* | Busca propietarios que venden | Enlace interno de la portada con un texto («Vender», «Vende tu casa», «Valoración gratuita», «Quiero vender»…) o una ruta (`/vender/`, `/captacion/`, `/valoracion-gratuita/`…), o esa ruta en el sitemap (primer tramo, para no contar entradas del blog). «Publica tu inmueble», que traen de serie algunos programas de webs inmobiliarias, cuenta con confianza baja | sí/no |
| `CARTERA_PREMIUM` *(propia, inmobiliarias)* | Vende caro | Mediana del precio de las fichas de inmueble leídas (datos estructurados, o el primer precio con € después del título); por debajo de 20.000 € es un alquiler y no cuenta. Desde 350.000 € (400.000 hasta el 2026-12-10, decisión del usuario) | sí/no + precio |
| `POCAS_FOTOS` *(propia, inmobiliarias)* | Pocas fotos por inmueble | Mediana de fotos distintas de las fichas leídas (la misma en varios tamaños cuenta una vez; logos e iconos no). Menos de 10. Si ninguna tiene fotos en el HTML (galería con JavaScript), desconocido; las fichas con menos de 1.500 caracteres de texto en el HTML (se pintan con JavaScript) solo cuentan si ya tienen 10 fotos; «pocas» con confianza media | sí/no + número |
| `INMUEBLES_SIN_VIDEO` *(propia, inmobiliarias)* | Sus inmuebles no tienen vídeo | Ninguna de las fichas leídas tiene `<video>`, un reproductor de YouTube o Vimeo ni un tour virtual (Matterport, Kuula, 3DVista…) | sí/no |

### Publicidad

| id | Qué indica | Cómo se detecta | Valor |
| --- | --- | --- | --- |
| `RUNNING_META_ADS` | Píxel de Meta instalado | `connect.facebook.net/.../fbevents.js`, `fbq('init'`, en la portada o en el contenedor de GTM | sí/no + id del píxel |
| `RUNNING_GOOGLE_ADS` | Etiqueta de Google Ads instalada | `AW-` + números en gtag o GTM, `googleadservices.com`, `googleads.g.doubleclick.net` | sí/no + id |

**Aviso:** tener el píxel instalado **no prueba que estén pagando anuncios ahora**, solo que lo hicieron o lo prepararon. En el panel y en la exportación se llama "píxel de Meta instalado", no "anuncios activos". Comprobar si hay anuncios activos (Biblioteca de anuncios de Meta) queda como revisión manual.

### Redes y contenido *(propias, pensadas para Mafix)*

| id | Qué indica | Cómo se detecta | Valor |
| --- | --- | --- | --- |
| `REDES_ENLAZADAS` | Qué redes enlaza la web | Enlaces a instagram.com, tiktok.com, facebook.com, youtube.com, linkedin.com, x.com. Se guarda el usuario de cada una. **No se visitan** | lista |
| `SIN_INSTAGRAM` | No enlaza Instagram | Ningún enlace a instagram.com | sí/no |
| `SIN_VIDEO` | Web sin vídeo | Ni `<video>` ni iframes de YouTube o Vimeo ni tours virtuales (Matterport, Kuula, 3DVista…) en la portada | sí/no |
| `NO_ONLINE_BOOKING` | Sin reserva online | Ninguna herramienta de reservas en `TECH_STACK` ni enlace con texto "reservar", "reserva", "pide cita" hacia una herramienta de reservas | sí/no |
| `WHATSAPP_CONTACTO` | Atienden por WhatsApp | Enlaces `wa.me` o `api.whatsapp.com`, o el botón de un plugin de WordPress (Joinchat, Click to Chat, WP Social Chat) | sí/no |

### Empleo

| id | Qué indica | Cómo se detecta | Valor |
| --- | --- | --- | --- |
| `OPEN_ROLES` | Están contratando | Página de empleo enlazada ("trabaja con nosotros", "empleo", "únete al equipo", "careers") o enlaces a portales (InfoJobs, Greenhouse, Lever, Workable, Ashby) | sí/no + URL |
| `HIRING_ROLE` | Buscan un perfil de marketing | En la página de empleo, palabras de la ficha del cliente. Para Mafix: "community manager", "marketing", "redes sociales", "social media", "diseñador", "fotógrafo", "contenido" | lista de puestos |

En pymes españolas pocas webs publican vacantes, así que estas señales saldrán poco. Se mantienen porque, cuando salen, son muy buenas.

### Contacto

Se calculan en la fase de decisores. Detalle en [03_decisores_y_emails.md](03_decisores_y_emails.md).

| id | Qué indica | Valor |
| --- | --- | --- |
| `CONTACT_FORM_URL` | Tiene formulario de contacto | URL |
| `CONTACT_FOUND` | Se encontró al menos una persona | sí/no |
| `DECISION_MAKER_TITLE` | Cargo de quien decide | texto |
| `LIKELY_OWNER` | Probablemente es el dueño | sí/no |
| `EMAIL_PATTERN` | Formato de email de la empresa | texto (`nombre.apellido`) |
| `EMAIL_STATUS` 💰 | Resultado de la verificación | `verificado`, `arriesgado`, `invalido`, `desconocido` |
| `VARIAS_OFICINAS` *(propia; 2026-12-08)* | Oficinas en dos o más municipios (empresa que crece). Solo las páginas de contacto: direcciones con calle (schema.org o texto) en municipios distintos; en la portada de una inmobiliaria salen las de sus inmuebles. Sin página de contacto, desconocido | lista de municipios / no |

### Descarte *(propia)*

| id | Qué indica | Cómo se detecta | Valor |
| --- | --- | --- | --- |
| `TIPO_NEGOCIO` | Tipo de negocio (inmobiliaria, clínica dental, tienda…) | Palabras de los sectores de la ficha y de `src/radar/datos/tipos_negocio.yaml` en el nombre (4 puntos), la columna de sector del CSV (4), el dominio (3), el título (3), la descripción (2) y los encabezados (1 cada uno, como mucho 3). Gana el tipo con más puntos (src/radar/tipo_negocio.py) | nombre del tipo o no |
| `SECTOR_OBJETIVO` | Es de un sector que el cliente quiere (alto ticket para Mafix) | Su tipo de negocio está en `sectores_objetivo` de la ficha | nombre del sector o no |
| `SECTOR_DESCARTADO` | Es de un sector que el cliente no quiere (hostelería para Mafix) | Su tipo de negocio está en `sectores_descartados`. Ya no descarta (2026-12-08): se informa | nombre del sector o no |

`ES_COMPETIDOR` (palabras de competencia en la portada) se quitó el 2026-12-08 a petición del usuario: daba falsos positivos, como inmobiliarias con un encabezado de "social media".

### Métricas de Instagram *(propia; 2026-12-08)*

Salen de la última lectura de la extensión de Instagram (abajo, "Estudio de redes") y de las medianas de las cuentas del lote. No se guardan: se calculan al puntuar, así cambian solas cuando la extensión lee más cuentas. Solo cuentan las cuentas de la empresa (enlazadas en su web o confirmadas). Con menos de 10 cuentas leídas en el lote, las que comparan con la mediana quedan como desconocidas.

| id | Qué indica | Regla | Valor |
| --- | --- | --- | --- |
| `IG_INTERACCION_BAJA` | Su contenido no engancha | "Me gusta" + comentarios por seguidor por debajo de la mitad de la mediana del lote | sí/no + cifras |
| `IG_PUBLICA_MENOS` | Publica menos que antes | En los últimos 45 días, la mitad o menos de publicaciones que en los 45 anteriores (con 3 o más antes) | sí/no + cifras |
| `IG_A_RACHAS` | Publica a rachas | 21 días seguidos o más sin publicar dentro de los últimos 90 | sí/no + días |
| `IG_AUDIENCIA` | Tiene audiencia | Más seguidores que la mediana del lote | sí/no + cifras |

### Biblioteca de anuncios de Meta *(propia; 2026-12-09)*

Salen de los anuncios que guardó `radar anuncios-meta` o el modo automático (docs/08) y de las medianas del lote. Como las de Instagram, no se guardan: se calculan al puntuar (`src/radar/senales/meta.py`, `src/radar/meta_metricas.py`). Una empresa que aún no se ha buscado no tiene ninguna; una buscada sin anuncios suyos da «no» en las dos primeras. Solo cuentan los anuncios cuyo anunciante es la empresa. `RUNNING_META_ADS` (el píxel en su web) sigue aparte: dice que la web está preparada, estas dicen lo que se ve en la Biblioteca.

| id | Qué indica | Regla | Valor |
| --- | --- | --- | --- |
| `META_ANUNCIA_AHORA` | Anuncia ahora en Meta | Al menos un anuncio suyo activo | sí/no + cifras |
| `META_LO_DEJO` | Anunció y lo dejó | Tuvo anuncios, ninguno activo y el último terminó hace 30 días o más | sí/no + días |
| `META_CAMPANAS_CORTAS` | Prueba y lo quita | Más de la mitad de sus anuncios terminados duraron menos de 14 días (con 3 o más terminados) | sí/no + cifras |
| `META_ALCANCE_BAJO` | Sus anuncios llegan a poca gente | Alcance medio en la UE por anuncio por debajo de la mitad de la mediana del lote (con 10 empresas o más con anuncios) | sí/no + cifras |

## Señales de Sellbird que no se incluyen

| Señal | Motivo |
| --- | --- |
| `REVIEW_RATING`, `REVIEW_COUNT`, `UNCLAIMED_LISTING`, `MAPS_RANK`, `IN_LOCAL_PACK` | Salen de fichas de mapas. El README de Crece prohíbe Google Maps |
| `SERP_RANK` | De pago y orientada a SEO |
| `YC_BACKED`, `ACCELERATOR`, `FUNDING_ROUND` | Pensadas para startups de EE. UU. |
| `REGISTRY_VERIFIED` | No está claro qué registro consulta Sellbird. En España se podría usar el CIF del aviso legal más adelante |

## Estudio de redes *(revisión manual guiada; decidido y hecho el 2026-12-06)*

Para Mafix, el estado de las redes de un negocio es la señal que más dice: si no publica, no hace vídeo o su contenido es pobre, necesita el Sistema de contenido. Por eso el estudio de redes entra en el pipeline como un paso propio.

**Por qué es manual.** Leer las páginas de Instagram, TikTok o Facebook con un programa lo prohíben sus condiciones y su robots.txt, así que Radar prepara el trabajo y una persona mira el perfil en su navegador. La excepción es Instagram con la extensión (abajo), decidida por el usuario.

**Extensión de Instagram** *(decidido por el usuario y hecho el 2026-12-07; pendiente del abogado, docs/05)*. Una extensión de Chrome o Edge (`extension-instagram/`) lee sola las cuentas de Instagram del lote, en el navegador y con la sesión de Instagram de quien la usa:
- Recorre la cola del lote: empresas con su Instagram conocido (lo enlaza su web o se anotó), sin lectura de la extensión en 60 días ni revisión a mano reciente. Primero las nunca leídas; después, las lecturas caducadas. Sin cuenta conocida no hay nada que abrir.
- Abre cada perfil en una pestaña aparte, **uno cada 10 segundos**, lee las cifras que carga la propia página (no hace clic ni se desplaza) y se las manda al panel. Se guardan como revisión de Instagram con autor `extension-instagram` y se recalculan las señales del estudio; la evidencia dice "leído por la extensión de Instagram el …" en lugar de "revisado a mano". La calidad del contenido no la lee: se conserva la que anotó una persona. La empresa cuenta como revisada en la cola.
- Lee las primeras publicaciones que carga el perfil (unas 12): si todas son de los últimos 90 días, la ficha dice "o más". Cuenta privada: solo seguidores y número de publicaciones. Cuenta que no existe (la web enlaza una antigua): queda anotada y la empresa sale la primera en la cola del estudio de redes para buscarla a mano.
- Se para sola si Instagram pide iniciar sesión o verificar la cuenta (no intenta esquivarlo), si el panel no responde o rechaza el token, o tras 5 errores seguidos (señal de que Instagram ha cambiado su página).
- **Métricas en la ficha de la empresa** (panel): seguidores, publicaciones en total, días desde la última, publicaciones en 90 días y por semana, reels en 90 días (y qué parte son), interacción ("me gusta" + comentarios por publicación, en las 12 últimas, y sobre los seguidores), comentarios por publicación, vistas por reel, publicaciones por mes (6 meses), interacción por formato (reels, vídeos, carruseles, imágenes), las 3 publicaciones con más interacción (con su enlace), la bio y la web del perfil. Debajo, unas frases con lo que dicen las cifras: cuenta parada, publica a rachas, publica menos (o más) que antes, sin reels, qué formato funciona mejor y, si hay al menos 3 cuentas en el lote, cómo está frente a la mediana del lote. No se compara con cifras del sector: Radar no se las inventa. Si el dueño oculta los "me gusta", la interacción no se puede medir y se dice.
- No se ven guardados, compartidos ni a quién sigue la cuenta. Del texto de cada publicación solo se cuentan los hashtags; el texto no se guarda.
- **Búsqueda por el nombre** (decidido por el usuario el 2026-12-07): después de los perfiles conocidos, la extensión pulsa el botón de búsqueda de Instagram y escribe en la barra el nombre de la tabla de cada empresa sin Instagram conocido que no tiene web o cuya web bloquea a Radar con un antibots (de su web no sale el enlace a su Instagram; decidido por el usuario el mismo día) y, después, las que tienen web legible que no enlaza ningún Instagram (2026-12-08, para no pagar SerpApi; solo si ya se calculó `REDES_ENLAZADAS`) (una búsqueda por empresa, al mismo ritmo) y manda al panel el usuario y el nombre de las cuentas que salen. Solo deciden los **3 primeros resultados**, en su orden (decidido por el usuario el 2026-12-09): los toma de la respuesta de Instagram a la búsqueda o, si no llega, de los perfiles que aparecen bajo la barra. El panel se queda solo con las que encajan con el nombre: tienen que salir todas sus palabras que distinguen (no "inmobiliaria", "agencia", "servicios"…), todas dentro del usuario o todas en el nombre de la cuenta (repartidas no vale: 2026-12-09); entre varias, gana la que es el nombre entero. Del resto de cuentas no se guarda nada. La mejor se lee a continuación: si el teléfono de la tabla sale en su bio o en su teléfono de contacto, o si enlaza la web de la empresa, se confirma sola; si no, sus cifras se guardan pero no cuentan (ni en las señales ni en las medianas del lote) hasta que una persona la confirme en "Buscar webs". Al descartarla se borra lo leído de ella. El teléfono del perfil solo se usa para comparar: no se guarda. Desde el 2026-12-09: se busca el nombre sin lo que va tras un guion o un paréntesis (la oficina: «LÓPEZ de inmuebles - centro» → «lopez de inmuebles»); si esa búsqueda no da ninguna cuenta que encaje y la empresa tiene web, se hace una segunda, justo después, con el nombre de su web (`pisosejemplo`), y encaja la cuenta que lo lleva entero en su usuario o en su nombre. Como mucho dos búsquedas por empresa. Si la cuenta que enlaza su web no existe (lo dice la extensión), se busca como si no tuviera ninguna, y la que se encuentre se lee en su lugar.
- Cómo se instala y se usa: página "Extensión" del panel y README.

**Quién entra en la cola.** Las empresas del lote no descartadas y con quien decide (también las del plan B): las que pueden salir en una campaña, incluidas las de C, que pueden subir a B con lo que se anote. Primero las pendientes y las caducadas, por grupo y encaje; al final las revisadas. `radar redes --lote <lote>` la lista en la terminal y el panel la recorre ("Estudio de redes").

**Cómo se encuentra el perfil.** Para cada red (Instagram, Facebook y TikTok) la cola enlaza el perfil que ya se anotó, el que enlaza la web (`REDES_ENLAZADAS`) o, si no hay ninguno, una búsqueda ya preparada (`site:instagram.com "nombre del negocio" municipio`) que la persona abre con un clic. Radar no hace esa búsqueda: las condiciones de Google y su robots.txt no permiten buscar con un programa. Hacerla automática con una API oficial de búsqueda es una ampliación (docs/06). Con el perfil delante, son unos 2 minutos por empresa. Al guardar, el panel pasa a la siguiente.

**Cuánto vale una revisión.** 60 días (`estudio_redes.validez_dias` en `patrones_senales.yaml`). Después la empresa vuelve a la cola como caducada; sus señales siguen contando hasta que se revise otra vez. Cuenta la última revisión de cada red y se guarda el historial (`redes_revisadas`).

**Qué se anota**, por red (Instagram siempre; Facebook y TikTok si se revisan), en un formulario del panel. Lo que se escribe se comprueba: el enlace tiene que ser de esa red (o `@usuario` en Instagram y TikTok), la fecha no puede ser futura, las cifras admiten "1.240" o "12,5 mil", no puede haber más reels que publicaciones, y si la última publicación tiene más de 90 días no puede haber publicaciones en esos 90 días.

| Campo | Ejemplo |
| --- | --- |
| Perfil | instagram.com/clinicaejemplo, o "no tiene" |
| Última publicación | 2026-06-12 |
| Publicaciones en los últimos 90 días | 2 |
| Reels o vídeos en los últimos 90 días | 0 |
| Seguidores | 1.240 |
| Calidad del contenido | pobre: fotos de banco o de móvil sin cuidar, sin caras del equipo, sin texto que venda; mejorable: cuidada, pero sin vídeo o sin constancia; buena: no necesita ayuda con el contenido |
| Nota | texto corto, por ejemplo "solo publica promociones" |

**Señales que salen** (confianza alta, porque las anota una persona; `url_origen` es el perfil):

| id | Qué indica | Regla | Valor |
| --- | --- | --- | --- |
| `SIN_REDES` | No tiene perfil en ninguna red revisada | Ninguna de las redes revisadas tiene perfil | sí/no |
| `REDES_ABANDONADAS` | Redes paradas | Su publicación más reciente, de todas sus redes, tiene más de 90 días el día de la revisión (configurable). Sin fecha: sí si no hay ninguna publicación en 90 días | sí/no + fecha |
| `POCA_ACTIVIDAD_REDES` | Publica poco | Menos de 6 publicaciones en 90 días en su red más activa (menos de una cada dos semanas; configurable) | sí/no + número |
| `SIN_REELS` | No hace vídeo en redes | Ningún reel ni vídeo en 90 días en ninguna red | sí/no |
| `CONTENIDO_POBRE` | Contenido de baja calidad | Todas sus redes con calidad anotada están marcadas como "pobre" | sí/no + nota |
| `SEGUIDORES_INSTAGRAM` | Tamaño de su audiencia | El número anotado (0 si no tiene Instagram) | número |

- La evidencia es una frase lista para el email: "Instagram @clinicaejemplo: última publicación el 12 de junio de 2026 (revisado a mano el 2026-12-06)". Si una de estas es la señal principal, va a la columna `evidencia` de `smartlead.csv`, como cualquier otra. Además, la columna `redes` lleva siempre el resumen del estudio ("Instagram @clinicaejemplo: última publicación el 12 de junio de 2026 · ninguna publicación y ningún reel en 90 días · 1.240 seguidores · contenido pobre"), para que el primer email hable de sus redes.
- Sin revisar no hay observación: no suman ni restan. Si no tiene perfil en ninguna red, `SIN_REDES` es sí y las de actividad son no (no se cuenta dos veces). Un dato que no se anotó deja su señal `desconocido`.
- Se calculan al guardar la revisión, no con `radar senales`. El grupo del panel las tiene en cuenta al momento; para los archivos, se vuelve a exportar (puntúa antes).
- Si se revisó su Instagram, `SIN_INSTAGRAM` sale de lo que vio la persona y no de los enlaces de la web: muchas webs no enlazan un Instagram que sí existe.
- Los umbrales (90 días, 6 publicaciones, 60 días de validez) están en `src/radar/datos/patrones_senales.yaml`, apartado `estudio_redes`.
- Solo se anotan datos agregados de la cuenta del negocio. Nada de sus seguidores, comentarios, fotos ni cuentas personales (docs/05).
- En la ficha de Mafix, `REDES_ABANDONADAS`, `SIN_REDES` y `CONTENIDO_POBRE` sustituyen a `revision_manual:redes_abandonadas` como señales clave, y `SIN_REELS` (2) y `POCA_ACTIVIDAD_REDES` (1) suman al encaje. Todas cuentan para el Sistema de contenido.

## Otras señales de Mafix que quedan como revisión manual

El plan piloto (documento aparte, fuera del repositorio) pide comprobar a mano:
- Anuncios activos con poca calidad visual.
- Apertura reciente o cambio de local.

Para los anuncios, la ficha de la empresa enlaza la búsqueda de su nombre en la Biblioteca de anuncios de Meta (anuncios activos en España), y hay dos campos: «anuncios activos» y «sus anuncios usan vídeo» (`anuncios_con_video`; docs/06, ampliación 7, primer paso a mano). Con anuncios y sin vídeo, la plantilla de Mafix era `captacion_anuncios_sin_video`; desde el 2026-12-12 Mafix tiene solo tres casos (docs/07) y el de anuncios sale de las señales de la Biblioteca de Meta.

El panel tiene un campo por empresa para anotar estas revisiones (`revisiones_manuales`: sí/no, nota, fecha y quién), y la ficha del cliente puede usarlas como señal clave (`revision_manual:anuncios_activos`…). El campo `redes_abandonadas` ya no está en el formulario: lo sustituye el estudio de redes. Las revisiones antiguas se conservan, y una ficha aún puede usar `revision_manual:redes_abandonadas`.
