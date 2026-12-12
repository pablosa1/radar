# 01. Especificación funcional

## Objetivo

Convertir una lista de webs de empresas en una lista de contactos verificados, agrupados por prioridad, con la evidencia de cada dato. Debe costar poco: todo es gratis salvo la verificación de email, que gasta créditos y se hace solo al final y sobre lo que ha pasado los filtros, y dos fuentes opcionales de pago para las empresas cuya web no da ningún nombre (BORME vía LibreBOR y Hunter), siempre con tope de créditos. Para el BORME hay también un índice propio y gratis, sacado de los datos abiertos del BOE.

## Alcance

**Entra:**
- Importar un CSV de empresas.
- Analizar la web de cada empresa y detectar señales.
- Encontrar hasta 2 personas que deciden por empresa.
- Deducir y verificar sus emails.
- Puntuar según la ficha del cliente (grupos A, B, C).
- Exportar a CSV y consultar en un panel local.

**No entra:**
- Buscar empresas nuevas. La lista llega hecha.
- Escribir o enviar emails, gestionar respuestas. Eso es Smartlead.
- Leer LinkedIn, Google Maps, TikTok o Facebook con un programa. De la web solo se anota si **enlaza** a esas redes. Instagram lo lee la **extensión del navegador** (decidido por el usuario, pendiente del abogado; docs/05) y el estudio de redes lo hace una persona en el panel (paso 7b). Las demás fuentes fuera de la web de la empresa son el CSV de entrada, SerpApi (para encontrar webs), el BORME (datos abiertos del BOE o LibreBOR) y la búsqueda por dominio de Hunter.
- Comprobación de buzón por SMTP propia.
- Usar IA. La primera versión funciona solo con reglas; ver la sección "IA" al final.

## Flujo

Cada fase se puede ejecutar por separado, repetir sin duplicar datos y reanudar si se corta. Cada fase anuncia antes cuántas empresas va a procesar y, si gasta créditos, cuánto. El esquema con los comandos y el panel está en [00_pipeline.md](00_pipeline.md).

```
CSV de empresas
  │
  1. IMPORTAR      normaliza dominios, quita duplicados, crea el lote
  │                fila sin web = sin web en Google Maps (señal SIN_WEB_MAPS)
  │
  1b. BUSCAR WEB   dominios formados con el nombre                              (gratis)
  │                + opcional: webs que propone SerpApi (nombre y municipio)    (de pago)
  │                cada web se cruza con la fila (teléfono, nombre, municipio,
  │                código postal, calle): alta → se asigna; media → se confirma
  │                o se pega a mano en el panel; oficina de franquicia → web de su marca
  │                + extensión de Instagram: busca su Instagram por el nombre    (navegador)
  │
  2. EXCLUIR       cruza con la lista de exclusión central (dominio y email)
  │
  3. PERFIL        3 peticiones por empresa: portada, robots.txt, sitemap.xml   (gratis)
  │                + 1 opcional: contenedor público de Google Tag Manager
  │                + hasta 3 sub-sitemaps y 3 fichas de inmueble del sitemap
  │                si redirige a su dominio nuevo (misma marca), se perfila ese
  │
  4. SEÑALES       reglas sobre lo descargado; cada señal guarda su evidencia   (gratis)
  │                + tipo de negocio (nombre, categoría del CSV, dominio, portada)
  │
  5. DECISORES     hasta 6 páginas internas (equipo, nosotros, aviso legal…)    (gratis)
  │                hasta 2 personas por empresa, juntando las del CSV de entrada
  │
  5b. OTRAS FUENTES, opcional, solo empresas sin persona:
  │                administradores en el BORME con el índice propio             (gratis)
  │                (radar indexar-borme una vez, luego radar borme), o vía
  │                LibreBOR (radar borme --librebor), y como último recurso     (de pago)
  │                la búsqueda por dominio de Hunter (radar hunter)
  │
  6. EMAIL         formato de la empresa → email candidato                      (gratis)
  │
  6b. DIRECCIONES  calle, código postal y coordenadas de lo ya descargado        (gratis,
  │                (schema.org, mapas incrustados, texto) → mapa del panel        sin peticiones)
  │
  7. VERIFICAR     1 comprobación por persona con el verificador elegido        (de pago)
  │                solo empresas no excluidas y con persona encontrada
  │
  7b. REDES        extensión de Instagram: métricas de cada cuenta y búsqueda     (navegador,
  │                por el nombre (sin web o con antibots) → señales IG_*          en paralelo)
  │                estudio de redes a mano en el panel: perfil, última            (gratis,
  │                publicación, reels, seguidores, calidad → señales              manual)
  │
  8. PUNTUAR       grupo A / B / C / descartada (potencial) y contacto aparte,
  │                según la ficha del cliente; siempre al día (motor de la tabla)
  │
  9. EXPORTAR      CSV para Smartlead + CSV completo + CSV de descartes
                   (+ CSV del plan B: genérico a la atención de quien decide)
```

### 1. Importar

- Entrada: CSV en UTF-8 o Windows-1252, separado por `,` o `;`, porque Excel en español exporta con `;`. Se detecta solo.
- Columna obligatoria: `web`. Opcionales y reconocidas: `nombre`, `municipio`, `sector`, `telefono`, `fuente`, `provincia`, `codigo_postal` (o `cp`) y `empleados`. Conviene traer `sector`, `provincia` o código postal y `empleados`: deciden el servicio y los descartes de la ficha. Cualquier otra columna se guarda tal cual y vuelve en la exportación.
- Si el CSV trae quién decide (`decisor`, `persona_contacto`, `propietario`, `gerente`…, y su `cargo`), ese nombre se guarda aparte como candidato y `radar decisores` lo junta con lo que encuentre en la web. Ver [03_decisores_y_emails.md](03_decisores_y_emails.md), apartado 1b.
- Normalización: quitar `http(s)://`, `www.`, rutas y parámetros. `https://www.bar-ejemplo.es/carta?x=1` → `bar-ejemplo.es`.
- Duplicados: mismo dominio en el mismo lote = una empresa. Mismo dominio ya analizado en otro lote = se reutiliza su perfil si es reciente (caché, por defecto 90 días).
- Filas sin web o con web inválida: se guardan con estado `sin_web` y el motivo (`sin_web_origen`). El CSV sale de Google Maps: una fila sin web es un negocio que no tiene web en su ficha de Maps, y eso es la señal `SIN_WEB_MAPS`. Si no se le encuentra la web (paso 1b), aparece en el CSV de descartes.
- Cada importación crea un **lote** con nombre, cliente, fecha y archivo de origen.

### 1b. Buscar la web

Para las filas sin web, con nombre y no excluidas (`radar buscar-web --lote <lote>`; también es el primer paso de `radar todo`):

- Con el nombre se forman hasta 6 dominios probables, sin la forma jurídica: "Clínica Dental Sonrisa S.L." → `clinicadentalsonrisa.es`, `clinicadentalsonrisa.com`, `clinica-dental-sonrisa.es`… (también sin "de", "la", "y"…).
- De cada uno: si existe (DNS), robots.txt y, si lo permite, la portada, con el mismo cliente y ritmo del perfil. Nunca redes sociales, directorios ni dominios excluidos o que ya son de otra empresa.
- Con `--buscador serpapi --max-creditos N`, para las que siguen sin web: una búsqueda por empresa en SerpApi con su nombre y su municipio (1 crédito; estimación, saldo y confirmación antes, como Hunter). De los resultados se quitan redes, directorios y dominios excluidos, y se visitan como mucho 5 webs: su portada y, si no coincide, la página exacta del resultado (p. ej. la de su oficina). Es necesario porque el nombre de la web muchas veces no se parece al de la empresa. Ver docs/05, "Buscadores".
- **Web de su marca** (decidido por el usuario el 2026-12-07): una oficina de franquicia o cadena (Solvia, por ejemplo) no tiene web propia, usa la de su marca, y esa web puede ser ya la de otra oficina del lote. Antes se descartaba ("ya es la web de otra empresa"); ahora, si su teléfono sale en la página de su oficina dentro de esa web, se guarda como su **web de marca** (`empresas.web_marca`, la URL de esa página). Deja de contar como sin web (`SIN_WEB_MAPS` y `NO_WEBSITE` dicen no), pero no se perfila: la web de la central daría los decisores y emails de la central, no los de la oficina. Si coincide con menos, o es una página interna de una web que no tiene nadie, queda por confirmar en el panel con dos botones: "Es su web" o "Es la web de su marca".
- **Su Instagram, con la extensión** (decidido por el usuario el 2026-12-07): después de leer los perfiles conocidos, la extensión de Instagram (docs/02) busca en Instagram el nombre de la tabla de cada empresa sin Instagram conocido que no tiene web o cuya web bloquea a Radar con un antibots (de su web no sale el enlace a su Instagram; decidido por el usuario el mismo día). Desde el 2026-12-08 (decidido por el usuario, para no pagar SerpApi), después de esas también las que tienen web legible pero no enlaza ningún Instagram (solo si ya se calculó `REDES_ENLAZADAS`). Se guardan solo las cuentas que encajan con el nombre (como mucho 3) y se lee la mejor. Se confirma sola si el teléfono de la tabla sale en su perfil (bio o teléfono de contacto) o si enlaza la web de la empresa; si no, se confirma o se descarta en "Buscar webs". Si la cuenta confirmada enlaza una web, se asigna como su web (método `instagram`); si solo está propuesta, la web queda por confirmar.
- Solo vale si la web es de ese negocio: la portada se cruza con los datos de su fila. Se asigna sola (confianza alta) con su **teléfono**, o con su **nombre y su código postal o su calle** (columna dirección/Address). Queda **por confirmar** en el panel (confianza media) con su **nombre y su municipio**, o con su código postal y su calle sin el nombre. Si no, no se asigna.
- **Antes de buscar, lo que ya hay en la base** (2026-12-12): la web de su propia ficha de Google Maps se asigna (método `maps`); la de otra ficha de Maps enlazada a ella, la de su ficha si ya es de otra empresa, o la de otra empresa o ficha con su mismo teléfono (método `telefono`; no si ese teléfono sale en más de 3 webs) quedan por confirmar.
- **Sin buscar:** las fichas vacías y los edificios (`FICHA_SIN_DATOS`, `NO_ES_NEGOCIO`, docs/02).
- **Al probar una web** también se leen, si robots.txt lo deja, hasta 2 páginas de contacto, aviso legal o «quiénes somos» que enlaza la portada, y se cruzan junto con ella.
- **Comprobación sola de las propuestas** (decidido por el usuario el 2026-12-12): al final de `radar buscar-web` y del paso del enriquecimiento, cada web por confirmar (Instagram, buscador, Maps, teléfono, nombre con municipio) se prueba igual. Con confianza alta se asigna (o como web de su marca, si ya es de otra empresa) y, si la enlazaba su Instagram propuesto, la cuenta queda confirmada. Si la web se lee y no sale nada de su fila, o el dominio ya no existe, deja de proponerse. Si no se pudo leer, se vuelve a probar la próxima vez.
- El resto, a mano en el panel ("Buscar webs" en cada lote): la búsqueda ya preparada la abre una persona en su navegador y pega la web (o la de su marca). Radar no lee las páginas de Google: solo pregunta a SerpApi.
- Al asignar una web, la empresa queda pendiente de perfil y sigue el pipeline (`radar perfil`…). Cada dominio probado se guarda en `webs_buscadas` con su resultado. Sin `--forzar` no se repite la búsqueda.

### 2. Excluir

Antes de gastar nada, se marca como `excluida` toda empresa cuyo dominio esté en la lista de exclusión central. La lista también guarda emails sueltos. Se vuelve a cruzar justo antes de verificar y justo antes de exportar, por si la lista ha cambiado.

### 3. Perfil

Tres peticiones por dominio, como en Sellbird:
1. `https://dominio/` (siguiendo redirecciones, máximo 5).
2. `https://dominio/robots.txt`.
3. `https://dominio/sitemap.xml`, o el sitemap que indique robots.txt.

Si el sitemap es un índice, se leen hasta 3 sub-sitemaps (primero el del blog, después el de inmuebles). Si el sitemap lista fichas de inmueble, se leen las 3 más recientes (las de `lastmod` más nueva que robots.txt permita): de ellas salen el precio, las fotos y el vídeo de sus inmuebles (docs/02, `CARTERA_PREMIUM`, `POCAS_FOTOS` e `INMUEBLES_SIN_VIDEO`).

Opcional (configurable, activado por defecto): si la portada carga Google Tag Manager (`GTM-XXXX`), se descarga el contenedor público `https://www.googletagmanager.com/gtm.js?id=GTM-XXXX`. Ahí suelen estar el píxel de Meta y la etiqueta de Google Ads, que no aparecen en el HTML.

Si `robots.txt` prohíbe la portada para nuestro identificador, no se descarga y la empresa queda como `bloqueada_robots`.

**Redirecciones:** se siguen como mucho 5. Si la web redirige a otro dominio que parece el nuevo de la misma empresa (misma marca con otra terminación, la marca con algo más o las partes del dominio juntas: `inmovegamurcia.com` → `inmovegamurcia.es`), se perfila ese y pasa a ser su web, también si bloquea a Radar (antibots o robots). No si es de otra empresa del registro, una red social o un directorio, o está excluido.

Estados posibles del perfil: `ok`, `sin_web`, `caida` (error de conexión o 5xx), `no_encontrada` (404 o dominio sin DNS), `bloqueada_robots`, `bloqueada_antibots` (desafío antibots o portada 401/403: se revisa a mano), `aparcada` (dominio en venta o página por defecto del hosting), `redirige_fuera` (la web redirige a otro dominio: se guarda el destino).

### 4. Señales

Ver [02_senales.md](02_senales.md). Cada señal guarda: valor, evidencia (el fragmento o la URL que la justifica), URL de origen y fecha.

### 5 y 6. Decisores y email

Ver [03_decisores_y_emails.md](03_decisores_y_emails.md). Las otras fuentes (CSV, BORME y Hunter), su coste y sus reglas, en su apartado 1b. `radar borme` busca en el índice propio del BORME (gratis; antes hay que indexar las provincias con `radar indexar-borme`). `radar borme --librebor` y `radar hunter` piden `--max-creditos`, muestran la estimación y el saldo y piden confirmación, como `radar verificar`. En `radar todo` solo se ejecutan si se da `--borme` (índice propio), `--max-creditos-borme` (LibreBOR) o `--max-creditos-hunter`.

### 6b. Direcciones

`radar direcciones` saca la dirección física de cada empresa de las páginas ya descargadas (portada, contacto, aviso legal), sin peticiones nuevas. Ver [03_decisores_y_emails.md](03_decisores_y_emails.md), apartado 5. El mapa del panel la usa; si no hay, el centro de su municipio.

### 7. Verificar

- Antes de empezar: muestra cuántos emails se van a verificar y cuántos créditos se estiman. Pide confirmación, salvo que se pase `--si`.
- Límite de créditos por ejecución (`--max-creditos`), obligatorio.
- No se reverifica un email comprobado hace menos de 90 días.
- Nunca se verifica un email de una empresa excluida.
- Con el plan B de la ficha (`alternativa_generico`), al final se comprueba el genérico de las empresas con persona cuyo email no ha salido verificado (docs/03).

### 7b. Redes: extensión de Instagram y estudio de redes

La **extensión de Instagram** (`extension-instagram/`, Chrome o Edge) recorre sola, con la sesión de quien la usa, las cuentas de Instagram del lote y manda sus cifras al panel; también busca por el nombre las de las empresas sin web o con antibots. De esas cifras, comparadas con la mediana del lote, salen las señales `IG_*` (docs/02). Va en paralelo al resto del pipeline: cada lectura nueva rehace la puntuación.

Radar no visita redes sociales: prepara una cola con las empresas que pueden salir en una campaña y una persona revisa su perfil en el navegador y rellena unos datos en el panel. De ahí salen las señales de redes (`REDES_ABANDONADAS`, `SIN_REELS`, `CONTENIDO_POBRE`…). Qué se anota, las reglas y por qué es manual, en [02_senales.md](02_senales.md), apartado "Estudio de redes". Es opcional: sin revisar, esas señales no cuentan, y se puede volver a puntuar después. `radar redes --lote <lote>` lista la cola; se rellena en el panel, en "Estudio de redes", que al guardar pasa a la siguiente.

### 8. Puntuar

Según la ficha del cliente (formato en [04_arquitectura.md](04_arquitectura.md)). El **grupo** mide el potencial de la empresa para el cliente; si ya se le puede escribir es otra cosa, el **contacto**, que se enseña aparte y decide qué se exporta (cambio del 2026-12-08: antes A y B exigían un email de persona verificado y, hasta verificar, todo el lote quedaba en C).

| Grupo | Regla |
| --- | --- |
| **A** | Al menos una de las señales clave de la ficha y las de `requisitos_a` (sector objetivo para Mafix) |
| **B** | Encaje (suma de pesos de sus señales) igual o mayor que `umbral_b` |
| **C** | El resto: encaje bajo |
| **Descartada** | Solo lo que el cliente no puede atender: excluida, cerrada definitivamente según Google Maps (extensión de Maps, desde el 2026-12-09), fuera de zona o de tamaño, ningún servicio posible o una señal de `descartar_si` |

No descartan: no tener web, una web caída, no tener email ni ser de un tipo de negocio que no es objetivo (en un mismo lote hay tipos distintos y a todos se les aplica la misma lógica; decidido por el usuario el 2026-12-08).

| Contacto | Qué es |
| --- | --- |
| **listo** | Email de persona `verificado` (o `arriesgado`, si la ficha los acepta) |
| **plan B** | Genérico verificado y sabemos quién decide (si la ficha lo activa) |
| **por verificar**, **arriesgado**, **genérico** | Hay email, pero todavía no se puede usar |
| **sin email** | Ninguno; el motivo dice por qué (sin web, web caída o con antibots, no se encontró…) |

Cada empresa guarda el motivo de su grupo y su contacto, en texto legible: "A: píxel de Meta · encaje 9 (…) · contacto: solo email genérico".

**Tipo de negocio** (inmobiliaria, clínica dental, tienda…): sale del nombre, la columna de sector del CSV, el dominio y el título, la descripción y los encabezados de la portada (gana el tipo con más puntos). Los tipos son los sectores de la ficha más los de `src/radar/datos/tipos_negocio.yaml`. Es sector objetivo si la ficha lo tiene en `sectores_objetivo`. Se ve y se filtra en el panel.

**Siempre al día:** cualquier cambio en los datos de una empresa (una fase, una revisión en el panel, una lectura de la extensión, una verificación, una exclusión) deja vieja la puntuación guardada del lote, que se rehace sola al leerla (`src/radar/motor.py`). La tabla del lote, la lista de lotes, el enriquecimiento y las exportaciones dicen lo mismo.

**Plan B** (si la ficha lo activa): una empresa A o B sin email de persona utilizable, pero de la que sabemos quién decide y con el genérico verificado, lleva además una **alternativa** (su grupo) y sale en un archivo aparte para escribir al genérico a la atención de esa persona.

### 9. Exportar

Tres archivos por lote (cuatro con el plan B), en `exportaciones/<lote>/`:

1. **`smartlead.csv`**: solo grupos elegidos (por defecto A y B) con el contacto listo, una fila por persona. Columnas: `email`, `first_name`, `last_name`, `company_name`, `website`, `cargo`, `grupo`, `senal_principal`, `evidencia`, `redes` (resumen del estudio de redes, vacío si no se revisó), `municipio`, `servicio`, `plantilla`, `oferta_entrada`, `sector` (servicio de la ficha que proponer, la plantilla de Smartlead que le toca según las reglas de la ficha, docs/07, y su oferta de entrada) y `origen_contacto` (de dónde salió la persona: web de la empresa, CSV de entrada, BORME o Hunter, para poder decírselo; artículo 14 del RGPD). Los nombres de las columnas propias se mapean en Smartlead al importar.
2. **`completo.csv`**: todas las empresas con todas las señales en columnas, tipo de negocio, grupo, contacto, personas (con su fuente), emails, estados, motivos y la alternativa del plan B.
3. **`descartes.csv`**: empresas descartadas y por qué.
4. **`smartlead_generico.csv`** (plan B): empresas con alternativa A o B, una fila con el genérico verificado y el nombre y cargo de quien decide. Mismas columnas que `smartlead.csv`, para una campaña aparte.

Al exportar se registra qué emails salieron, a qué persona, en qué lote y cuándo, para no cargar dos veces el mismo contacto ni escribir a la misma persona por su email y por el genérico.

## Rendimiento esperado

Para unas 660 empresas al mes (volumen del README): con un máximo de 1 petición por segundo por dominio y 10 dominios en paralelo, el perfil de 660 empresas tarda unos 5–10 minutos. La verificación depende del proveedor.

## IA (fuera de la primera versión)

Todo se hace con reglas. Más adelante se puede añadir un paso opcional con IA para casos que las reglas no resuelven, como sacar nombre y cargo de un párrafo libre. Debe ir detrás de un interruptor y registrar qué dato vino de la IA. Esta y otras ampliaciones posibles están en [06_ampliaciones.md](06_ampliaciones.md).

## Criterios de aceptación de la versión 1

- Con un CSV de 50 empresas reales de Murcia, se completa el flujo de principio a fin sin errores sin tratar.
- Cada señal, persona y email del panel muestra de dónde salió y cuándo.
- Ningún email excluido o no verificado aparece en `smartlead.csv`.
- Repetir cualquier fase no duplica filas ni gasta créditos otra vez.
- Las pruebas automáticas pasan sin conexión a internet (HTML guardado como fixtures).
