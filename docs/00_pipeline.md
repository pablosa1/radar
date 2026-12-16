# 00. El pipeline de un vistazo

De una lista de empresas a una campaña. Cada paso se lanza por separado con `radar <comando> --lote <lote>`, todos seguidos con `radar todo` o desde el panel con **Enriquecimiento de datos**. Repetir un paso no duplica nada y reanuda donde se quedó. El detalle de cada paso está en [01_especificacion.md](01_especificacion.md).

```mermaid
flowchart TD
    CSV["CSV de Google Maps<br/>nombre, web, teléfono, categoría, dirección"] --> IMP["1 · Importar<br/>radar importar"]
    IMP --> EXC{{"Lista de exclusión<br/>(se cruza en cada paso)"}}
    EXC --> BW["1b · Buscar web<br/>radar buscar-web"]
    BW -. "opcional, de pago" .-> SERP["SerpApi<br/>--buscador serpapi"]
    SERP -.-> PER
    BW --> PER["3 · Perfil de la web<br/>radar perfil<br/>portada, robots.txt, sitemap, GTM<br/>y 3 fichas de inmueble<br/>sigue la redirección a su dominio nuevo"]
    PER --> SEN["4 · Señales<br/>radar senales<br/>anuncios, redes, empleo, web, tipo de negocio"]
    SEN --> DEC["5-6 · Decisores y email<br/>radar decisores<br/>hasta 6 páginas internas"]
    DEC --> SEN2["Señales otra vez<br/>(página de empleo)"]
    SEN2 --> DIR["Direcciones<br/>radar direcciones<br/>sin peticiones"]
    DIR -. "opcional, gratis" .-> BOR["BORME, índice propio<br/>radar borme"]
    DIR -. "opcional, de pago" .-> LIB["LibreBOR<br/>radar borme --librebor"]
    DIR -. "opcional, de pago" .-> HUN["Hunter<br/>radar hunter"]
    BOR -.-> VER
    LIB -.-> VER
    HUN -.-> VER
    DIR --> VER["7 · Verificar emails<br/>radar verificar --max-creditos N<br/>de pago"]
    VER --> PUN["8 · Puntuar<br/>grupo · tipo de negocio · contacto"]
    PUN --> EXP["9 · Exportar<br/>radar exportar"]
    EXP --> SL["smartlead.csv<br/>A y B con el contacto listo"]
    EXP --> GEN["smartlead_generico.csv<br/>plan B"]
    EXP --> COM["completo.csv · descartes.csv"]

    subgraph NAV ["En el navegador, en paralelo"]
        EXT["Extensión de Instagram<br/>lee las cuentas y busca por el nombre<br/>las que no tienen web o tienen antibots"]
        RED["Estudio de redes a mano<br/>panel · Estudio de redes"]
        MAN["Revisiones y webs a mano<br/>panel · Buscar webs y ficha"]
    end
    EXT -. "métricas de Instagram" .-> PUN
    RED -. "señales de redes" .-> PUN
    MAN -. "revisiones" .-> PUN

    MOTOR[["Motor de la tabla<br/>cualquier dato nuevo rehace la puntuación"]] -.-> PUN
```

## Paso a paso

| Paso | Comando | Panel | Coste | Qué deja |
| --- | --- | --- | --- | --- |
| 0 · Google Maps | — (extensión de Maps, Chrome) | Google Maps | Gratis (tu navegador) | Negocios de un tipo en una ciudad, en una base propia sin repetir; «Crear lote» con los que no están en Radar |
| 1 · Importar | `radar importar archivo.csv --cliente mafix --lote nombre` | Lotes («Importar un CSV») o Google Maps («Crear lote») | Gratis | Lote y empresas; fila sin web = señal `SIN_WEB_MAPS` |
| 1a · Completar con Maps | — (extensión de Maps, con el lote elegido) | Google Maps | Gratis (tu navegador) | De la ficha de cada empresa: si está cerrada (descartada), web, teléfono, tipo y dirección que falten |
| Exclusión | `radar exclusiones importar/anadir` | Exclusiones | Gratis | Dominios y emails que nunca se tocan; se cruza en cada paso |
| 1b · Buscar web | `radar buscar-web` | Buscar webs | Gratis | Webs probadas con el nombre; asignadas (teléfono) o por confirmar |
| 1b · Buscador | `radar buscar-web --buscador serpapi --max-creditos N` | Enriquecimiento (con tope) | 1 crédito por empresa | Webs propuestas por SerpApi, cruzadas con la fila |
| 3 · Perfil | `radar perfil` | Enriquecimiento | Gratis | Estado de la web y páginas en caché (con 3 fichas de inmueble si el sitemap las lista); si redirige a su dominio nuevo, pasa a ese |
| 3b · Webs con JavaScript | `radar renderizar` | Enriquecimiento (casilla) | Gratis (Chromium, opcional) | Las portadas `WEB_JS`, pintadas con navegador; después, señales y decisores otra vez |
| 4 · Señales | `radar senales` | Enriquecimiento | Gratis (sin peticiones) | Observaciones con evidencia; tipo de negocio (`TIPO_NEGOCIO`) |
| 5-6 · Decisores | `radar decisores` | Enriquecimiento | Gratis (y una consulta MX por dominio) | Hasta 2 personas, emails publicados o deducidos (con el formato aprendido, nunca en dominios sin correo), genérico |
| Señales otra vez | `radar senales` | Enriquecimiento | Gratis | `HIRING_ROLE` con la página de empleo |
| Direcciones | `radar direcciones` | Enriquecimiento | Gratis (sin peticiones) | Calle, código postal y coordenadas; el mapa del panel |
| 5b · BORME propio | `radar indexar-borme` y `radar borme` | Herramientas (índice) y Enriquecimiento (casilla) | Gratis | Administradores de las sociedades sin persona (antes pone al día el índice) |
| 5b · LibreBOR | `radar borme --librebor --max-creditos N` | Enriquecimiento (con tope) | 1 crédito por empresa | Igual, por API |
| 5b · Hunter | `radar hunter --max-creditos N` | Enriquecimiento (con tope) | 1 búsqueda por empresa | Personas y emails publicados del dominio |
| 7 · Verificar | `radar verificar --max-creditos N` | Enriquecimiento (con tope) | 1 crédito por email | Estado de cada email: verificado, arriesgado, inválido… |
| Emails con buscador | `radar buscar-emails --max-creditos N` | Línea de comandos (con tope) | 1 búsqueda por empresa | Emails de las empresas que no tienen ninguno: de su dominio o con su nombre, en los resultados (docs/03) |
| Instagram con buscador | `radar buscar-instagram --max-creditos N` | Enriquecimiento (con tope) | 1 búsqueda por empresa | Cuentas propuestas para las empresas sin Instagram conocido; las lee la extensión |
| Extensión | — (Chrome o Edge) | Extensión | Gratis (cuenta de Instagram) | Métricas de cada cuenta; cuentas encontradas por el nombre |
| Estudio de redes | `radar redes` | Estudio de redes | Gratis (manual) | Señales de redes anotadas por una persona |
| 8 · Puntuar | `radar puntuar` (y solo, con el motor) | Siempre al día | Gratis | Grupo A/B/C/descartada, tipo de negocio y contacto |
| 9 · Exportar | `radar exportar` | Exportar | Gratis | `smartlead.csv` (con plantilla, `dato_1` y `dato_2`), `smartlead_generico.csv`, `completo.csv`, `descartes.csv` |

## Qué decide cada cosa

- **Grupo = potencial.** A: una señal clave y los requisitos de A de la ficha. B: encaje (suma de pesos) ≥ `umbral_b`. C: el resto. Descartada solo si el cliente no puede atenderla (excluida, fuera de zona o de tamaño, sin servicio posible, `descartar_si`).
- **Contacto = si ya se le puede escribir.** listo (email de persona verificado), plan B, por verificar, arriesgado, genérico o sin email. Solo se exporta a `smartlead.csv` quien tiene el contacto listo.
- **Tipo de negocio** (inmobiliaria, promotora, hotel…): por el nombre, la categoría del CSV, el dominio y la portada. No descarta: dice si es sector objetivo y sirve para filtrar.
- **Motor de la tabla:** cualquier cambio en los datos de una empresa (un paso, la extensión, una revisión, una verificación, una exclusión) rehace la puntuación al leerla. La tabla, la lista de lotes y las exportaciones dicen siempre lo mismo.
