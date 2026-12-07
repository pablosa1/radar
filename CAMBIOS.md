# Cambios

## Estado actual

- **Hecho:** fases 0 a 7: el plan de PROMPT_INICIO está completo. Las fases 5 a 7 están probadas solo con datos simulados (el panel también se ha abierto sobre el lote real prueba-fase2): la primera verificación real (con créditos) la lanza el usuario.
- **Fase 4:** Prueba real de la fase 4 sobre las 5 webs (22 peticiones): 16 páginas internas útiles, 0 personas (estas inmobiliarias no publican nombres con cargo, solo nombres de pila sueltos), 4 emails genéricos de la propia empresa y 2 razones sociales (una con CIF). En una web, contacto, aviso legal y privacidad devolvían la portada.
- **Ficha de Mafix con la entrevista** (2026-12-05): servicios con zona, sectores objetivo y descartados, empleados y oferta de entrada.
- **Otras fuentes de quien decide** (2026-12-06): columna de decisor del CSV, administradores del BORME vía LibreBOR (`radar borme`) y búsqueda por dominio de Hunter (`radar hunter`). Probado solo con respuestas simuladas: la primera consulta real con créditos la lanza el usuario.
- **Índice propio del BORME y plan B** (2026-12-06): administradores del BORME gratis con los datos abiertos del BOE (`radar indexar-borme`, `radar borme`; LibreBOR pasa a `--librebor`) y escribir al genérico a la atención de quien decide cuando su email no se puede usar (`smartlead_generico.csv`). Probado solo con respuestas simuladas.
- **Estudio de redes** (2026-12-06): paso nuevo del pipeline, manual y guiado por el panel (`radar redes` y "Estudio de redes"), con seis señales para la puntuación y la columna `redes` en `smartlead.csv` (docs/02). Probado solo con datos de prueba.
- **Respuesta al instante a los interesados** (2026-12-06, solo idea): paso nuevo tras el envío que clasifica las respuestas de Smartlead, contesta al momento a los interesados con el enlace al calendario y pasa las bajas a la exclusión (docs/06, punto 14). Cambiaría la regla de que Radar no envía nada: sin decidir ni hacer.
- **Calendario de llamadas compartido con el cliente** (2026-12-06, solo idea): Crece y el cliente ven las mismas llamadas con su ficha y el cliente marca cómo fue (docs/06, punto 13). Falta elegir cómo compartirlo; sin hacer.
- **Direcciones, mapa y enriquecimiento en el panel** (2026-12-07): `radar direcciones` saca la dirección física de lo ya descargado; el panel tiene un mapa propio para filtrar por provincia o por zona y la pantalla "Enriquecimiento de datos", que pasa las fases gratuitas una a una y marca lo que cambia. Probado con webs simuladas; la primera ejecución real desde el panel la lanza el usuario.
- **Coordenadas de la lista en el mapa** (2026-12-07): si el CSV trae latitud/longitud o un enlace de mapa con coordenadas, el mapa y la provincia las usan sin abrir el enlace. Probado con una lista real de 733 inmobiliarias sin dirección ni municipio: 730 situadas (Alicante 312, Murcia 308, Albacete 107, Almería 3); 2 traían coordenadas en el mar y se descartan.
- **Siguiente:** el primer estudio de redes real sobre un lote, la primera indexación real (`radar indexar-borme`, la lanza el usuario; el 2026-12-06 pidió esperar) y `radar borme` sobre un lote, repetir `radar senales` en los lotes (para las señales de sector), la primera verificación real y revisar los resultados en el panel. Pendientes completos en el README; ampliaciones posibles en docs/06.

## Decisiones tomadas

No están en los documentos de `docs/`. No cambiarlas sin hablarlo.

- **Exclusiones:** no se guardan en la empresa. Se calculan cruzando la tabla `exclusiones` cada vez. Una exclusión de dominio cubre sus subdominios.
- **Webs que son redes o directorios** (Instagram, TheFork, Google…): la fila cuenta como `sin_web`. La lista está en `src/radar/datos/plataformas_no_web.yaml`.
- **Filas sin web:** empresa con `dominio` vacío, reconocida por su fila original para no duplicarla al reimportar.
- **Dominios con tildes:** se guardan siempre en Unicode (`cañabar.es`), aunque lleguen en punycode (`xn--…`).
- **Columna `web`:** también se reconoce si se llama `url`, `website`, `página web` o `sitio web`.
- **`--cliente`:** `radar importar` falla si no existe `clientes/<cliente>.yaml`.
- **Mapa sin servicios externos** (2026-12-07): SVG propio con las provincias del IGN, nada de teselas de OpenStreetMap ni de Google (no se puede usar Google Maps, y así el panel sigue sin salir a internet). Las empresas sin coordenadas en su web van al centro de su municipio, más claras.
- **Direcciones sin geocodificador:** solo lo que dice la propia web; el resto, por código postal o municipio contra el CSV del INE. Del aviso legal de un autónomo no se guarda la calle.
- **Enriquecimiento desde el panel sin créditos:** el botón solo pasa fases gratuitas. Verificar, LibreBOR y Hunter siguen en la línea de comandos con `--max-creditos`, para que gastar dinero nunca sea un clic. Un enriquecimiento a la vez; parar solo entre pasos.
- **Proceso:** cada fase se revisa con la skill `code-review` antes del commit y se anota aquí.
- **Identificador:** `RadarBot/0.1 (+mailto:<contacto>)` con un email, porque aún no hay web. docs/05 pide una URL; si `RADAR_CONTACTO` empieza por `http`, se usa como URL.
- **https y http:** se prueba primero https; si no conecta o no contesta, http (queda anotado "sin https").
- **robots.txt:** 4xx = se puede todo; 5xx = la empresa queda `caida`. Un grupo `User-agent: RadarBot` manda sobre `*`. Crawl-delay se respeta hasta 120 s.
- **Redirecciones:** se siguen a mano, como mucho 5. Si llevan a otro sitio no se visita el destino (`redirige_fuera` con el destino en `perfil_detalle`); si llevan a un parking de dominios, `aparcada`.
- **Bloqueo antibots:** estado propio `bloqueada_antibots` para revisarlas a mano. Cuenta un desafío de Cloudflare, Imperva, DataDome o PerimeterX (en robots.txt o en la portada) y una portada 401/403. No se reintenta ni se aplaza. Otros 4xx: `caida`; 404/410: `no_encontrada`.
- **Caídas:** se reintentan en cada ejecución. El resto de estados se reutiliza 90 días (`--forzar` para repetir).
- **Sitemap:** el de robots.txt o `/sitemap.xml`. Si da 404 se guarda igualmente, para distinguir "no tiene" de "no se miró".
- **GTM:** solo el primer contenedor de la portada. Se respeta el robots.txt de Google Tag Manager y su ritmo es común a todas las empresas.
- **Servidores que devuelven la portada para cualquier URL** (caso real en la prueba): si robots.txt es HTML se trata como si no existiera; si el sitemap no es XML se guarda sin contenido y se anota "sin sitemap".
- **Sitemaps índice:** el perfil abre hasta 3 sub-sitemaps (primero el del blog o las entradas) y para en cuanto cuenta 300 páginas. `SITE_PAGE_COUNT` da el número exacto, `300+` o `al menos N`. Límite por empresa: 13 peticiones (docs/05 actualizado). Sin tramos de tamaño por ahora: para Mafix la web no es el foco.
- **Cabeceras HTTP:** solo se guardan las que dicen qué tecnología usa la web (`CABECERAS_UTILES` en `descarga/cache.py`). Nunca cookies.
- **Valor de las señales sí/no:** `true`/`false`. El dato extra (id del píxel, fecha, año, URL) va en la evidencia o en `url_origen`. "No encontrado" en las señales de texto o lista: `false` o lista vacía. `desconocido` = `valor_json` vacío y el motivo en la evidencia.
- **Señales sin web analizable** (perfil distinto de `ok`): todas `desconocido` salvo `NO_WEBSITE`. `bloqueada_*` y `redirige_fuera` cuentan como "tiene web".
- **Historial de señales:** solo se guarda una observación nueva si cambia algo; `radar senales --forzar` la guarda siempre. Las evidencias no llevan nada que cambie solo con el paso de los días.
- **Señales que dependen del cliente** (`ES_COMPETIDOR`, `HIRING_ROLE`): usan la ficha `clientes/<cliente>.yaml` del lote, sin validar hasta la fase 6; la evidencia dice qué ficha. Sin ficha quedan `desconocido`.
- **Señal extra `WEB_JS`** (docs/04 la cita como aviso): portada con menos de 200 caracteres de texto. Si sale, los "no" de otras señales bajan a confianza baja.
- **`HIRING_ROLE`:** primero mira el texto del enlace de empleo de la portada. Si no basta, lee la página de empleo, que descarga `radar decisores` (es una de sus páginas internas). Por eso hay que repetir `radar senales` después de `radar decisores`. Si la página de empleo está en otro sitio (un portal), `desconocido`: no se visita.
- **Publicidad en GTM:** en el contenedor solo valen huellas fuertes (id `AW-`, etiqueta de conversión, `fbq init`, id de píxel). Su código interno menciona siempre `googleadservices.com` (falso positivo visto con datos reales).
- **Fixtures de señales inventadas:** docs/04 pide HTML real, pero las portadas reales llevan datos personales. Se usan páginas inventadas que imitan los casos reales.
- **Páginas internas (fase 4):** hasta 6 por empresa, en este orden: equipo (2), contacto, aviso legal, privacidad y empleo. Se buscan entre los enlaces de la portada y, si no hay, en la ruta típica (`/aviso-legal`...). El enlace de empleo no puede contar como página de equipo ("Trabaja con *nosotros*"). Una página que devuelve la portada (soft 404) se anota sin contenido.
- **Tandas de páginas internas:** cada `radar decisores` que descarga abre una tanda con una fila marca (`tipo = 'internas'`). Solo valen las páginas de la última tanda. Si la tanda se corta (429/503 o desafío antibots), la marca queda sin estado y la siguiente ejecución la repite entera.
- **Personas que se guardan (minimización):** solo las que tienen un cargo de decisión reconocible (grupos de la ficha o los de por defecto en `src/radar/datos/decisores.yaml`) o el titular del aviso legal. Como mucho 2 por empresa (`max_personas_por_empresa` en la ficha). Sin cargo reconocible, no se guarda.
- **NIF y CIF:** solo se guarda el CIF de una sociedad (señal `RAZON_SOCIAL`). El NIF de un autónomo nunca se guarda.
- **Nombres compuestos en emails:** `maria.jose` con los formatos que llevan punto o guion bajo; `mariajose` si el formato no lleva separador (`mariajosegarcia`). El formato aprendido recuerda si la empresa usa la variante con punto, junta o solo el primer nombre.
- **Nombres que también son apellidos** (Gil, Martín, Cruz…, en `src/radar/datos/nombres.yaml`): solo cuentan como segundo nombre si detrás quedan dos apellidos. "Ana Gil Ruiz" → Gil es apellido; "Juan Martín Gil Ruiz" → Martín es nombre.
- **Emails que se guardan:** el de cada persona guardada (publicado o deducido, hasta `--max-candidatos`, por defecto 1) y el mejor genérico (hola@, info@...). El resto de emails publicados no se guarda. Si la empresa publica emails solo de otro dominio (gmail...) en portada, equipo o contacto, no se deduce nada. Los emails del aviso legal (consultoras, agencias) no cuentan para esa regla.
- **Email genérico:** solo del dominio de la empresa o de su misma marca con otra terminación (web `.com`, correo `.es`). Si no tiene, uno de correo gratuito. Nunca de terceros: las plantillas de WordPress dejan emails como `info@<tema>.com` (caso real). Los emails de persona se deducen con el dominio que la empresa usa en sus emails publicados.
- **Señales de contacto sin datos personales:** `CONTACT_FOUND`, `DECISION_MAKER_TITLE`, `LIKELY_OWNER`... dicen sí/no, el cargo o el formato, nunca el nombre ni el email. Así `radar olvidar` puede borrar a una persona sin tocar el historial de señales.
- **Señal extra `RAZON_SOCIAL`:** razón social y CIF del aviso legal si el titular es una sociedad; `false` si es un autónomo.
- **Qué se verifica (fase 5):** por defecto solo los emails de persona; los genéricos van al grupo C y no necesitan verificación (`--genericos` para incluirlos). De una persona con varios candidatos se comprueban en orden y se para con el primero `verificado` o `arriesgado` (en un dominio que acepta todo, los demás darían lo mismo).
- **Caché de verificación:** 90 días por email; 7 si salió `desconocido`, que suele ser pasajero. `--forzar` la ignora.
- **Estados de cada proveedor** (de su documentación oficial, enlazada en cada `src/radar/verificadores/*.py`): catch-all → `arriesgado`; buzón lleno → `arriesgado`; desechable, desactivado o trampa de spam → `invalido`. Un buzón de rol (info@) que existe en un dominio que no acepta todo cuenta como `verificado`.
- **Reoon en modo `power`:** el modo `quick` no comprueba el buzón. Su documentación no dice cuántos créditos gasta cada modo: se anota 1 por verificación.
- **ZeroBounce desde su servidor de la UE** (`api-eu.zerobounce.net`): los emails son datos personales.
- **Hunter con la clave en la cabecera** `X-API-KEY`, no en la URL. Si responde 451 (la persona pidió que no se traten sus datos), el email entra en la lista de exclusión.
- **Sin respuesta a tiempo:** no se repite la petición, porque el proveedor pudo hacerla y cobrarla. Queda `desconocido` y se anota el crédito estimado. Los errores de conexión, 5xx y 429 sí se reintentan 3 veces (2, 4 y 8 s).
- **Saldo:** antes de confirmar se consulta el saldo del proveedor (consulta gratuita) y se muestra.
- **Señal `EMAIL_STATUS`:** el mejor estado de los emails de la empresa (a igualdad, el de persona). La evidencia dice si es de persona o genérico y qué verificador, nunca la dirección.
- **Fixtures de decisores inventadas:** como en la fase 3, las páginas de equipo y avisos legales reales llevan datos personales.
- **Grupos para Mafix** (rehechos con la entrevista; razonados en `clientes/mafix.yaml`): A = email de persona verificado + sector objetivo (alto ticket) + una señal clave (anuncia en Meta o Google, busca perfil de marketing o redes abandonadas). B desde 3 puntos de encaje: sector objetivo 3, dueño visible 2, sin Instagram 2, sin vídeo 2, otras 1, agencia actual -1 (su mejor cliente venía de una agencia con la que no estaba contento: no descarta). Descartadas: hostelería (salvo hoteles, fincas y salones de celebraciones, bodegas y grupos de restauración), menos de 5 o más de 50 empleados, y fuera de la zona de grabación sin ser de alto ticket.
- **Servicios con zona:** Sistema de captación (Meta Ads) en toda España pero solo para sectores objetivo; Sistema de contenido (redes) solo en Murcia, Alicante, Almería, Valencia y Albacete, donde se graba en un día. Se propone el servicio posible con más señales a favor y su oferta de entrada (calculadora de resultados o auditoría de redes con el planning del mes), que salen en `smartlead.csv`.
- **Provincia:** columna `provincia`, código postal (también de 4 cifras, porque Excel quita el cero) o municipio (`src/radar/datos/provincias.yaml`: Región de Murcia completa y los grandes de la zona). Sin dato, cuenta como dentro y el motivo dice "zona sin confirmar".
- **Sector:** palabras de la ficha en la columna `sector` del CSV o en el título, la descripción y los encabezados de la web (señales `SECTOR_OBJETIVO` y `SECTOR_DESCARTADO`). Un sector objetivo manda sobre uno descartado. Si se quita un sector de la ficha, la señal guardada con él deja de contar.
- **Ficha validada** (`src/radar/ficha.py`): campos desconocidos o IDs de señal que no existen dan error al cargarla. Campos propios de Radar: `pesos`, `umbral_b`, `requisitos_a`, `servicios`, `sectores_objetivo`, `sectores_descartados` y `empleados` (docs/04 tiene el resumen). `revision_manual:<campo>` vale como señal clave o de apoyo (no en `descartar_si`).
- **Orden de las reglas:** excluida → sin web → fuera de zona o sector → `descartar_si` → A/B/C según email y señales → descartada sin email utilizable. Una empresa sin municipio o sector cuenta como dentro. Una web caída, no encontrada o aparcada solo descarta si no queda email utilizable. Las señales de confianza baja no cuentan (el motivo lo dice).
- **CSV:** `smartlead.csv` con comas, UTF-8 sin BOM, un email por persona (primero el verificado; un genérico solo si está verificado) y sin caracteres de fórmula al principio de los textos de la web. `completo.csv` y `descartes.csv` con `;`, BOM y celdas que parecen fórmulas escapadas con `'` (para Excel). Van en `exportaciones/<lote>/`.
- **No repetir contactos:** la tabla `exportaciones` guarda cada email exportado; ni ese email ni otro de la misma persona vuelven a salir (`--repetir` para forzarlo). El `smartlead.csv` anterior se renombra con su fecha, nunca se pisa.
- **`radar olvidar`:** borra persona, emails y señales de contacto de su empresa, las páginas en caché que la nombran, y la quita de los CSV ya exportados (su nombre solo en las filas de su empresa, para no tocar a un homónimo). El email queda en exclusiones.
- **`radar todo`:** perfil → señales → decisores → señales (para `HIRING_ROLE`) → verificar → exportar. Pide `--max-creditos` y confirma antes de verificar, como `radar verificar`.
- **Dependencia `uvicorn`** (aprobada por el usuario): sirve el panel. Anotada en docs/04. No se añade `python-multipart`: los formularios se leen a mano e importar exclusiones es pegar el CSV en un cuadro de texto.
- **Seguridad del panel:** solo `127.0.0.1`; cabecera Host comprobada (contra DNS rebinding); token nuevo en cada arranque que la primera visita cambia por una cookie HttpOnly y SameSite=Strict; los formularios solo se aceptan si el origen es exactamente el panel (host y puerto); enlaces de las webs solo si son http(s); sin caché ni iframes.
- **URLs del panel con el id del lote**, no con el nombre (un nombre de lote puede llevar `/`).
- **Grupo en el panel:** la tabla del lote y la ficha calculan el grupo al abrirlas con la ficha del cliente, sin guardarlo, para que una revisión o exclusión nueva se vea al momento. La página de lotes muestra la última puntuación guardada (`radar puntuar` o exportar).
- **Revisiones manuales:** sí/no y una nota; campos `redes_abandonadas`, `anuncios_activos`, `apertura_reciente` y los `revision_manual:` de la ficha. Autor `panel`. Cuenta la última de cada campo.
- **Huellas de webs aparcadas** (dominio en venta, página por defecto del hosting): en `src/radar/datos/paginas_aparcadas.yaml`.
- **Otras fuentes en una tabla aparte** (`candidatos`): `radar decisores` borra y rehace las personas en cada ejecución, así que lo que traen el CSV, el BORME y Hunter se guarda aparte y se junta con la web cada vez. `radar borme` y `radar hunter` rehacen las personas de las empresas consultadas al terminar, sin descargar nada (`decisores.reprocesar`, con el `--max-candidatos` de la última ejecución de `radar decisores`).
- **Misma persona por varias vías:** mismo nombre de pila y primer apellido, y el segundo igual o ausente en una. Se queda la más fiable (schema, tarjeta, BORME, CSV, aviso legal, frase, Hunter) y se completa con las demás; `detalle` dice "también en…". Si ya estaba guardada con otro nombre (sin el segundo apellido), se actualiza la misma fila para no perder la verificación de su email.
- **Columna de decisor del CSV:** la primera de `COLUMNAS_DECISOR` que haya; el nombre va solo a `candidatos` (ni a `extra_json` ni a la fila original), para que `radar olvidar` lo borre. Un valor que no parece un nombre se queda como columna. Sin cargo, prioridad 1.
- **BORME:** por CIF (A, B, C o D) o, sin CIF, por razón social mercantil (búsqueda gratis con menos de 100 resultados + ficha de la única sociedad con ese nombre, en la misma provincia si hay varias). Cargos vigentes que dirigen, como mucho 2 personas físicas; el nombre se parte comparándolo con el slug, que lleva los apellidos delante. Administrador único y socio único = probable dueño.
- **Hunter (búsqueda por dominio):** solo personas que deciden (cargo de la ficha, `decision_maker` o `seniority: executive`), como mucho 2; su email solo si Hunter lo vio publicado (no `inferred`); como origen, una página de la empresa o, si no, una que no sea red social. Del saldo (`/account`) solo se lee el número de búsquedas: esa respuesta trae el email del titular de la cuenta.
- **Cuándo se paga:** solo empresas con perfil ok, pasadas por `radar decisores` y sin persona (`--todas`: también sin email de persona verificado), que la ficha no descarta por otra razón y con la web aún en la caché. Como mucho 1 crédito por empresa, se para antes de pasar `--max-creditos`, cada consulta queda en `consultas` y no se repite sin `--forzar`. Créditos en `creditos` como `librebor` o `hunter-dominio`. Si se interrumpe, lo ya pagado se aplica.
- **`origen_contacto` en `smartlead.csv`:** la fuente de la persona (web de la empresa, CSV de entrada, BORME o Hunter), para el artículo 14 del RGPD.
- **Reglas del estudio de redes:** cuenta la última revisión de cada red; manda la red más activa (la publicación más reciente de todas, la que más publica, reels en cualquiera); sin perfil en ninguna, `SIN_REDES` sí y las de actividad no; `CONTENIDO_POBRE` solo si todas las redes calificadas son pobres. Entran en la cola también las de C (pueden subir a B). Una revisión caducada (60 días) vuelve a la cola, pero sus señales siguen contando.
- **Estudio de redes manual:** Radar no visita redes (sus condiciones y robots.txt lo prohíben) y la API de Instagram solo da cuentas de empresa o creador; en las clínicas dentales revisadas la mayoría no lo son. Por eso lo hace una persona en el panel, solo en las empresas que pueden salir en una campaña, y solo se guardan datos agregados de la cuenta del negocio. El perfil sale de los enlaces de su web; si no hay, Radar prepara una búsqueda que abre la persona (Radar no busca en Google: sus condiciones lo prohíben). Buscarlos por API oficial queda como ampliación (docs/06).
- **Índice propio del BORME:** solo sociedades (ningún nombre de persona); la clave es la hoja registral, que no cambia con el nombre. Se busca por la razón social en toda España (es única); la provincia solo desempata. Los cargos se leen del BOE en el momento, de los anuncios con cargos de esa sociedad (como mucho 40). Una búsqueda sin resultado se repite en la siguiente ejecución: es gratis y el índice crece. Un día sin boletín (404) se marca como revisado salvo si es hoy. Si robots.txt no se puede leer, no se descarga nada. Sin pypdf: el BOE da cada documento en HTML.
- **Orden de los nombres en el BORME:** cada registro escribe a su manera; manda el orden del propio nombre si no deja duda, si no el de la mayoría de los nombres del documento. Cuatro partes en orden normal: dos nombres y dos apellidos.
- **Plan B:** opción de la ficha (`alternativa_generico`), activada para Mafix. La empresa sigue en C con una alternativa A o B; archivo aparte para una campaña con otro texto. El genérico se verifica al final y solo si la persona no tiene un email utilizable. Quien sale por un camino no sale por el otro (`exportaciones.persona_id`). `radar olvidar` con ese genérico borra también a la persona a la que iba dirigido.

## Direcciones, mapa y enriquecimiento en el panel
- **Añadido:** `src/radar/direcciones.py` y `radar direcciones --lote X` (también en `radar todo`, tras las segundas señales): dirección física de cada empresa con lo ya descargado (schema.org, mapas incrustados, texto), sin peticiones nuevas. Tabla `direcciones` (migración 009), columna en `radar estado` y en "Lotes", fila en la ficha. docs/03, apartado 5.
- **Añadido:** `src/radar/geo.py` con `datos/municipios.csv` (8.132 municipios del INE con centro y códigos postales) y `municipios_alias.yaml`; `panel/static/provincias.json` (IGN). Los genera `scripts/generar_datos_geo.mjs` desde npm (`es-atlas`, `spanish-cities-info`), una vez; Radar no depende de npm.
- **Añadido:** mapa en "Empresas del lote" (`mapa.js`, SVG sin librerías): punto por empresa con el color del grupo, clic en provincia para filtrar, zoom y "Filtrar por esta zona"; filtros `provincia` y `zona` en la tabla.
- **Añadido:** pantalla "Enriquecimiento de datos" (`/lotes/<id>/enriquecer`, `src/radar/enriquecimiento.py`, `enriquecer.js`): botón "Empezar enriquecimiento", pasos animados, cada cambio con su valor de antes tachado y el nuevo resaltado, columna "Cambios", "Parar al terminar este paso".
- **Modificado:** la provincia de la dirección cuenta para la zona del servicio si el CSV no la trae; el filtro de provincia admite también el código del INE.
- **Corregido tras code-review:** en el aviso legal de un autónomo tampoco se guardan la calle ni las coordenadas que vengan de schema.org o de un mapa incrustado (antes solo se quitaba la del texto); la tabla de enriquecimiento ya sigue bien la fila que cambia; si el panel se reinicia, la página lo dice en vez de reintentar sin fin; el mapa marca la provincia filtrada aunque llegue por código; el estado del enriquecimiento ya no manda datos de más ni pasos a medio actualizar.

## Estudio de redes
- **Añadido:** tabla `redes_revisadas` (migración 008); `src/radar/estudio_redes.py` (cola, formulario, enlaces y búsquedas preparadas) y `src/radar/senales/estudio.py` (señales `SIN_REDES`, `REDES_ABANDONADAS`, `POCA_ACTIVIDAD_REDES`, `SIN_REELS`, `CONTENIDO_POBRE` y `SEGUIDORES_INSTAGRAM`, fase `estudio`); umbrales en `patrones_senales.yaml` (`estudio_redes`).
- **Añadido:** `radar redes --lote X [--limite N]` lista la cola con los enlaces; el panel tiene "Estudio de redes" (lotes, cola y formulario por empresa, que al guardar pasa a la siguiente y, si hay un error, vuelve con lo escrito).
- **Corregido:** los formularios del panel (exclusiones, revisión manual) daban "Origen no permitido" en un navegador real: con `Referrer-Policy: no-referrer` el navegador manda `Origin: null`. Ahora `same-origin` (a otras webs sigue sin ir nada). Lo vio la prueba del estudio en el navegador.
- **Corregido tras code-review:** un enlace a una publicación o un reel ya no vale como perfil; una página de Facebook sin nombre de usuario sale como "Facebook" (no "profile.php?id=…") en la columna `redes`.
- **Modificado:** `smartlead.csv` y `smartlead_generico.csv` llevan la columna `redes`; si se revisó su Instagram, `SIN_INSTAGRAM` sale de lo que vio la persona (al puntuar y en la ficha del panel); el formulario de revisión manual ya no tiene `redes_abandonadas`; ficha de Mafix con las señales nuevas (tres clave, dos de encaje).

## Índice propio del BORME y plan B
- **Añadido:** `radar indexar-borme (--provincias P1,P2 | --lote X) [--desde AAAA-MM-DD] [--hasta ...] [--si]`: índice propio del BORME (sección A) con los datos abiertos del BOE, reanudable (`src/radar/fuentes/boe.py`, migración 006).
- **Modificado:** `radar borme --lote X` busca gratis en el índice propio y avisa de las provincias sin indexar; LibreBOR pasa a `radar borme --lote X --librebor --max-creditos N`. `radar todo` admite `--borme` (índice propio), excluyente con `--max-creditos-borme`.
- **Añadido:** plan B: `alternativa_generico` en la ficha; `radar verificar` comprueba al final el genérico de las empresas con persona sin email utilizable; `radar puntuar` guarda la alternativa (A o B); `radar exportar` escribe `smartlead_generico.csv` y `completo.csv` lleva la columna `alternativa`; migración 007 (`exportaciones.persona_id`). El panel dice cuántas filas tiene el plan B.
- **Modificado:** `radar olvidar` con un genérico exportado en el plan B borra también a esa persona, excluye sus emails y quita sus filas de `smartlead_generico.csv`. Límite: si no tenía email propio, el BORME o la web pueden volver a traerla (docs/05).
- **Modificado:** el cliente de descarga admite cabeceras (el sumario del BOE pide `Accept: application/json`); `zonas.provincia_por_codigo`; `nombres.orden_de_nombres` y `nombre_borme_en_orden`.
- **Corregido tras code-review:** un 429 o 503 al leer robots.txt del BOE rompía el comando (ahora se para sin descargar nada y dice que se pruebe más tarde); las empresas de provincias sin indexar se saltaban aunque su sociedad pudiera estar en otra provincia indexada; un sumario sin sección A marcaba el día como revisado; se verificaba un segundo genérico de una empresa que ya tenía uno; una ficha con errores impedía `radar verificar` (ahora avisa y verifica sin el plan B).

## Otras fuentes de quien decide (CSV, BORME y Hunter)
- **Añadido:** columna de decisor en el CSV (`decisor`, `persona_contacto`, `propietario`, `gerente`… y su `cargo`); `radar importar` dice cuántos nombres ha reconocido.
- **Añadido:** `radar borme --lote X --max-creditos N [--limite N] [--todas] [--forzar] [--si]` y `radar borme --probar` (sandbox gratis): administradores del BORME vía la API de LibreBOR (`src/radar/fuentes/`).
- **Añadido:** `radar hunter --lote X --max-creditos N [...]`: búsqueda por dominio de Hunter como último recurso.
- **Añadido:** migración 005: tablas `candidatos` y `consultas`, y columnas `fuente` y `detalle` en personas y `fuente` en emails. `LIBREBOR_ACCESS_ID` y `LIBREBOR_ACCESS_KEY` en `.env.example`.
- **Añadido:** nombres escritos como en los registros ("GARCÍA LÓPEZ, JUAN", "Mª", "Fco."), nombre y apellidos por separado (Hunter) y `misma_persona` en `src/radar/nombres.py`. Cargos en `decisores.yaml`: consejero delegado, presidente, administrador único, socio único, owner, founder, managing director.
- **Modificado:** `radar decisores` junta las personas de las otras fuentes; `radar todo` admite `--max-creditos-borme` y `--max-creditos-hunter` (sin ellos no las usa); `radar estado` desglosa personas por fuente y créditos por servicio; el informe y el panel dicen la fuente y el detalle de cada persona y marcan los emails de Hunter; `smartlead.csv` lleva `origen_contacto` y `completo.csv` la fuente de cada persona; `radar olvidar` borra también los candidatos de esa persona.
- **Corregido tras code-review:** al añadir el segundo apellido del BORME o del CSV se borraba la persona y se perdía la verificación de su email; se pagaba por empresas con la web caducada en la caché, cuyo resultado no se podía usar; una ejecución interrumpida no aplicaba lo ya pagado; el formato aprendido de emails de Hunter salía como visto en la web; al juntar se perdía la página de la web; `radar olvidar` decía "no estaba" con un email que solo tenía un candidato; dominios comparados por trozos de texto al elegir la página de origen de Hunter.

## Ficha de Mafix con la entrevista
- **Añadido:** en la ficha, `servicios` (zona por provincias, solo sectores objetivo, señales y oferta de entrada), `sectores_objetivo`, `sectores_descartados`, `empleados` y `requisitos_a`. Se quita `sectores`.
- **Añadido:** señales `SECTOR_OBJETIVO` y `SECTOR_DESCARTADO`; columnas reconocidas al importar `provincia`, `codigo_postal` (o `cp`) y `empleados` (y otros nombres: `localidad`, `población`, `trabajadores`...), migración 004; `src/radar/zonas.py` y `datos/provincias.yaml`.
- **Modificado:** `clientes/mafix.yaml` reescrita con la entrevista. `smartlead.csv` lleva `servicio`, `oferta_entrada` y `sector`; `completo.csv` y `descartes.csv`, provincia, código postal, empleados y servicio. El panel muestra el servicio y la oferta, y filtra por servicio.
- **Corregido:** `radar puntuar` y `radar exportar` fallaban con la salida redirigida a un archivo (Windows no podía escribir la flecha →).
- **Corregido tras code-review:** códigos postales sin el cero inicial; lotes importados antes con la provincia en las columnas extra; señales de sector de una ficha anterior; "bodega" a secas rescataba bares; provincias escritas como "Murcia (Región de)".

## Fase 7 · Panel
- **Añadido:** `radar panel [--puerto 8765] [--no-abrir]`: FastAPI + Jinja2 en 127.0.0.1 con token, diseño en blanco, negro y grises (`src/radar/panel/`).
- **Añadido:** las 6 pantallas de docs/04: lotes con su avance; empresas del lote con filtros por grupo, señal, estado del email y municipio; ficha de empresa con cada señal, persona y email con su evidencia, origen y fecha, historial y revisión manual; exclusiones (buscar, añadir, importar pegando el CSV, y excluir dominio o email desde la ficha); créditos por verificador, lote y mes; exportar con descarga de los CSV.
- **Modificado:** `radar estado` y el panel comparten el cálculo del avance (`avance_lote`). `exclusiones.importar_csv` admite un origen. `cargar_empresas` puede cargar solo algunas empresas.
- **Corregido tras code-review:** una web servida en 127.0.0.1 con otro puerto podía enviar formularios al panel; la ficha de una empresa cargaba el lote entero; un formulario enorme se leía entero antes de rechazarlo; exportar bloqueaba el panel; `?lote=` no numérico daba un error en JSON; el navegador se abría aunque el servidor no arrancara.

## Fase 6 · Puntuación y exportación
- **Añadido:** ficha de cliente validada con pydantic (`src/radar/ficha.py`) y `clientes/mafix.yaml` reescrita con los grupos explicados.
- **Añadido:** `radar puntuar --lote X [--detalle]`: grupo A, B, C o descartada con su motivo, guardado en `puntuaciones`.
- **Añadido:** `radar exportar --lote X [--repetir]`: `smartlead.csv`, `completo.csv` y `descartes.csv`, con registro en `exportaciones`. Prueba del criterio de la fase: ningún email excluido, inválido o sin verificar sale en `smartlead.csv`.
- **Añadido:** `radar todo --lote X --max-creditos N` y `radar olvidar --email X`.
- **Modificado:** `radar importar` exige que exista la ficha del cliente.
- **Corregido tras code-review:** señales de confianza baja que contaban como clave; una web caída descartaba un contacto ya verificado; `completo.csv` llevaba el nombre de quien pidió la baja; textos de la web que empezaban por `=` en `smartlead.csv`; la misma persona podía salir dos veces con otro email; `radar olvidar` borraba también a homónimos de otras empresas; un fallo al exportar dejaba el `smartlead.csv` anterior apartado.

## Fase 5 · Verificación
- **Añadido:** `radar verificar --lote X --max-creditos N [--verificador reoon|zerobounce|hunter|reacher] [--limite N] [--forzar] [--genericos] [--si]`. Antes de gastar muestra cuántos emails, los créditos estimados y el saldo, y pide confirmación.
- **Añadido:** interfaz común y los cuatro verificadores en `src/radar/verificadores/`, hechos con su documentación oficial. Reintentos con espera creciente; se para sin créditos, con la clave mala o si el proveedor no responde. La clave nunca aparece en los mensajes.
- **Añadido:** registro de cada crédito en la tabla `creditos` (verificador, email, lote), límite por ejecución y caché por email. Se cruza la lista de exclusión antes de cada llamada.
- **Añadido:** señal `EMAIL_STATUS`. `REACHER_SECRET` en `.env.example`, por si el servidor de Reacher pide un secreto.
- **Modificado:** `radar estado` cuenta como verificados solo los `verificado`.
- **Corregido tras code-review:** un email con sintaxis mala en Hunter paraba la fase; dominios que aceptan todo gastaban un crédito por candidato; los reintentos tras un tiempo agotado podían gastar créditos sin anotar; una exclusión de empresa a mitad de la verificación no se miraba si el email era de otro dominio; `EMAIL_STATUS` ocultaba un genérico verificado.

## Fase 4 · Decisores y email
- **Añadido:** `radar decisores --lote X [--limite N] [--forzar] [--max-candidatos 1-3]`: descarga hasta 6 páginas internas por empresa, extrae personas (schema.org, tarjetas de equipo, frases como "fundado por…" y titular del aviso legal), emails publicados (también ofuscados y los de Cloudflare), formato de email de la empresa y candidatos.
- **Añadido:** nombres españoles (`src/radar/nombres.py`): compuestos, partículas ("de la Cruz"), tildes, mayúsculas de los avisos legales y razones sociales.
- **Añadido:** señales `CONTACT_FORM_URL`, `CONTACT_FOUND`, `DECISION_MAKER_TITLE`, `LIKELY_OWNER`, `EMAIL_PATTERN` y `RAZON_SOCIAL`. Se calculan en `radar decisores`; `radar senales` no las toca.
- **Añadido:** listas editables en `src/radar/datos/`: `nombres.yaml`, `decisores.yaml` (páginas y cargos) y `emails.yaml` (genéricos, dominios gratuitos, formatos por defecto).
- **Modificado:** `HIRING_ROLE` lee la página de empleo descargada. `radar informe` muestra personas y emails.
- **Corregido tras la prueba real:** se elegía como genérico el email de la plantilla de WordPress en vez del de la empresa; no se leía la razón social escrita en frase ("son titularidad de…", "cuya razón social es…") ni con paréntesis ("Identidad (Razón Social):").
- **Corregido tras code-review:** páginas que devuelven la portada, descargas cortadas que no se repetían, páginas internas viejas tras `--forzar`, emails de terceros en el aviso legal, cargos de la ficha que no servían para encontrar personas, mensaje de `HIRING_ROLE` con la página de empleo en 404 y CIF con prefijo `ES`.

## Fase 3 · Señales
- **Añadido:** `radar senales --lote X [--limite N] [--forzar]`: 19 señales de docs/02 (todas salvo las de contacto) más `WEB_JS`, cada una con valor, evidencia, URL de origen y confianza. Sin peticiones.
- **Añadido:** `radar informe <web>`: cada señal de una empresa con su evidencia.
- **Añadido:** catálogo de señales en `src/radar/senales/` y patrones editables en `src/radar/datos/tecnologias.yaml` y `patrones_senales.yaml`.
- **Añadido:** ficha `clientes/mafix.yaml` (de docs/04, provisional).
- **Añadido al perfil:** estado `bloqueada_antibots`, sub-sitemaps (hasta 3, primero el del blog; un fallo también cuenta y un 429 no tumba la web) y cabeceras útiles de cada página (migración 003).
- **Modificado:** el aviso de `radar perfil` da un rango de peticiones (de 3 a 7 por empresa).

## Fase 2 · Descarga y perfil
- **Añadido:** `radar perfil --lote X [--limite N] [--forzar] [--sin-gtm]`: robots.txt, portada, sitemap y contenedor de GTM por empresa, con los 7 estados de docs/01.
- **Añadido:** cliente HTTP con identificador propio, 1 petición por segundo por sitio, 10 webs en paralelo, 15 s de espera, 2 reintentos y 429/503 al final.
- **Añadido:** caché de páginas en `datos/cache/` (comprimidas, por hash) con borrado a los 90 días.
- **Añadido:** dependencia `protego` (robots.txt con comodines), prevista en docs/04.
- **Modificado:** `radar estado` desglosa el perfil por estado. Columna nueva `empresas.perfil_detalle` (migración 002).
- **Corregido tras la prueba real:** robots.txt y sitemap que en realidad son HTML; un CSV de una sola columna decía "separador punto y coma".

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
