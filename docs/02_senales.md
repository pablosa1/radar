# 02. Catálogo de señales

Sellbird recoge 29 señales. Radar implementa las que se pueden sacar **de la propia web de la empresa, gratis y sin Google Maps**, más unas cuantas propias pensadas para España y para clientes como Mafix.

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
| `NO_WEBSITE` | No tiene web utilizable | Estado del perfil: `sin_web`, `no_encontrada`, `caida`, `aparcada` | sí/no |
| `SITE_PAGE_COUNT` | Tamaño de la web | Número de URLs en el sitemap. Si es un índice, se leen sus sub-sitemaps (primero el del blog o las entradas) hasta contar 300 páginas o leer 3 sub-sitemaps. El perfil los descarga; la señal solo cuenta | número exacto si hay menos de 300 y se leyó todo; `300+`; o `al menos N` si se acabó el tope |
| `TECH_STACK` | Herramientas que usa | Huellas en HTML, cabeceras y scripts: CMS (WordPress, Wix, Shopify, Squarespace, Webflow, PrestaShop, Joomla), analítica (GA4, GTM, Hotjar), marketing (HubSpot, Mailchimp, Klaviyo), reservas (TheFork, CoverManager, OpenTable, Booksy, Treatwell, Calendly), pedidos (Glovo, Just Eat, Uber Eats), chat (WhatsApp, Tidio) | lista |
| `NO_SCHEMA_MARKUP` | SEO técnico descuidado | Ningún `<script type="application/ld+json">` ni microdatos en la portada | sí/no |
| `BLOCKS_AI_CRAWLERS` | Bloquean a la IA | robots.txt prohíbe GPTBot, ClaudeBot, CCBot, Google-Extended o PerplexityBot | sí/no |
| `BLOG_STALE` | Web abandonada | La fecha más reciente de las entradas de blog en el sitemap (`lastmod` en rutas tipo `/blog/`, `/noticias/`, `/post/`) tiene más de 180 días. Configurable | sí/no + fecha |
| `COPYRIGHT_ANTIGUO` *(propia)* | Web sin actualizar | El año del pie (`© 2019`) es anterior al año actual menos 1 | sí/no + año |
| `INCUMBENT_AGENCY` | Agencia que les hizo la web | Frases en el pie: "diseñado por", "desarrollado por", "diseño web", "web by", "made by", "powered by" + enlace externo. Se guarda el nombre y el dominio de la agencia | texto |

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
| `SIN_VIDEO` | Web sin vídeo | Ni `<video>` ni iframes de YouTube o Vimeo en la portada | sí/no |
| `NO_ONLINE_BOOKING` | Sin reserva online | Ninguna herramienta de reservas en `TECH_STACK` ni enlace con texto "reservar", "reserva", "pide cita" hacia una herramienta de reservas | sí/no |
| `WHATSAPP_CONTACTO` | Atienden por WhatsApp | Enlaces `wa.me` o `api.whatsapp.com` | sí/no |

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

### Descarte *(propia)*

| id | Qué indica | Cómo se detecta | Valor |
| --- | --- | --- | --- |
| `ES_COMPETIDOR` | La empresa es competencia del cliente | Palabras de la ficha en el título, la descripción y los encabezados. Para Mafix: "agencia de marketing", "social media", "community manager", "marketing digital", "agencia de publicidad" | sí/no + palabra encontrada |
| `SECTOR_OBJETIVO` | Es de un sector que el cliente quiere (alto ticket para Mafix) | Palabras de `sectores_objetivo` de la ficha en el título, la descripción y los encabezados. Al puntuar también cuenta la columna `sector` del CSV | nombre del sector o no |
| `SECTOR_DESCARTADO` | Es de un sector que el cliente no quiere (hostelería para Mafix) | Igual, con `sectores_descartados`. Descarta solo si no es también un sector objetivo | nombre del sector o no |

## Señales de Sellbird que no se incluyen

| Señal | Motivo |
| --- | --- |
| `REVIEW_RATING`, `REVIEW_COUNT`, `UNCLAIMED_LISTING`, `MAPS_RANK`, `IN_LOCAL_PACK` | Salen de fichas de mapas. El README de Crece prohíbe Google Maps |
| `SERP_RANK` | De pago y orientada a SEO |
| `YC_BACKED`, `ACCELERATOR`, `FUNDING_ROUND` | Pensadas para startups de EE. UU. |
| `REGISTRY_VERIFIED` | No está claro qué registro consulta Sellbird. En España se podría usar el CIF del aviso legal más adelante |

## Señales de Mafix que quedan como revisión manual

El [plan piloto](../../Plan_Piloto_Murcia.md) pide comprobar a mano, sin extraer datos de redes:
- Redes sin publicar desde hace meses o con fotos de baja calidad.
- Anuncios activos con poca calidad visual.
- Apertura reciente o cambio de local.

El panel tendrá un campo por empresa para anotar estas revisiones (`revision_manual`: texto + fecha + quién), y la ficha del cliente puede usarlas como señal clave.
