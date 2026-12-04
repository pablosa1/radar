# Cambios

## Estado actual

- **Hecho:** fases 0, 1 y 2. Prueba real de la fase 2: 5 inmobiliarias de Murcia, las 5 `ok`, 19 peticiones.
- **Siguiente:** fase 3, señales. Empieza por añadir al perfil la lectura de sub-sitemaps (decisión de abajo): 3 de las 5 webs reales usan un sitemap índice.

## Decisiones tomadas

No están en los documentos de `docs/`. No cambiarlas sin hablarlo.

- **Exclusiones:** no se guardan en la empresa. Se calculan cruzando la tabla `exclusiones` cada vez. Una exclusión de dominio cubre sus subdominios.
- **Webs que son redes o directorios** (Instagram, TheFork, Google…): la fila cuenta como `sin_web`. La lista está en `src/radar/datos/plataformas_no_web.yaml`.
- **Filas sin web:** empresa con `dominio` vacío, reconocida por su fila original para no duplicarla al reimportar.
- **Dominios con tildes:** se guardan siempre en Unicode (`cañabar.es`), aunque lleguen en punycode (`xn--…`).
- **Columna `web`:** también se reconoce si se llama `url`, `website`, `página web` o `sitio web`.
- **`--cliente`:** aún no se comprueba que exista la ficha. Se hará en la fase 6.
- **Proceso:** cada fase se revisa con la skill `code-review` antes del commit y se anota aquí.
- **Identificador:** `RadarBot/0.1 (+mailto:<contacto>)` con un email, porque aún no hay web. docs/05 pide una URL; si `RADAR_CONTACTO` empieza por `http`, se usa como URL.
- **https y http:** se prueba primero https; si no conecta o no contesta, http (queda anotado "sin https").
- **robots.txt:** 4xx = se puede todo; 5xx = la empresa queda `caida`. Un grupo `User-agent: RadarBot` manda sobre `*`. Crawl-delay se respeta hasta 120 s.
- **Redirecciones:** se siguen a mano, como mucho 5. Si llevan a otro sitio no se visita el destino (`redirige_fuera` con el destino en `perfil_detalle`); si llevan a un parking de dominios, `aparcada`.
- **Portada 401/403 y otros 4xx:** `caida`, con el código en `perfil_detalle`. 404/410: `no_encontrada`.
- **Caídas:** se reintentan en cada ejecución. El resto de estados se reutiliza 90 días (`--forzar` para repetir).
- **Sitemap:** solo el principal (el de robots.txt o `/sitemap.xml`). Si da 404 se guarda igualmente, para distinguir "no tiene" de "no se miró".
- **GTM:** solo el primer contenedor de la portada. Se respeta el robots.txt de Google Tag Manager y su ritmo es común a todas las empresas.
- **Servidores que devuelven la portada para cualquier URL** (caso real en la prueba): si robots.txt es HTML se trata como si no existiera; si el sitemap no es XML se guarda sin contenido y se anota "sin sitemap".
- **Sitemaps índice:** el perfil abre hasta 3 sub-sitemaps (primero el del blog o las entradas) y para en cuanto cuenta 300 páginas. `SITE_PAGE_COUNT` da el número exacto, `300+` o `al menos N`. Límite por empresa: 13 peticiones (docs/05 actualizado). Sin tramos de tamaño por ahora: para Mafix la web no es el foco.
- **Huellas de webs aparcadas** (dominio en venta, página por defecto del hosting): en `src/radar/datos/paginas_aparcadas.yaml`.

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
