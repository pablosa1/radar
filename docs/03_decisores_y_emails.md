# 03. Decisores, emails y verificación

## 1. Encontrar a quien decide

### Páginas que se leen

Como máximo **6 páginas internas por empresa**, además de las 3 del perfil. Se eligen en este orden:

1. Enlaces del menú o del pie cuyo texto o ruta coincida con: `equipo`, `nosotros`, `quienes-somos`, `sobre-nosotros`, `conocenos`, `about`, `team`, `historia`, `sobre mí`, `quién soy` y, desde el 2026-12-12, también en francés y alemán (`à propos`, `qui sommes-nous`, `équipe`, `über uns`…).
2. `contacto` / `contact`.
3. **`aviso-legal`** y **`politica-de-privacidad`** *(propio de España)*. La LSSI obliga a publicar el titular de la web. En autónomos y negocios pequeños suele aparecer **el nombre del dueño**, y en la política de privacidad, el "responsable del tratamiento". En empresas con forma de sociedad aparece la razón social y el CIF, que también se guardan.
4. Si no hay enlaces, se prueban esas rutas directamente, siempre que robots.txt lo permita.

### Cómo se extraen las personas

Por orden de fiabilidad:

1. **Datos estructurados** (`schema.org`): `Person`, `founder`, `employee` con `name` y `jobTitle`. Confianza alta.
2. **Tarjetas de equipo**: bloques repetidos con nombre + cargo (encabezado + párrafo corto). El cargo puede ir debajo del nombre o, desde el 2026-12-12, justo encima («Cofundadora · Dirección jurídica» y debajo el nombre), salvo que sea el de la tarjeta anterior. Confianza alta.
3. **Frases**: "fundado por X", "X, fundadora", "gerente: X", "dirigido por X", "al frente está X", "X, chef y propietario". Confianza media.
4. **Aviso legal / privacidad**: "titular: X", "responsable: X", "D./Dña. X", "X, con NIF…". Si es una persona física, se marca `LIKELY_OWNER`. Si es una sociedad (S.L., S.A., S.L.U.), se guarda como razón social, no como persona. Sin etiqueta, la razón social que encabeza la línea del CIF o una de las dos de encima («EJEMPLO, S.L.» y debajo «CIF: B…»). El «Don» de una calle («C/ Don Pedro de Alba, 15») no es una persona. Confianza media.
   Si el aviso legal y la privacidad descargados no traen ninguna palabra de un texto legal (titular, responsable, LSSI, RGPD, NIF…; lista `marcas_texto_legal` en `decisores.yaml`), no se pudieron leer: se pintan con JavaScript o la web devuelve la portada con otro HTML. `RAZON_SOCIAL` queda desconocida en vez de «sin sociedad».

**Validación del nombre:** 2 a 4 palabras con mayúscula inicial. Debe incluir un nombre de pila de una lista de nombres españoles frecuentes (archivo de datos ampliable) o, desde el 2026-12-12, de otros países frecuentes en la costa (francés, inglés, alemán, nórdico, ruso, ucraniano…; lista `extranjeros` en `nombres.yaml`). No puede contener palabras de empresa (S.L., Restaurante, Grupo…).

### Cargos y prioridad

La ficha del cliente define los cargos preferidos en orden. Por defecto:

1. Propietario/a, dueño/a, fundador/a, socio/a, CEO, gerente, director/a general, «Dirección general» y sus equivalentes en francés, alemán y neerlandés (fondateur, gérant, Geschäftsführer, Inhaber, eigenaar…).
2. Director/a o responsable de marketing, comunicación o redes.
3. Director/a de operaciones, de sala, chef ejecutivo (hostelería).

Se guardan **como máximo 2 personas por empresa**, las de mayor prioridad. Si nadie tiene cargo reconocible pero aparece en el aviso legal como persona física, se toma como dueño probable.

### Nombres españoles

- Se separa nombre de pila y apellidos. "María José García López" → nombre "María José", apellido1 "García", apellido2 "López".
- Se conservan las tildes en el nombre mostrado, y se quitan para construir emails (`maria.jose`, `garcia`).
- Partículas: "de", "del", "de la" van con el apellido ("Juan de la Cruz" → apellido1 "de la Cruz", para email `delacruz`).
- En los registros (BORME, a veces el CSV) van primero los apellidos: "GARCÍA LÓPEZ, JUAN" o "GARCÍA LÓPEZ JUAN" → Juan García López. "Mª" y "Fco." se desarrollan.

## 1b. Otras fuentes de quien decide

En muchas pymes la web no da ningún nombre (bares, comercios, sociedades cuyo aviso legal solo trae la razón social). Radar tiene tres fuentes más: el CSV de entrada, el BORME (con un índice propio y gratis, o vía LibreBOR, de pago) y Hunter. Lo que traen se guarda en la tabla `candidatos`, y `radar decisores` lo junta con lo que encuentra en la web cada vez que se ejecuta. `radar borme` y `radar hunter` también lo hacen al terminar, sin descargar nada de la web de la empresa.

### Columna de decisor del CSV (gratis)

- Columnas reconocidas, por orden de preferencia: `decisor`, `nombre_decisor`, `persona_contacto`, `nombre_contacto`, `propietario`, `dueno`, `administrador`, `gerente`, `titular`, `fundador`, `director_general`, `ceo`, `responsable`… (lista completa en `importar.COLUMNAS_DECISOR`). Se usa la primera que haya.
- Cargo: `cargo_decisor`, `cargo_contacto`, `cargo` o `puesto`. Si no hay, el nombre de la columna cuando ya es un cargo (`propietario`, `gerente`…).
- Vale el orden normal ("Juan García López") y el de los registros ("GARCÍA LÓPEZ, JUAN"). Hasta 2 nombres por celda, separados por `/`, `;`, `|` o " y ".
- Si el valor parece el nombre de una persona, se guarda **solo** en `candidatos` (ni en las columnas extra ni en la fila original), para que `radar olvidar` pueda borrarlo. Si no lo parece ("Recepción"), se queda como una columna más.
- Sin cargo reconocible cuenta como prioridad 1: quien prepara el CSV pone ahí a quien decide.
- No se guarda para empresas sin web ni excluidas.

### Administradores en el BORME con el índice propio (`radar indexar-borme` y `radar borme`, gratis)

El BORME (sección A, actos inscritos) publica cada día laborable, por provincia, los nombramientos, ceses, cambios de socio único, disoluciones y extinciones de las sociedades mercantiles. El BOE lo ofrece en [datos abiertos](https://www.boe.es/datosabiertos/): un sumario diario en JSON (`/datosabiertos/api/borme/sumario/AAAAMMDD`, desde 2009) y cada documento en HTML (`/diario_borme/txt.php?id=BORME-A-…`), así que no hace falta leer el PDF.

1. **`radar indexar-borme --provincias Murcia,Alicante`** (o `--lote X`, con las provincias de sus empresas; `--desde`/`--hasta` para acotar). Recorre los sumarios del más reciente al más antiguo y, de cada documento de esas provincias, guarda **solo sociedades**: hoja registral (`MU-112795`, que no cambia aunque cambie el nombre), razón social actual y anteriores, y qué anuncios traen cargos. Ningún nombre de persona. Se puede cortar con Ctrl+C y seguir otro día: cada día revisado queda anotado (`borme_revisados`). Un día sin boletín (festivo) también; hoy, no, si aún no ha salido. A 1 petición por segundo, una provincia desde 2009 son unas 4.300 días y otras tantas peticiones de documentos: unas 2–3 horas por provincia (la primera vez).
2. **`radar borme --lote X`**. Antes, pone al día el índice con los días nuevos desde el último revisado, solo de las provincias del lote que ya están indexadas (unos minutos a la semana; `--sin-actualizar` para saltarlo; una provincia nueva sigue siendo `radar indexar-borme`). Para cada empresa sin persona busca su razón social (del aviso legal o, si no, la columna `nombre` del CSV cuando es la de una sociedad) en el índice: la única sociedad con ese nombre, actual o anterior. La razón social es única en toda España, así que vale una de otra provincia indexada (el domicilio social puede no estar donde está el negocio); si hay varias, las no extinguidas, la de la provincia de la empresa y la que la lleva como nombre actual, y si aún hay varias, ninguna. Después **vuelve a leer del BOE solo los anuncios con cargos** de esa sociedad (como mucho los 40 más recientes) y aplica los actos por orden de fecha:
   - nombramientos y reelecciones suman; ceses/dimisiones, revocaciones y cancelaciones de oficio restan ese cargo;
   - declaración de unipersonalidad o cambio de socio único: el nuevo socio único sustituye al anterior; pérdida de la unipersonalidad: deja de haberlo;
   - disolución o extinción: nadie (los liquidadores no dirigen la empresa).
3. Quien dirige hoy pasa a `candidatos` con fuente `borme`, la página del documento del BOE como origen y en `detalle` el cargo, la fecha y el documento: «Adm. Unico» en el BORME del 2025-12-01 (BORME-A-2025-229-30), CLINICA SONRISA SL. Cuentan los mismos cargos y con el mismo orden que con LibreBOR (apartado siguiente).
4. **Orden de los nombres**: cada Registro Mercantil escribe los nombres a su manera (Murcia en orden normal, "JOSE MELLADO GONZALEZ"; otros como en el registro, "IZQUIERDO SANCHEZ JOSE JUAN"). Si el propio nombre no deja duda (empieza por un nombre de pila y acaba en un apellido, o al revés), manda él; si no, la mayoría de los nombres claros de ese documento. En orden normal, con cuatro partes se toman dos nombres y dos apellidos ("ENCARNACION CRUZ GRIMA AZORIN" → Encarnación Cruz / Grima Azorín).

Límites: los sumarios abiertos empiezan en **2009** (un administrador nombrado antes y sin cambios desde entonces no sale; con `--desde` más reciente, menos aún); solo **sociedades mercantiles**; el BORME **no publica el CIF**, así que la sociedad se reconoce por la razón social. Respeta `robots.txt` del BOE para el HTML y para el PDF de cada documento (si prohíbe uno, no se lee nunca), el ritmo de RadarBot y su identificador. Si el BOE pide esperar (429/503) se para y se reanuda en la siguiente ejecución. En `consultas` va con servicio `boe`; una consulta "no encontrada" se vuelve a mirar en la siguiente ejecución (no cuesta nada y el índice crece).

### Administradores en el BORME, vía LibreBOR (`radar borme --librebor`, de pago)

- Alternativa de pago al índice propio, para provincias sin indexar o empresas con CIF pero sin razón social. Radar consulta los cargos en la [API de LibreBOR](https://docs.librebor.me/):
  - con el **CIF** del aviso legal (`/company/by-nif/`);
  - si no hay CIF, buscando la **razón social** (`/company/search/`, gratis con menos de 100 resultados) y pidiendo la ficha de la única sociedad con ese nombre (en la misma provincia si hay varias). Si la búsqueda da 100 resultados o más, cobra y no se sigue.
- Solo empresas con CIF de sociedad (letras A, B, C o D) o razón social mercantil (S.L., S.A., S.L.U.…). Autónomos, comunidades de bienes y cooperativas no están en el BORME.
- Cuentan los cargos **vigentes** que dirigen, por este orden: administrador único; administrador gerente, consejero delegado y socio único; administrador solidario; administrador mancomunado; administrador; presidente; gerente. No cuentan apoderados, secretarios, vocales, auditores ni liquidadores, ni los cargos concursales, judiciales, suplentes o provisionales. Solo personas físicas (no una sociedad administradora), como mucho 2.
- El nombre: LibreBOR lo da en orden normal o como en el registro. El slug (`corredor-sierra-beatriz`) lleva siempre los apellidos delante, así que comparándolos se sabe dónde acaba el nombre de pila. `radar borme --probar` lo comprueba en el sandbox (gratis).
- Confianza alta. Administrador único y socio único cuentan como probable dueño.
- En `detalle` queda el cargo tal como sale y la fecha: «Adm. Unico» en el BORME desde 2019-03-02, Clinica Sonrisa SL.

### Búsqueda por dominio de Hunter (`radar hunter`, de pago, último recurso)

- [Domain Search](https://hunter.io/api-documentation/v2#domain-search) con `type=personal`: emails que Hunter ha visto con el dominio, con nombre, cargo, antigüedad y si decide.
- Solo se quedan las personas que deciden: cargo de la ficha, o marcadas por Hunter como `decision_maker` o `seniority = executive`. Las demás no se guardan (minimización). Como mucho 2.
- Su email se usa si Hunter lo vio publicado. El que Hunter deduce (`provenance: inferred`) no. Como página de origen se guarda una de la propia empresa o, si no hay, otra que no sea una red social. Ni teléfono ni redes.
- El formato de email que da Hunter (`pattern`) se usa si la web no enseña ninguno. Confianza media.

### Juntar y elegir

- La misma persona por varias vías ("Juan García" en la web, "Juan García López" en el BORME) cuenta una vez: mismo nombre de pila y primer apellido, y el segundo igual o ausente en una de las dos.
- Se queda la más fiable (por confianza y luego por método: schema, tarjeta, BORME, CSV, aviso legal, frase, Hunter), completada con lo que aporten las demás: segundo apellido, cargo, email y página. En `detalle` se anota "también en el BORME (…)". Si ya estaba guardada, se actualiza sin perder la verificación de su email.
- Después, las reglas de siempre: prioridad por cargo, como mucho 2 personas y deducir el email.

### Cuándo se consulta y cuánto cuesta

- Solo empresas con perfil `ok` y ya pasadas por `radar decisores` que no tienen persona. Con `--todas`, también las que tienen persona pero ningún email de persona verificado.
- Se saltan:
  - las que la ficha descarta por otra razón (zona, tamaño, ningún servicio posible…): no merece la pena pagar por ellas;
  - las excluidas;
  - las que tienen la web caducada en la caché (90 días): lo que se pagara no se podría usar. Antes hay que repetir `radar perfil --forzar` y `radar decisores`.
- Cada consulta se anota en la tabla `consultas`, también las que no encuentran nada, y no se repite sin `--forzar`. Si una consulta se queda sin respuesta a tiempo, se anota 1 crédito por si se cobró, y se reintenta en la siguiente ejecución.
- Antes de gastar (LibreBOR y Hunter): plan, estimación (como mucho 1 crédito por empresa), saldo del servicio y confirmación. `--max-creditos` es obligatorio y se para antes de pasarlo. Sin créditos, se para la fase y se informa. El índice propio del BORME es gratis: ni créditos ni confirmación.
- Los créditos van a la tabla `creditos` con verificador `librebor` o `hunter-dominio`.
- Si la ejecución se interrumpe, lo ya pagado se aplica igualmente.

## 2. Deducir el email

### Aprender el formato de la empresa

1. Se recogen **todos los emails publicados** en las páginas descargadas, incluidos los `mailto:` y los ofuscados simples (`[arroba]`, `(at)`, el email ofuscado de Cloudflare).
2. Se separan en **genéricos** (info, hola, contacto, reservas, admin, administracion, rrhh, ventas, comercial, pedidos, eventos…) y **personales**.
3. Si hay emails personales con un nombre que coincide con una persona encontrada, se deduce el formato. Ejemplo: `mgarcia@` + "María García" → `inicial+apellido1`.
4. Si la web no enseña ninguno, se usa el formato que da Hunter, o el de los emails que Hunter vio publicados (apartado 1b).
5. Se guarda como señal `EMAIL_PATTERN` con su evidencia: de qué emails de la web sale o, si es el caso, que lo dio Hunter.

### Formatos contemplados

`nombre`, `nombre.apellido1`, `nombreapellido1`, `inicial+apellido1`, `inicial.apellido1`, `nombre.inicial`, `nombre_apellido1`, `apellido1`, `nombre.apellido1.apellido2`.

### Candidato

- Si se conoce el formato → **un único candidato** por persona.
- Si no se conoce → primero el formato que más acierta en nuestras verificaciones (formatos aprendidos, abajo) y, mientras no haya bastantes, el más frecuente en pymes españolas, por orden configurable (por defecto `nombre`, luego `nombre.apellido1`). Se verifica **solo el primero** (opción `--max-candidatos`, por defecto 1, como Sellbird). Así no se gastan créditos probando combinaciones.
- Si el email de la persona ya aparece publicado tal cual en la web → se usa ese, con confianza alta.
- Dominio del email: el de la web. Si todos los emails publicados usan otro dominio (por ejemplo `@gmail.com` o un dominio de grupo), se guarda como aviso y **no se inventa** un email en ese otro dominio, salvo que esté publicado.
- **Proveedor de correo** (2026-12-08, `src/radar/correo.py`): antes de deducir se consulta el registro MX del dominio del email (una consulta DNS, sin tocar la web; se guarda 90 días en `correo_dominios`). Si el dominio no existe, no tiene MX o declara que no recibe correo (MX nulo), no se deduce ningún email (queda un aviso) y `radar verificar` no gasta en los emails de ese dominio. Si la consulta falla (sin red), no se salta nada.
- **Formatos aprendidos** (2026-12-08, `src/radar/formatos.py`): cada email deducido que sale «verificado» cuenta un acierto para su formato. Sin formato propio, se prueba primero el que más acierta entre los dominios con el mismo proveedor de correo (Google, Microsoft, el hosting…) y, si de ese aún no hay 30 aciertos, entre todos; con menos de 30 en total, el orden fijo. Los «arriesgados» no cuentan (el servidor acepta cualquier dirección). Se cuenta sobre la tabla `emails`, sin guardar nada aparte.

### Email genérico como alternativa

Si no hay persona, o no se puede verificar su email, se guarda el mejor genérico publicado, en este orden:

1. Un genérico conocido (`hola`, `info`, `contacto`, `gestion`, `central`…) de su dominio o de **su marca hermana**: la misma marca sin las palabras del sector (`inmobiliaria@norvia.es` para norviainmobiliaria.com, `ventas@inmoteral.com` para grupoteral.es; lista `palabras_sector` en `emails.yaml`).
2. Un genérico conocido en un correo gratuito (`info.bar@gmail.com` no; `info@gmail.com` sí cuenta como genérico).
3. El **buzón con el nombre de la marca**, en su dominio o en un correo gratuito: `casaclaramurcia@gmail.com`, `perez@inmobiliariaperez.net`, `holasolarea@gmail.com`. Primero el que es la marca tal cual. La marca es el nombre de su web o, desde el 2026-12-09, el nombre de la tabla sin la oficina: `lopezdeinmuebles@gmail.com` vale para «LÓPEZ de inmuebles - centro» aunque su web se llame pisos-ejemplo.com.
4. El buzón que es la marca tal cual en el dominio de su franquicia (2026-12-12): `laura.perez@franquicia-ejemplo.es` para lauraperez.com.
5. El buzón de una de sus oficinas en su dominio: `albacete@`, `jumilla@` (un municipio o una provincia), o uno que empieza por un genérico con la oficina detrás (`infovalencia@`, 2026-12-12).
6. El primer email de su dominio que sale en portada, equipo o contacto (`ana@` en la web de la inmobiliaria) y, si no hay ninguno, el primer correo gratuito de esas páginas (el Gmail del contacto). Decisión del usuario del 2026-12-12: se da por bueno aunque sea de una persona, porque lo publica la propia empresa donde se la contacta.
7. Si en su dominio solo publica un email, ese, aunque sea de una persona sin apellido (`carmen@` en la web de una empresa pequeña; 2026-12-12).
8. Si no publica ninguno de su dominio, el de la marca de las redes que enlaza su portada, si sale en portada, equipo o contacto (2026-12-12, decisión del usuario): la web de una promoción que solo publica `info@` de su promotora y cuyos botones de Instagram y Facebook son los de la promotora. No vale si la portada enlaza también redes con su propia marca (entonces la otra es un socio o un portal).

En los pasos 5 a 7 nunca vale un buzón que nadie lee (`lopd@`, `protecciondatos@`, `rgpd@`…: lista `genericos_inutiles`) ni el de la central de una franquicia (`numeroverde@`, `sede.madrid@`: lista `buzones_de_central`). La marca también se compara sin el municipio o la provincia del final (`info@ejemplo.eu` para ejemplovalencia.com) y sin las palabras del sector ni las franquicias (`palabras_sector`: «Remax Lunaclara» → `lunaclara`).

**Cómo se leen los emails** (2026-12-12): además de los enlaces `mailto:`, el texto, «(arroba)» y la protección de Cloudflare, se descifra el cifrado en JavaScript de algunas plantillas (`var a="…";var b=a.split("").sort()…;var c="…"`). Se quita el «mailto.» pegado delante y el identificador de RadarBot que algunas webs copian en la página (con el email de contacto de Radar, que no es de la empresa).

**Emails en los resultados del buscador** (`radar buscar-emails --max-creditos N`, de pago; decisión del usuario del 2026-12-12): para las empresas sin ningún email (ni excluidas, ni fichas vacías o edificios), una búsqueda en SerpApi: `"@dominio"` si tienen dominio; si no, su teléfono (el de un agente individual no: es el de una persona) o su nombre y municipio. Del título y el fragmento de cada resultado (Facebook, directorios, foros…) se quedan los emails suyos: con dominio, los de su dominio o su misma marca; sin dominio, los que llevan una palabra de su nombre que lo identifica (sin las del sector ni las corrientes: lista `palabras_no_marca` en `emails.yaml`), y nunca un buzón que nadie lee ni de una red social. Se guardan en `emails_buscador` con la página donde salieron y llegan a `emails` como genérico con fuente `buscador`: las empresas con web leída vuelven a pasar por decisores (sin descargar nada) y lo eligen con las reglas de arriba, como los publicados del aviso legal; las de web que no se puede leer, como la columna Email del CSV; las que no tienen web se quedan con el mejor (un genérico conocido, si no el primero). Si una empresa sin web tiene un email de un dominio propio, ese dominio se propone como su web y se comprueba solo con `radar buscar-web`. Cada empresa se busca una vez (`busquedas_email`); si SerpApi no contesta a tiempo, se cuenta el crédito y se vuelve a buscar otro día. En una prueba con 182 búsquedas por teléfono, 24 traían un email con el nombre de la empresa.

**Columna Email del CSV** (el de Google Maps la trae: la herramienta que lo hizo los sacó de su web): sus emails cuentan como publicados, con los mismos filtros, y quedan con fuente `csv`. Para asignar uno a una persona tiene que ser del dominio de la empresa (o de su marca hermana) o de un correo gratuito: el de una agencia o una franquicia con el formato de su nombre no es el suyo. Si la web no se puede leer (antibots, caída, robots), de la columna solo se guarda el genérico, elegido con estas mismas reglas, sin tocar nada más de la empresa.

Nunca el de un tercero (la consultora de protección de datos, la agencia que hizo la web), el Gmail de una persona que solo sale fuera de portada, equipo y contacto ni los de ejemplo de los formularios (`xxxxxx@xxxxxxx.es`, `ejemplo@gmail.com`). Los emails con nombre de pila de personas que no se han identificado (`ana@`, `javier@`) no se usan. Siempre va marcado como `generico`: no cambia el grupo (que mide el potencial), pero deja el contacto en «solo email genérico» y no sale en `smartlead.csv`.

**Plan B** (`alternativa_generico: true` en la ficha; activado para Mafix): si sabemos quién decide pero ningún email suyo se puede usar (ninguno deducido, o salieron inválidos o desconocidos), se escribe al genérico **a la atención de esa persona**:

- `radar verificar` añade al final, por cada empresa con persona, un genérico, y solo lo comprueba si al llegar su turno ningún email de persona de esa empresa ha salido verificado (o arriesgado) ni queda alguno por comprobar. No se paga otro si la empresa ya tiene un genérico comprobado y utilizable.
- Si la empresa es A o B, `radar puntuar` le pone el contacto «plan B» y una **alternativa** (su grupo). El motivo lo dice sin nombres.
- `radar exportar` la saca en **`smartlead_generico.csv`**: una fila por empresa con el genérico verificado y el nombre y cargo de quien decide (el probable dueño o el cargo más alto, nunca alguien que pidió la baja). Mismas columnas que `smartlead.csv`, para una **campaña aparte** con un texto pensado para un buzón compartido ("¿Podéis hacérselo llegar a Juan?"). `origen_contacto` añade "email: genérico de la empresa".
- No se escribe dos veces a la misma persona: quien ya salió por un camino (su email o el genérico) no sale por el otro (`exportaciones.persona_id`), salvo con `--repetir`.

## 3. Verificar

### Interfaz común

Todos los verificadores implementan la misma interfaz:

```
verificar(email) -> ResultadoVerificacion(
    estado: verificado | arriesgado | invalido | desconocido,
    detalle_proveedor: texto,
    creditos_gastados: número,
    fecha
)
```

`arriesgado` = el servidor acepta cualquier dirección (catch-all) y no se puede confirmar.

### Proveedores

| Proveedor | Para qué | Cupo gratis (según la documentación de Sellbird, **comprobar en la web del proveedor**) |
| --- | --- | --- |
| **Reoon** | Verificador por defecto | 600 comprobaciones al mes |
| **ZeroBounce** | Alternativa. Mejor con dominios de Google Workspace o Microsoft 365 que aceptan todo | 100 al mes |
| **Hunter** | Verificador y búsqueda por dominio | 25–50 al mes (la documentación de Sellbird se contradice) |
| **Reacher** (autoalojado) | Opción del plan piloto. Sin coste por crédito, pero hace la comprobación SMTP desde nuestro servidor | — |

Los puntos de acceso, la autenticación y el significado de cada respuesta se toman de la **documentación oficial de cada proveedor** al implementarlo. No se deben suponer. Las claves van en `.env`, nunca en el código ni en la base de datos.

### Reglas

- Cache de 90 días por email.
- Cruce con la lista de exclusión antes de cada llamada.
- Límite de créditos por ejecución y registro de cada crédito gastado (proveedor, fecha, lote).
- Se respetan los límites de velocidad del proveedor. Ante un error temporal, 3 reintentos con espera creciente. Ante falta de créditos, se para la fase y se informa.
- **Nunca** se exporta a `smartlead.csv` un email `invalido`, `desconocido` o sin verificar. `arriesgado` solo entra si la ficha lo permite (por defecto, no). Lo mismo con el genérico de `smartlead_generico.csv` (plan B).

## 4. Datos que se guardan de cada persona

`nombre_completo`, `nombre`, `apellido1`, `apellido2`, `cargo`, `prioridad_cargo`, `es_probable_dueno`, `metodo_extraccion` (schema, tarjeta, frase, aviso_legal; solo si sale de la web), `fuente` (web, csv, borme o hunter), `detalle` (evidencia de la fuente: cargo y fecha en el BORME, columna del CSV, "también en…"), `confianza`, `url_origen`, `fecha_extraccion`. De cada email, además, `fuente` (web o hunter; vacío si es deducido).

En `candidatos` se guarda lo mismo que trae cada fuente externa (nombre, cargo, email solo de Hunter, detalle y página), y en `consultas` solo lo que se preguntó (CIF, razón social o dominio), el resultado y la fecha. El índice propio del BORME (`borme_*`) no guarda personas: solo sociedades, documentos y días revisados.

No se guarda nada más de la persona: ni teléfono personal, ni foto, ni redes personales. Ver [05_cumplimiento.md](05_cumplimiento.md).

## 5. Dirección física de la empresa (`radar direcciones`)

Se saca de las páginas que ya descargaron el perfil y los decisores (contacto, portada, equipo, aviso legal y privacidad, en ese orden). **Ninguna petición nueva**: ni Google Maps, ni Nominatim, ni ningún geocodificador.

- **Dónde se busca**, de más a menos fiable: datos estructurados `schema.org` (`PostalAddress`, `GeoCoordinates`), enlaces o mapas incrustados de Google Maps, OpenStreetMap o Apple Maps (de su URL salen las coordenadas o la dirección escrita) y el texto de la página (vía, número, código postal y municipio).
- **Comprobaciones:** el código postal tiene que existir y el municipio tiene que ser de ese código (si no, manda el código). Un mapa a más de 60 km del municipio de la dirección no cuenta (suele ser la sede de otro sitio). Números que no son direcciones (pedidos, potencias en kW, teléfonos) se descartan.
- **La de su ficha de Google Maps manda** (decisión del usuario, 2026-12-10): si la empresa tiene ficha de Maps leída, su dirección (o, si la ficha no la trae, el municipio de sus coordenadas) es la del local. La de la web solo la sustituye si la de Maps queda fuera de las provincias de trabajo del cliente (las de los servicios de su ficha) y la de la web dentro. Así una franquicia que pone en su web la central («Best House Ontinyent» → Paseo de la Castellana, Madrid) sale en su sitio. Si la web ya la había sustituido, la siguiente pasada la devuelve (`direcciones.gana_la_web`).
- **Posición en el mapa:** `exacta` si la web da coordenadas; si no, el centro del municipio (`municipio`). Con solo coordenadas, el municipio más cercano, y se anota.
- **Coordenadas de la lista de entrada:** si la web no da coordenadas pero el CSV sí (columnas `latitud`/`longitud` o un enlace de mapa en una columna con "maps" o "mapa" en el nombre, como "Google Maps URL"), se usan para el mapa y la provincia: se leen del texto del enlace, sin abrirlo. Se descartan las que caen fuera de España o a más de 20 km de cualquier municipio (a veces vienen mal). Orden: coordenadas de la web, coordenadas de la lista, municipio de la web, municipio o código postal de la lista.
- **Municipios y códigos postales** (`src/radar/geo.py`): `datos/municipios.csv`, con los 8.132 municipios del INE, su centro y sus códigos postales, generado sin red por `scripts/generar_datos_geo.mjs` (datos del IGN, el INE y Opendatasoft, CC BY 4.0). Los nombres oficiales en otra lengua (Alacant, Elx, València…) se reconocen también en castellano (`municipios_alias.yaml`).
- **Para qué sirve:** la provincia de la dirección cuenta para la zona del servicio si el CSV no la trae, y el panel sitúa la empresa en el mapa.
- **Minimización:** del aviso legal o la política de privacidad de un **autónomo** (titular que no es una sociedad) no se guarda la calle, solo el código postal y el municipio: es su domicilio. De una sociedad, o de la página de contacto, sí.

