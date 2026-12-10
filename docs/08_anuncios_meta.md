# Biblioteca de anuncios de Meta (`radar anuncios-meta`)

Estado: captura en marcha y probada con la primera empresa del lote de inmobiliarias. El contrato de datos de la
aplicación es una propuesta: se confirma antes de implementar la aplicación.

Permiso: el abogado lo confirmó por escrito (2026-12-09; documento fuera del repo). Excepción a robots.txt (docs/05):
solo esta ruta. Sin sesión; una empresa cada 10 s; se para ante cualquier pantalla de inicio de sesión o
verificación.

## Cómo se busca

1. Búsqueda por palabra clave, España, todos los anuncios (activos e inactivos), ordenados por impresiones.
2. Se baja por la lista hasta que no salen más resultados.
3. Solo se quedan los anuncios cuyo **anunciante** es la empresa (`es_de_empresa`: todas sus palabras distintivas
   deben salir en el nombre de la página que paga; «Habitalia Alicante» coincide con «Habitalia Alicante.
   Servicios inmobiliarios»).
4. Si ninguno es suyo, se prueba con el nombre de su web sin «www» ni extensión (`palabras_de_busqueda`).
5. Los anuncios con «Transparencia de la UE» se abren con «Ver detalles del anuncio», se expande «Transparencia por
   ubicación» y se leen el alcance y el desglose. Cada detalle se comprueba por su identificador antes de leerlo.
6. Lo que no es de la empresa y ya estaba guardado de otra búsqueda se borra.

## Datos que se guardan

Tabla `anuncios_meta` (una fila por anuncio; clave: `biblioteca_id`):

| Campo | Tipo | Ejemplo | Origen |
|---|---|---|---|
| `empresa_id` | entero | 2 | la empresa del lote |
| `biblioteca_id` | texto | `1302678235294577` | «Identificador de la biblioteca» |
| `estado` | `activo` / `inactivo` | `inactivo` | la etiqueta de la tarjeta |
| `inicio` | fecha `AAAA-MM-DD` | `2026-04-26` | primera fecha de la tarjeta |
| `fin` | fecha o nulo | `2026-04-26` | segunda fecha; nulo si el anuncio sigue activo |
| `transparencia_ue` | 0 / 1 | `1` | si la tarjeta tiene «Transparencia de la UE» |
| `anunciante` | texto | `Esteban Garcia API` | la página que paga, como sale en la tarjeta |
| `texto` | texto | (copy del anuncio) | el texto de la tarjeta; si el anunciante está inhabilitado, Meta muestra solo su aviso |
| `alcance_ue` | texto | `279` | «Alcance» de «Entrega de anuncios para la UE» |
| `impresiones_ue` | texto o nulo | nulo | Meta no lo muestra en estos anuncios |
| `visto_en` | fecha y hora UTC | `2026-12-09T18:01:11+00:00` | cuándo se leyó |

Tabla `anuncios_meta_segmentos` (una fila por combinación de ubicación, edad y sexo, solo de anuncios con
transparencia UE):

| Campo | Tipo | Ejemplo |
|---|---|---|
| `anuncio_id` | entero (`anuncios_meta.id`) | 4 |
| `ubicacion` | texto | `España` |
| `rango_edad` | texto | `18-24`, `65+` |
| `sexo` | `Hombre` / `Mujer` / `Desconocido` | `Mujer` |
| `alcance` | entero o nulo | `21` |
| `alcance_texto` | texto | `21` |

Las sumas de `alcance` de los segmentos cuadran con el alcance total salvo redondeo de Meta (el ejemplo: 276 frente
a 279).

## Formato propuesto para la aplicación

Un JSON por empresa, generado desde esas dos tablas:

```json
{
  "empresa_id": 2,
  "empresa": "Esteban García Inmobiliaria",
  "anuncios": [
    {
      "biblioteca_id": "1302678235294577",
      "estado": "inactivo",
      "inicio": "2026-04-26",
      "fin": "2026-04-26",
      "transparencia_ue": true,
      "anunciante": "Esteban Garcia API",
      "texto": "…",
      "alcance_ue": 279,
      "alcance_texto": "279",
      "impresiones_ue": null,
      "visto_en": "2026-12-09T18:01:11+00:00",
      "segmentos": [
        {"ubicacion": "España", "rango_edad": "65+", "sexo": "Hombre", "alcance": 19}
      ]
    }
  ]
}
```

Reglas: `alcance_ue` es número, o nulo si Meta muestra un rango; los segmentos vienen en el orden de la página;
no se envían nombres de personas ni datos de quien ve el anuncio, solo los agregados que muestra Meta.

## Búsquedas anotadas y análisis (2026-12-09)

Cada empresa buscada queda en `anuncios_meta_busquedas` (con anuncios, sin anuncios o error, y cuántos errores seguidos lleva): así `radar anuncios-meta` y el modo automático (docs/04, pantalla 13) siguen solo por las que faltan. Las que dieron error se vuelven a probar pasadas 6 horas, hasta 3 veces. De cada empresa se abren las cifras de como mucho sus 20 anuncios más recientes con Transparencia de la UE (y 60 detalles en total), y una empresa que tarda más de 20 minutos queda como error: así una con cientos de anuncios no para a las demás ni multiplica las visitas.

El análisis, como el de Instagram, está en `src/radar/meta_metricas.py` (cifras de cada empresa: activos e inactivos, días sin anunciar, anuncios en 90 días, duración media, alcance por anuncio, edad y sexo a los que más llega, textos distintos, anuncios por mes) y en las señales `META_*` (docs/02), que no se guardan: se calculan al puntuar con las medianas del lote. Se ven en la ficha de cada empresa («Anuncios en Meta»).

## Pendiente

- Confirmar el formato JSON de arriba si alguna vez se exporta para otra aplicación.
- Las impresiones no aparecen en la sección de la UE de estos anuncios: el campo queda vacío.
- Probar la búsqueda por el nombre de la web en una empresa cuyo nombre no dé resultados propios.
