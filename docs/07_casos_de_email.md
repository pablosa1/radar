# 07. Casos para el primer email

Casos para las plantillas de Smartlead. Los textos los escribimos nosotros en Smartlead; **qué plantilla lleva cada empresa lo decide Radar** y sale en la columna `plantilla` de `smartlead.csv` y `smartlead_generico.csv`. Aquí está, para cada caso, **cuándo se da** (qué señal trae la fila), **qué se ha visto**, **qué servicio encaja** y **por dónde entrar**. Las frases son orientativas: el tono y el texto final son de quien escribe las plantillas.

Origen: el documento de investigación comercial para inmobiliarias que aportó el usuario (2026-12-08), adaptado a lo que Radar detecta de verdad y a los dos servicios de Mafix (docs/02 y `clientes/mafix.yaml`).

## Cómo elige Radar la plantilla

Las reglas están en la ficha del cliente (`plantillas` en `clientes/mafix.yaml`). Se prueban en orden y se queda **la primera que encaja**; por eso las más concretas van primero y cada servicio acaba con una de reserva. Cada regla puede pedir:

- `servicio`: que el servicio propuesto sea ese.
- `senales`: que estén todas.
- `alguna`: que esté al menos una (con varias listas, al menos una de cada lista).
- `sin`: que no esté ninguna.
- `grupos`: solo esos grupos.

El `id` de la plantilla es lo que sale en la columna `plantilla`: en Smartlead, una plantilla (o una variante) por `id`. Para el plan B (`smartlead_generico.csv`) la columna lleva el mismo `id`; esa campaña usa su propia versión de cada texto, a la atención de quien decide. En el panel, la tabla del lote se puede filtrar por plantilla y la ficha de cada empresa dice cuál le toca. Al exportar, Radar avisa de las filas sin plantilla (ninguna regla encaja).

Para cambiar las reglas basta con editar la ficha: la tabla y la siguiente exportación ya usan las nuevas.

| Caso | `id` de la plantilla |
| --- | --- |
| 12. Paga anuncios y sus redes están paradas | `anuncios_y_redes_paradas` |
| 1. Ya tiene el píxel de Meta | `captacion_pixel_meta` |
| 2. Invierte en Google, no en Meta | `captacion_google_ads` |
| Captación sin señal concreta (reserva) | `captacion_general` |
| 10. Busca a alguien para redes | `contenido_busca_cm` |
| 5. Redes paradas | `contenido_redes_paradas` |
| 6. Sin redes | `contenido_sin_redes` |
| 11. Tiene audiencia pero no la mueve | `contenido_audiencia_parada` |
| 7. Contenido sin vídeo o que no engancha | `contenido_sin_video_redes` |
| 8. Publica a rachas o cada vez menos | `contenido_a_rachas` |
| 6. Su web no enlaza Instagram | `contenido_sin_instagram` |
| 9. Sin vídeo en la web | `contenido_sin_video_web` |
| Contenido sin señal concreta (reserva) | `contenido_general` |

El caso 3 (captación de propietarios) y los de inmobiliarias tendrán plantilla cuando existan sus señales (docs/06). En el lote de inmobiliarias (2026-12-08), las A y B quedan así: `contenido_sin_instagram` 162, `captacion_general` 71, `contenido_redes_paradas` 54, `captacion_pixel_meta` 40, `contenido_audiencia_parada` 21, `anuncios_y_redes_paradas` 19, `contenido_sin_video_redes` 15, `captacion_google_ads` 12, `contenido_a_rachas` 11, `contenido_busca_cm` 10.

## Lo que trae cada fila de `smartlead.csv`

| Columna | Qué es | Ejemplo |
| --- | --- | --- |
| `first_name`, `last_name`, `cargo` | Quién decide | Juan, García, gerente |
| `company_name`, `website`, `municipio`, `sector` | La empresa | Inmobiliaria Ejemplo, inmoejemplo.es, Molina de Segura, inmobiliaria |
| `grupo` | Potencial: A o B | A |
| `senal_principal` | El motivo más fuerte para escribirle (decide el caso) | REDES_ABANDONADAS |
| `evidencia` | El dato concreto de esa señal, **en nota interna** | Instagram @cuenta: última publicación el 25 de noviembre de 2026 (leído por la extensión de Instagram el 2026-12-07) |
| `redes` | Resumen del estudio de redes, si se hizo | (vacío si nadie lo ha revisado) |
| `servicio` | Sistema de captación o Sistema de contenido | Sistema de contenido |
| `plantilla` | La plantilla de Smartlead que le toca (id) | contenido_redes_paradas |
| `oferta_entrada` | La oferta para la llamada, según el servicio | Auditoría gratis de sus redes… |
| `origen_contacto` | De dónde salió la persona y su email (RGPD) | web de la empresa |

`smartlead_generico.csv` (plan B) tiene las mismas columnas, pero el email es el genérico de la empresa (info@…) y el nombre es el de quien decide: el texto va **a la atención de esa persona** ("¿Podéis hacérselo llegar a Juan?").

## Reglas para todos los casos

- **`evidencia` no se pega tal cual:** es una nota interna y a veces dice cómo se obtuvo el dato (la extensión, el píxel). Sirve para leer el dato y escribirlo con palabras normales, o para elegir la variante de la plantilla.
- **Un hallazgo, uno solo, y comprobable.** El que dice `senal_principal` con el dato de `evidencia`. Si la persona entra en su Instagram o su web, tiene que ver lo mismo.
- **Sin criticar.** "Tenéis margen para…", no "vuestro Instagram está mal".
- **No contar cómo lo sabemos.** "He visto vuestra web / vuestro Instagram", nunca herramientas, píxeles ni bases de datos.
- **Lo que no se puede ver desde fuera no se afirma.** El píxel de Meta dice que lo instalaron, no que anuncien ahora ni cuánto gastan.
- **Cerrar con la oferta de entrada** del servicio (`oferta_entrada`), no con "¿hablamos?".
- **Primer email corto:** 3–5 frases. El resto, en los seguimientos.

## Casos del Sistema de captación (Meta Ads)

**1. Ya tiene el píxel de Meta** — `RUNNING_META_ADS`
- Visto: su web tiene el píxel de Meta instalado.
- Lectura: ha invertido o piensa invertir en Meta Ads. Puede estar haciéndolo solo o con una agencia que no le convence.
- Entrada: "He visto que tenéis la web preparada para campañas en Meta…". Ofrecer previsión de resultados (la calculadora) en lugar de prometer.
- Con el estudio de redes o la biblioteca de anuncios (ampliación 7 de docs/06): si anuncia solo con imágenes, proponer probar vídeo frente a imagen.

**2. Invierte en Google, no en Meta** — `RUNNING_GOOGLE_ADS`
- Visto: etiqueta de Google Ads en su web.
- Lectura: ya paga por captar; Meta es un canal que no está probando.
- Entrada: "Ya estáis invirtiendo en captar clientes por Google; en vuestro sector Meta suele dar compradores (o propietarios) a menos coste…". Oferta: la calculadora.

**3. Capta propietarios en su web** — página «vende tu casa» o «valoración gratuita» (ampliación 16 de docs/06, aún sin señal)
- Visto: tiene una página para propietarios que quieren vender.
- Lectura: necesita propietarios, y esa página vive del tráfico que le llegue.
- Entrada: "Tenéis una página de valoración para propietarios; con una campaña en Meta se le puede llevar tráfico de vuestra zona…".

**4. Atiende por WhatsApp** — `WHATSAPP_CONTACTO` (solo como apoyo, no como caso propio)
- Encaja con anuncios que llevan a una conversación de WhatsApp en vez de a un formulario. Sirve como segunda frase del caso 1 o 2.

## Casos del Sistema de contenido (redes)

**5. Redes paradas** — `REDES_ABANDONADAS`
- Visto: la última publicación es de hace más de 90 días (`evidencia` trae la fecha).
- Entrada: "Vi que vuestro Instagram lleva desde julio sin publicar…" y proponer el planning del próximo mes (la auditoría).

**6. Sin redes o sin Instagram** — `SIN_REDES`, `SIN_INSTAGRAM`
- Visto: no tiene perfil o su web no enlaza ninguno.
- Entrada: hablar de la oportunidad, no de la falta: "En vuestra zona, la gente que busca piso ya mira primero Instagram…".
- Cuidado con `SIN_INSTAGRAM` sin estudio de redes: puede tener cuenta aunque la web no la enlace. Si `redes` está vacío, mejor el caso 9 u otro.

**7. Contenido sin vídeo o que no engancha** — `SIN_REELS`, `CONTENIDO_POBRE`, `IG_INTERACCION_BAJA`
- Visto: ningún reel en 90 días, contenido marcado como pobre, o "me gusta" y comentarios muy por debajo de las demás inmobiliarias del lote.
- Entrada: "Casi todo lo que publicáis son fotos de los inmuebles; los recorridos en vídeo corto son lo que más alcance da ahora…".
- Nunca decir "vuestro contenido es pobre": es una nota interna.

**8. Publica a rachas o cada vez menos** — `IG_A_RACHAS`, `IG_PUBLICA_MENOS`
- Visto: tres semanas o más sin publicar en los últimos 90 días, o la mitad que hace mes y medio.
- Lectura: falta tiempo o un sistema, no ganas.
- Entrada: "Se nota que cuando publicáis lo hacéis bien, pero hay semanas sin nada…". Encaja un calendario fijo y una grabación al mes.

**9. Sin vídeo en la web** — `SIN_VIDEO`
- Visto: ni vídeos ni recorridos en la web.
- Con la cartera (ampliación 15, aún sin señal) es mucho más fuerte: "Tenéis más de 100 inmuebles publicados y ninguno con vídeo…".
- Sin cartera, solo como apoyo de otro caso: casi todas las webs del lote lo tienen.

**10. Busca a alguien para redes** — `HIRING_ROLE`
- Visto: oferta de empleo de community manager, marketing o fotógrafo en su web.
- Entrada: "He visto que buscáis community manager; por lo que cuesta una contratación, podéis tener el equipo completo (grabación, edición y publicación) sin permanencia…".

**11. Tiene audiencia pero no la mueve** — `IG_AUDIENCIA` con `IG_A_RACHAS`, `IG_PUBLICA_MENOS` o `IG_INTERACCION_BAJA`
- Visto: más seguidores que la mayoría del lote, pero publica poco o engancha poco.
- Entrada: "Tenéis una comunidad grande en Instagram que ahora mismo no está recibiendo contenido…".

## Casos de los dos servicios juntos (Departamento de marketing)

**12. Paga anuncios y sus redes están paradas** — `RUNNING_META_ADS` o `RUNNING_GOOGLE_ADS` con `REDES_ABANDONADAS`, `SIN_REELS` o `CONTENIDO_POBRE`
- Lectura: invierte en traer gente, pero lo que encuentra al llegar a su Instagram no convence.
- Entrada: unir las dos cosas: anuncios y contenido del mismo equipo.

## Casos solo para inmobiliarias (cuando existan las señales)

- **Mucha cartera y poco contenido** (ampliaciones 15 y 16): "Con N inmuebles publicados, un vídeo por inmueble ya es un mes entero de contenido…". Es el caso que más encaja con una cuota mensual.
- **Cartera que se mueve** (altas recientes en el sitemap): "Estáis metiendo inmuebles nuevos cada semana…". Indica actividad comercial y presupuesto.
- **Cartera de alto valor** (ampliación 18, precio medio): producción más cuidada para viviendas que se venden por la imagen.

## Seguimientos

Si no responde, el segundo y el tercer email pueden usar otra señal de la misma fila (está en `completo.csv`) o la prueba social del sector. La columna `grupo` sirve para ordenar: primero las A.

## Lo que falta en Radar para algunos casos

- Casos 3, 9 (con cartera) y los de inmobiliarias: ampliaciones 15, 16 y 18 de docs/06.
- Cifras listas para pegar en la plantilla (`dato_1`, `dato_2`: "120 inmuebles", "última publicación hace 5 meses"): ampliación 17. Hasta entonces, `evidencia` trae el dato en una nota interna que no se puede pegar en el email.
