# Procesado de los datos de los scrapers en la aplicación

Estado: documento de diseño. **Hecho el 2026-12-09:** P2 y P3 para Meta (`meta_metricas.py` y las señales `META_*`, docs/02 y docs/08: se calculan al puntuar, sin tabla de cursores, y lo buscado queda en `anuncios_meta_busquedas`) y, para Maps, P1 ya lo hacía `maps.vincular`; los negocios nuevos entran solos en el lote principal con el modo automático (docs/04, pantalla 13). El resto, sin implementar. Describe cómo la aplicación recorre los datos que llegan por el
scraper de Google Maps (`maps_*`) y el de la Biblioteca de anuncios de Meta (`anuncios_meta*`, docs/08), y los
convierte en lo que usa el lote: grupo, señales y el material para la campaña. Va después de la captura, nunca
dentro de ella.

## Principios

1. **La captura y el procesado son pasos separados.** El scraper solo guarda lo que ve. El procesado lee la base
   y se puede repetir sin volver a visitar ninguna web.
2. **Idempotente.** Procesar dos veces el mismo dato da el mismo resultado. Cada resultado guarda la versión de la
   regla con la que se calculó.
3. **Iterar por lotes, no por páginas.** Como con el estudio de redes: se recorre la tabla por empresa, con un
   cursor (`empresa_id`), y se marca lo procesado.
4. **Sin datos personales nuevos.** Solo se usan cifras y textos públicos del negocio o de su anuncio.
5. **Lo que no encaja se deja para revisión humana,** no se descarta en silencio.

## Entradas

### A. Google Maps (`maps_busquedas`, `maps_negocios`, `maps_sin_ficha`)

- `maps_busquedas`: una búsqueda por tipo de negocio y punto de la ciudad (`estado`: pendiente / hecha / error).
- `maps_negocios`: un negocio por ficha de Maps (`id_maps`), con nombre, web, teléfono, dirección, tipo, si está
  cerrado (`estado`) y, si ya se ha casado, `empresa_id`.
- `maps_sin_ficha`: empresas del lote que Maps no encontró, con el motivo.

### B. Biblioteca de anuncios de Meta (`anuncios_meta`, `anuncios_meta_segmentos`)

- `anuncios_meta`: un anuncio por `biblioteca_id`, con estado, fechas, anunciante, texto, alcance en la UE.
- `anuncios_meta_segmentos`: alcance por ubicación, rango de edad y sexo (solo anuncios con transparencia UE).

## Procesos

### P1. Casar negocios de Maps con empresas del lote

Por cada `maps_negocios` sin `empresa_id`:
- Coincide por dominio de la web (sin `www`, sin ruta) con `empresas.dominio`. Si no hay web, por nombre normalizado
  (sin acentos, sin palabras genéricas) y municipio.
- Si casa con una sola empresa, se guarda `empresa_id`. Si casa con varias o con ninguna, va a revisión manual.
- Los negocios cerrados (`estado` = cerrado) no cuentan para el grupo.

### P2. Anuncios de Meta por empresa

Por cada empresa con anuncios:
- Recuento: anuncios activos, inactivos, con transparencia UE y alcance total.
- Alcance en la UE de los anuncios activos (suma de `alcance_ue` numéricos; los rangos no se suman).
- Desglose agregado: alcance por rango de edad y sexo, sumando los segmentos de todos sus anuncios.
- Antigüedad de la campaña: fecha del anuncio más antiguo activo o del último inactivo.

### P3. Señales para el grupo

Las señales se calculan a partir de P1 y P2 y se guardan en la misma tabla de señales que el resto (catálogo
`senales/catalogo.py`, patrones en `patrones_senales.yaml`). Propuesta de señales nuevas (a confirmar):

| Señal | Regla propuesta | Fuente |
|---|---|---|
| `ANUNCIA_META` | al menos un anuncio activo | Meta |
| `ANUNCIA_META_INACTIVO` | solo anuncios inactivos | Meta |
| `ALCANCE_UE_ALTO` | alcance activo por encima de un umbral (por definir) | Meta |
| `MAPS_CERRADO` | el negocio de Maps figura como cerrado | Maps |
| `VARIOS_NEGOCIOS_MAPS` | varios negocios de Maps casados con la misma empresa | Maps |

Los umbrales se fijan con datos reales del lote, no antes.

### P4. Grupo y exportación

El grupo A, B o C se calcula igual que ahora (ficha del cliente), con las señales nuevas como pesos opcionales. La
exportación a Smartlead no cambia.

## Salidas (lo que la aplicación muestra o guarda)

| Salida | Dónde | Contenido |
|---|---|---|
| Empresa | ficha de empresa | anuncios activos e inactivos, alcance, desglose, negocios de Maps |
| Lote | tabla del lote | nuevas columnas: anuncios activos, alcance UE, negocios de Maps |
| Revisión | cola de revisión manual | negocios de Maps sin casar, casos ambiguos |
| Exportación | CSV/JSON | el formato de docs/08 por empresa |

## Cursores y reprocesado

- Se guarda en la base una fila por ejecución de procesado (`procesos_scraper`: nombre, versión de la regla, desde
  qué `empresa_id` y `maps_negocios.id` se procesó, y cuándo). Se reanuda desde el último cursor.
- Si cambia una regla, se reprocesa todo el lote con la versión nueva; no se borra nada de las capturas.

## Preguntas abiertas

1. ¿Qué umbral de alcance hace que una empresa sea «alta» (`ALCANCE_UE_ALTO`)?
2. ¿Los negocios cerrados de Maps excluyen a la empresa del grupo o solo se marcan?
3. ¿Qué hacemos con los anuncios de anunciantes que son la marca de una franquicia (`web_de_marca`)?
4. ¿Se muestra el desglose por edad y sexo en el panel o solo se exporta?
