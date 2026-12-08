# 05. Cumplimiento, límites y costes

Este documento recoge reglas técnicas, no asesoramiento legal. El abogado confirmó en diciembre de 2026 que se pueden obtener los emails profesionales de los dueños. El resto de puntos marcados con ⚖️ (conservación, base legal, envío) sigue pendiente de su revisión antes del primer envío real (ver el plan piloto, documento aparte fuera del repositorio).

## 1. Rastreo respetuoso

- **robots.txt obligatorio.** Se lee antes de cualquier otra petición al dominio. Si prohíbe una ruta para nuestro identificador o para `*`, esa ruta no se descarga. Se respeta `Crawl-delay`.
- **Identificador propio:** `RadarBot/0.1 (+<URL de contacto de Crece>)`. No se finge ser un navegador. La URL está pendiente.
- **Ritmo:** máximo 1 petición por segundo por dominio y 10 dominios en paralelo. Tiempo de espera de 15 s por petición. Como mucho 2 reintentos ante errores temporales (5xx, tiempo agotado). Ante un 429 o 503, se deja ese dominio para el final. Excepción: el índice del BORME (`radar indexar-borme --por-segundo 4`) puede ir hasta 4 peticiones por segundo al BOE, decidido por el usuario el 2026-12-07; si el BOE responde 503, se para.
- **Volumen por empresa:** como máximo 3 + 1 (GTM) + 3 sub-sitemaps + 6 páginas internas = 13 peticiones. Los sub-sitemaps solo se piden si el sitemap es un índice, y se deja de pedir en cuanto se cuentan 300 páginas (decidido el 2026-12-04; antes eran 10 peticiones sin sub-sitemaps).
- **Solo páginas públicas:** nada de iniciar sesión, enviar formularios, saltar captchas ni usar proxies para esquivar bloqueos.
- **Fuentes prohibidas** (README de Crece): LinkedIn y Google Maps. Radar tampoco visita Instagram, TikTok ni Facebook con un programa: solo anota si la web enlaza a ellas. El **estudio de redes** lo hace una persona, a mano, mirando el perfil público del negocio en su navegador, y anota en el panel solo datos agregados de la cuenta (docs/02). Excepción decidida por el usuario el 2026-12-07 en contra de la recomendación: la **extensión de Instagram** (`extension-instagram/`) abre sola, en el navegador y con la sesión de Instagram de quien la usa, los perfiles de la cola (uno cada 10–15 segundos; eran 30–40 hasta que el usuario lo bajó el mismo día) y lee las cifras que carga la página. Desde el mismo día también busca en Instagram el nombre de las empresas sin web (una búsqueda por empresa, al mismo ritmo): de las cuentas que salen solo se guardan las que encajan con el nombre de la empresa, y el teléfono de su perfil solo se compara con el de la tabla, no se guarda. Las condiciones de uso de Instagram prohíben recoger datos de forma automatizada sin su permiso: puede acabar en verificaciones o en el bloqueo de esa cuenta. Y las cuentas personales son datos de una persona (RGPD). Por eso: solo se guardan cifras, fechas, tipos y enlaces de las publicaciones de la propia cuenta, y su bio y web (nada de sus seguidores, de quién comenta ni de la cuenta con la que se navega; del texto solo se cuentan los hashtags); se para ante cualquier pantalla de inicio de sesión o de verificación, sin intentar esquivarla; y el panel comprueba lo recibido antes de guardarlo. Pendiente de revisar con el abogado antes de usarla con clientes. Si Hunter cita una de esas páginas como fuente de un email, no se guarda como origen.
- **Direcciones y mapa:** si la página de la empresa incrusta un mapa de Google Maps (u OpenStreetMap), Radar lee las coordenadas o la dirección que vienen escritas en el enlace, dentro de la página ya descargada; nunca abre Google Maps ni llama a un geocodificador. El mapa del panel se dibuja con datos guardados en Radar, sin pedir teselas a ningún servidor.
- **Enriquecimiento desde el panel:** usa las mismas fases, con el mismo identificador, ritmo y límites que la línea de comandos. Sin `RADAR_CONTACTO` no descarga nada. Lo que gasta créditos solo entra con un tope que pone la persona en el formulario y una casilla que confirma el gasto; el formulario solo se acepta desde el propio panel (mismo origen y cookie del token).
- **Buscadores:** Radar nunca lee las páginas de Google ni de otro buscador. Para el estudio de redes prepara el enlace de una búsqueda, pero quien la abre es una persona (docs/02). Excepción decidida por el usuario el 2026-12-07: para encontrar la web de las empresas que llegaron sin web, `radar buscar-web --buscador serpapi` pregunta a la API de SerpApi (de pago, clave `SERPAPI_API_KEY` en `.env`, tope `--max-creditos` y confirmación). Solo se envía el nombre y el municipio del negocio, nunca datos de personas; los resultados solo proponen webs, que se comprueban visitando su portada y, si no coincide, la página exacta del resultado (p. ej. la de su oficina en la web de su marca), con las reglas de RadarBot (robots.txt, identificador y ritmo). **Pendiente de revisar con el abogado:** SerpApi obtiene los resultados de Google, que no permite leerlos con un programa.
- **Otras fuentes** (docs/03, apartado 1b): el BORME en los datos abiertos del BOE (publicación oficial, de reutilización libre citando la fuente; con `robots.txt`, el identificador y el ritmo de RadarBot), y por API, con la clave en `.env`, el BORME a través de LibreBOR (registro público) y la búsqueda por dominio de Hunter. Nunca se rastrea un buscador ni un directorio.
- **Índice propio del BORME:** solo guarda sociedades (hoja registral, razón social, documentos donde aparecen). Los nombres de los administradores se leen del BOE en el momento, solo de las empresas buscadas, y van a `candidatos` como las demás fuentes.
- Las páginas descargadas se guardan en caché como máximo 90 días, solo para no volver a pedirlas.

## 2. Datos personales ⚖️

Nombre, cargo y email profesional de una persona son **datos personales** aunque sean de trabajo, así que aplica el RGPD.

- **Minimización:** solo nombre, cargo, email profesional y de dónde salió cada dato. Ni teléfonos personales, ni fotos, ni redes personales, ni datos de empleados que no deciden. Del estudio de redes, solo cifras y fechas de la cuenta del negocio y una nota sobre su contenido: nada de sus seguidores, comentarios ni fotos. De Hunter solo se guardan las personas que deciden (como mucho 2), sin teléfono ni LinkedIn. De la dirección de la empresa (docs/03, apartado 5), la calle solo si es de una sociedad o de su página de contacto: del aviso legal de un autónomo, solo código postal y municipio. Del BORME, solo los cargos que dirigen hoy (como mucho 2). El nombre de la columna de decisor del CSV va solo a `candidatos`, no a la copia de la fila.
- **Origen y fecha de cada dato**, para poder informar a la persona de dónde se obtuvo su dato (artículo 14 del RGPD) si lo pide o en el primer email. Cada persona lleva su `fuente` (web de la empresa, CSV de entrada, BORME o Hunter) y su `detalle` (del BORME, el documento del BOE), y `smartlead.csv` trae la columna `origen_contacto` con esa fuente. En `smartlead_generico.csv` (plan B) añade que el email es el genérico de la empresa.
- **Plan B (genérico a la atención de quien decide):** el email es el de la empresa, pero el mensaje va dirigido a una persona con nombre y cargo, así que es el mismo tratamiento de sus datos que con su email propio (misma base legal, mismo deber de informar). Va en una campaña aparte y solo si la ficha lo activa. ⚖️ Confirmar con el abogado.
- **Lista de exclusión central:** quien pide la baja entra en la lista. Se cruza antes de verificar y antes de exportar. El README exige ejecutar las bajas en menos de 24 horas.
- **Derecho de supresión:** `radar olvidar --email` borra a la persona, sus emails, sus observaciones, su caché y lo que trajeron de ella otras fuentes (tabla `candidatos`), y deja solo el email en la lista de exclusión para no volver a contactarla. Una consulta nueva al BORME o a Hunter con `--forzar`, o reimportar el mismo CSV, podría volver a traer su nombre, pero su email sigue excluido.
  - Con el genérico de una empresa que se exportó a la atención de alguien (plan B), se borra también a esa persona y sus emails quedan excluidos. **Límite:** si esa persona no tenía email propio, el índice del BORME (o la web) puede volver a traerla en la siguiente ejecución, y el genérico, ya excluido, no vuelve a salir, pero sí podría salir un email deducido nuevo. Si la persona o la empresa piden no ser contactadas, excluir el **dominio** (`radar exclusiones anadir dominio …`).
- **Conservación:** proponer al abogado un plazo, por ejemplo 12 meses sin uso, tras el cual las personas se borran automáticamente.
- **Base legal:** previsiblemente interés legítimo, con su evaluación documentada. Lo confirma el abogado.
- **Envío comercial:** el email en frío en España está restringido por la LSSI. Esto afecta al uso en Smartlead, no a Radar, pero Radar no debe usarse para enviar hasta que el abogado lo apruebe.
- **Proveedores externos:** los verificadores reciben el email. Hunter recibe el dominio y LibreBOR, el CIF o la razón social de la empresa (ningún dato de una persona). Al BOE solo se le piden sumarios y documentos públicos (ninguna búsqueda). Hay que revisar sus condiciones y si actúan como encargados del tratamiento.
- **Seguridad:** la base de datos y las exportaciones se quedan en el equipo, fuera de git. El panel solo escucha en local.

## 3. Licencias

- **Sellbird es AGPL-3.0.** Radar **no copia** su código, sus prompts ni sus archivos de datos. Se usa solo como referencia de funcionalidad (qué señales existen y qué páginas leer), algo que no está protegido por la licencia.
- Las versiones antiguas, cuando se llamaba Harvey (hasta la 0.3.x), eran MIT según su documentación. No está comprobado. Si alguna vez se quiere reutilizar código, comprobar antes la licencia de esa versión concreta y mantener su aviso.
- Revisar la licencia de cada dependencia antes de añadirla.
- **Datos geográficos** (mapa del panel y direcciones): provincias de `es-atlas` (MIT) y municipios, centros y códigos postales de `spanish-cities-info` (ISC), con datos del IGN, el INE y Opendatasoft bajo **CC BY 4.0**: hay que citar la fuente, y el mapa lo hace en su leyenda ("Mapa: IGN (CC BY 4.0)"); `municipios.csv` y `provincias.json` lo llevan dentro. Se generan una vez con `scripts/generar_datos_geo.mjs` (npm solo para eso, no es una dependencia de Radar).

## 4. Costes

| Concepto | Coste |
| --- | --- |
| Perfil, señales, decisores, formato de email | 0 € (solo tiempo y conexión) |
| Buscar web por el nombre, direcciones, tipo de negocio, puntuación | 0 € (las direcciones y la puntuación, sin peticiones) |
| Buscar web con SerpApi (`radar buscar-web --buscador serpapi`) | 1 búsqueda por empresa sin web. Cupo gratis pequeño y planes de pago según su web (comprobar en serpapi.com) |
| Extensión de Instagram | 0 €; usa la cuenta de Instagram de quien la abre, que puede acabar bloqueada (ver apartado 1) |
| Verificación | 1 crédito por persona. Con unas 660 empresas al mes y el cupo gratis de Reoon (600 al mes, comprobar), el coste es casi 0 € |
| Columna de decisor del CSV | 0 € |
| Estudio de redes | 0 €; unos 2 minutos de una persona por empresa revisada, solo las que pueden salir en una campaña |
| BORME, índice propio (`radar indexar-borme`, `radar borme`) | 0 €. La primera indexación de una provincia desde 2009 tarda unas 2–3 horas (1 petición por segundo); después, solo los días nuevos |
| BORME vía LibreBOR (`radar borme --librebor`) | 1 crédito por empresa encontrada; no cobra si no la encuentra ni la búsqueda por razón social con menos de 100 resultados. Planes según su web (comprobar en librebor.me antes de contratar): Starter 24,99 €/mes + 0,59 € por crédito; Growth 49,99 €/mes + 0,29 €; Premium desde 0,21 €. Sandbox gratis con datos de ejemplo |
| Hunter, búsqueda por dominio (`radar hunter`) | 1 búsqueda por empresa con resultados. Cupo gratis pequeño (25–50 al mes, comprobar) |
| Servidor | 0 €, se ejecuta en el equipo |

Controles: estimación y saldo antes de gastar, confirmación, `--max-creditos` obligatorio, caché de 90 días, consultas de pago que no se repiten sin `--forzar` y registro de cada crédito en la tabla `creditos`.

## 5. Límites conocidos

- **Webs hechas con JavaScript** (Wix y otras): sin navegador se ve menos contenido. Se marcan con `web_js`.
- **Pymes sin página de equipo:** en muchos bares y comercios no habrá nombre en la web. El aviso legal ayuda en autónomos, pero en sociedades solo da la razón social. Para las sociedades está el BORME (índice propio gratis o LibreBOR); los autónomos sin nombre en la web no están en él. Habrá bastantes empresas que solo tengan email genérico (grupo C).
- **BORME:** solo sociedades mercantiles, y los administradores pueden no estar al día si la sociedad no inscribió el cambio. El orden del nombre que da LibreBOR se dedujo de su documentación y del sandbox: comprobarlo con `radar borme --probar` antes de la primera consulta real.
- **Índice propio del BORME:** los datos abiertos empiezan en 2009 (un administrador nombrado antes y sin cambios después no sale); el BORME no publica el CIF, así que la sociedad se busca por la razón social (del aviso legal o del CSV), y si hay dos iguales o no está escrita igual, no se encuentra. Los anuncios se leen con reglas sobre el texto: un formato raro de un registro puede dejar a alguien sin leer. Probado solo con respuestas simuladas: revisar los primeros resultados reales.
- **Píxel ≠ anuncios activos:** ver [02_senales.md](02_senales.md).
- **Estudio de redes:** depende de una persona y la calidad del contenido es una opinión. Para que sea comparable, la calidad tiene tres valores con criterios escritos (docs/02).
- **Formato de email deducido:** si la empresa no publica ningún email personal, el candidato es una suposición, y solo se usa si el verificador lo confirma.
- **Servidores que aceptan todo** (catch-all): el verificador no puede confirmar el buzón y queda como `arriesgado`.
