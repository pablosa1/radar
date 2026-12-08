# 06. Ampliaciones posibles

Ideas para después de la versión 1. Cada una se decide antes con el usuario. **Hechas:** 15, 16 y 18 (2026-12-08); el resto, no. Las que necesitan una dependencia nueva, algo de pago o tocar la configuración del equipo lo dicen.

## Resumen

| # | Ampliación | Qué gana | Coste | Necesita | Esfuerzo |
| --- | --- | --- | --- | --- | --- |
| 1 | Formatos de email aprendidos | Acertar el email a la primera; menos créditos | 0 € | Unos cientos de verificaciones reales | Medio |
| 2 | Proveedor de correo por MX | Mejor formato; no gastar en dominios sin correo | 0 € | `dnspython` (dependencia nueva) | Pequeño |
| 3 | Resultados de Smartlead | Rebotes y bajas de vuelta a Radar; saber qué señales funcionan | 0 € | Un export de Smartlead de ejemplo | Medio |
| 4 | Índice del BORME al día | No olvidarse de actualizarlo | 0 € | Nada, o una tarea programada de Windows | Pequeño |
| 5 | Autores del blog (RSS) | Algún nombre más en webs sin página de equipo | 0 € | 1 petición más por empresa | Pequeño |
| 6 | Conservación automática | Cumplir el plazo que fije el abogado | 0 € | El plazo | Pequeño |
| 7 | Anuncios activos confirmados | Pasar de "tiene el píxel" a "anuncia ahora" | 0 € | Cuenta de desarrollador de Meta y decidir si encaja en las reglas | Medio |
| 8 | Webs hechas con JavaScript | Leer Wix y similares | 0 € | Playwright y un navegador (dependencia grande) | Medio |
| 9 | IA para casos difíciles | Nombres y cargos en párrafos libres | Por uso | Clave de API y visto bueno del abogado | Medio |
| 10 | Subir a Smartlead por API | Quitar la importación a mano | 0 € | Clave de Smartlead | Pequeño |
| 11 | Instagram por API oficial | Descartada: se usa la extensión de Instagram | — | — | — |
| 12 | Encontrar perfiles con una API de búsqueda | El enlace a sus redes aunque su web no lo ponga | Según el servicio | SerpApi ya se usa para encontrar webs (`radar buscar-web --buscador`); falta usarlo para las redes | Pequeño |
| 13 | Calendario de llamadas compartido | Crece y el cliente ven las mismas llamadas, cada una con su ficha, y el cliente marca cómo fue | 0 € o el del calendario/hosting | Elegir cómo compartirlo (calendario por API, `.ics` o página propia) y aprobarlo | Medio |
| 14 | Respuesta al instante a los interesados | Contestar en segundos y no en horas a quien responde con interés, con el enlace para reservar la llamada | Por uso (IA) y lo que cobre el servicio de envío | Webhook o API de Smartlead, decidir qué se contesta solo y visto bueno del abogado | Medio |
| 15 | **Hecha.** Volumen de cartera (sitemap) | Inmuebles publicados y altas recientes: `CARTERA_GRANDE`, `CARTERA_ACTIVA` | 0 € | Nada (el sitemap ya se descarga) | Pequeño |
| 16 | **Hecha.** Tour virtual y captación de propietarios | Matterport y similares en la señal de vídeo; páginas «vende tu casa» o «valoración gratuita» | 0 € | Nada | Pequeño |
| 17 | Personalización del email con cifras | Cifras listas para la plantilla (`dato_1`, `dato_2`); los casos y la plantilla de cada empresa están en docs/07 | 0 € | Las plantillas de Smartlead | Pequeño |
| 18 | **Hecha.** Fichas de inmueble | Precio medio (perfil premium), fotos por inmueble y vídeo en las fichas | 0 € | 3 peticiones más por empresa | Medio |
| 19 | Varias oficinas | Empresas en crecimiento | 0 € | Guardar más de una dirección por empresa | Medio |

## Detalle

**1. Formatos de email aprendidos.** Cada verificación real dice qué formato funcionó (`nombre@`, `nombre.apellido1@`…). Se guarda solo el recuento por sector y por proveedor de correo, sin el email. Cuando una empresa no publica ningún email de persona, se prueba primero el formato que más acierta en su grupo, en vez del orden fijo de `emails.yaml`. Con pocos datos engaña, así que solo cuenta a partir de un mínimo de aciertos por grupo (por ejemplo 30).

**2. Proveedor de correo por MX.** Una consulta DNS por dominio, que no toca la web de la empresa, dice quién recibe su correo: Google Workspace, Microsoft 365, el hosting o nadie. Sirve para:
- separar los formatos aprendidos por proveedor (punto 1);
- no deducir ni verificar emails en dominios sin correo;
- elegir verificador: ZeroBounce va mejor con Google y Microsoft (docs/03).

Python no trae consulta de MX, así que haría falta `dnspython` (licencia ISC).

**3. Resultados de Smartlead.** Importar el CSV de resultados de una campaña:
- los rebotes marcan el email como inválido y corrigen el formato aprendido;
- las bajas entran solas en la lista de exclusión, ya que hay que ejecutarlas en menos de 24 horas (docs/05);
- las respuestas por grupo y señal dicen si los pesos de la ficha aciertan.

**4. Índice del BORME al día.** Repetir `radar indexar-borme` solo descarga los días nuevos (unos minutos a la semana). Hay dos maneras:
- que `radar borme` baje antes los días que falten de las provincias del lote;
- una tarea semanal en el Programador de tareas de Windows. Cambia la configuración del equipo, así que solo con el visto bueno del usuario.

**5. Autores del blog.** Muchas pymes firman sus entradas, y el feed RSS (`/feed`) trae el autor de cada una. Costaría una petición más por empresa, respetando robots.txt. Solo vale si el autor coincide con alguien con cargo o con el titular del aviso legal: un nombre suelto no basta para escribirle. No se usaría la API de usuarios de WordPress (`/wp-json/wp/v2/users`): aunque responda, es enumerar usuarios. En pymes pequeñas aporta poco.

**6. Conservación automática.** Un `radar purgar` que borre personas, emails y candidatos sin uso en N meses y deje las exclusiones. Espera al plazo del abogado (docs/05).

**7. Anuncios activos confirmados.** Hoy el píxel de Meta indica que la empresa puede anunciarse, no que lo haga (docs/02). La Biblioteca de anuncios de Meta tiene API oficial. Hay que comprobar en su documentación qué anuncios comerciales da en España y con qué requisitos. Aunque no es visitar una red social, es una fuente de Meta: decidir antes si encaja en las reglas. Google no tiene API de su centro de transparencia, y no se rastrearía.

**8. Webs hechas con JavaScript.** Playwright, con un navegador sin ventana, solo para las empresas marcadas `web_js`. Es una dependencia grande (cientos de MB) y más lenta. docs/04 la dejó fuera de la versión 1.

**9. IA para casos difíciles.** Ya prevista en docs/01: detrás de un interruptor y registrando qué dato vino de la IA. Serviría para sacar nombre y cargo de un párrafo libre o para afinar el tipo de negocio cuando las reglas no lo reconocen (hoy se hace con palabras y puntos: `src/radar/tipo_negocio.py`). El proveedor recibiría texto con nombres, así que haría de encargado del tratamiento: consultarlo con el abogado.

**10. Subir a Smartlead por API.** Cargar `smartlead.csv` y `smartlead_generico.csv` en sus campañas sin pasar por la importación a mano. Radar escribiría en un servicio externo: siempre con confirmación y la clave en `.env`. Con la misma API se podrían traer los resultados del punto 3.

**11. Instagram por API oficial.** Descartada el 2026-12-07: se hizo (`radar instagram`) y el usuario la quitó el mismo día. Solo ve cuentas de empresa o de creador; las cuentas se leen con la extensión de Instagram (`extension-instagram/`, docs/02). A la extensión le falta revisarla con el abogado.

**12. Encontrar perfiles con una API de búsqueda.** Cuando la web no enlaza sus redes, hoy la persona abre una búsqueda preparada. Una API oficial de búsqueda (la de Google u otra) haría esa búsqueda sola y dejaría el enlace al perfil en la cola. Buscar en Google con un programa sin su API no se puede: sus condiciones y su robots.txt lo prohíben. Antes de elegir servicio, comprobar disponibilidad, condiciones y precio en su documentación oficial.

**13. Calendario de llamadas compartido con el cliente.** Un calendario que Crece y el cliente (Mafix) ven a la vez, con las llamadas agendadas con los interesados. El cliente ve cada llamada sin pedir nada: la empresa, quién decide, por qué encaja (señales y estudio de redes), el servicio y la oferta de entrada que se propuso, y lo que respondió. Después de la llamada, el cliente marca cómo fue (válida, no válida, no se presentó, reprogramada) con una nota: con eso se mide el coste por reunión válida y se afina a quién escribir.

El panel de Radar solo se abre en el equipo de Crece (127.0.0.1, con token: docs/04), así que no se puede compartir tal cual. Maneras de hacerlo, de menos a más trabajo:
- **Calendario compartido del cliente o de Crece** (el que ya usen): Radar crea o lee los eventos por su API oficial, y la descripción de cada evento lleva un resumen de la ficha. El cliente lo ve en su propio calendario. Clave en `.env` y visto bueno antes: Radar escribiría en un servicio externo, con nombres y emails de personas.
- **Suscripción `.ics`**: Radar genera un archivo de calendario con las llamadas y su resumen, y se publica en una dirección privada a la que el cliente se suscribe. Sin API, pero hay que alojar el archivo fuera del equipo y el cliente no puede marcar resultados desde ahí.
- **Página propia para el cliente**: una vista de solo sus llamadas, con acceso propio y fuera del equipo. Es la más completa (marcar resultados incluido), pero significa publicar datos personales en internet: hosting, accesos y revisión del abogado.

En Radar, en cualquier caso: tabla `llamadas(id, empresa_id, persona_id, empieza, termina, estado, resultado, nota, origen, creada_en)`, pantalla "Llamadas" en el panel (semana y lista) y "agendar llamada" desde la ficha de la empresa. El cliente solo ve sus propias llamadas, nunca las de otro cliente. Una llamada no cuenta como envío: Radar sigue sin enviar emails.

**14. Respuesta al instante a los interesados.** Hoy el compromiso es contestar en menos de 4 horas laborables, y a mano. Cuanto antes se contesta, más reuniones salen: quien acaba de responder todavía tiene el tema en la cabeza. La idea es un paso nuevo del pipeline, después del envío:
1. **Llega la respuesta.** Smartlead avisa a Radar de cada respuesta (webhook, o consulta periódica a su API). Radar la une a su empresa por el email y la guarda con la conversación.
2. **Se clasifica:** interesado, pide más información, no ahora, no le interesa, baja, respuesta automática (vacaciones, fuera de la oficina). Primero con reglas simples (palabras de baja, respuestas automáticas); para el resto, IA (ver punto 9).
3. **Se actúa según el tipo:**
   - **Interesado:** respuesta al instante en nombre del cliente (con el texto que ha aprobado), personalizada con la ficha (su nombre, lo que vimos en sus redes, la oferta de entrada) y con el enlace para reservar en el calendario compartido (punto 13). Aviso a Crece y al cliente.
   - **Pide información:** borrador listo para que lo revise una persona; no sale solo.
   - **Baja o "no me escribáis más":** a la lista de exclusión al momento (docs/05 pide menos de 24 horas) y se para su secuencia. Nunca se le contesta para intentar convencerle.
   - **No ahora / no le interesa:** se para la secuencia y queda anotado; nada automático.
   - **Respuesta automática:** se ignora y la secuencia sigue.
4. **Seguimiento:** si el interesado no reserva en 24-48 horas, un único recordatorio, también con texto aprobado.

Reglas: solo se contesta solo a "interesado" y con plantillas aprobadas por el cliente; ante cualquier duda de la clasificación, a revisión humana. Todo queda registrado (qué llegó, cómo se clasificó, qué se contestó y cuándo) y se puede apagar con un interruptor. El envío lo hace Smartlead desde los buzones de la campaña, nunca Radar ni el correo del cliente: es la primera vez que Radar provocaría un email, así que cambia la regla de que Radar no envía nada y hay que decidirlo antes. La IA recibe el texto de las respuestas (datos personales): proveedor como encargado del tratamiento, como en el punto 9, y visto bueno del abogado. Antes de elegir, comprobar en la documentación oficial de Smartlead qué webhooks y qué API de respuesta tiene y en qué plan.

**15, 16 y 18, hechas el 2026-12-08** (docs/02: `CARTERA_GRANDE`, `CARTERA_ACTIVA`, `CAPTA_PROPIETARIOS`, `CARTERA_PREMIUM`, `POCAS_FOTOS`, `INMUEBLES_SIN_VIDEO` y los tours en `SIN_VIDEO`). Para verlas en un lote ya perfilado hay que repetir el perfil (`radar perfil --forzar`): el de inmuebles es un sub-sitemap que antes no se abría y las fichas no se leían. Lo de abajo es lo que se midió antes de hacerlas.

**15–19. Del documento de investigación comercial para inmobiliarias (2026-12-08).** El usuario aportó una guía de investigación para vender contenido audiovisual y Meta Ads a inmobiliarias. Lo automático y gratis se añade aquí; lo que no se hace: sacar datos de Idealista o Fotocasa de forma automática (sus condiciones lo prohíben), entrar en TikTok, YouTube o Facebook de forma automática (solo una persona en el estudio de redes) y PageSpeed, BuiltWith o Screaming Frog (miden velocidad y SEO, no la necesidad de contenido o anuncios). Medido en el lote de inmobiliarias con las páginas ya guardadas (aproximado):
- **15.** 311 empresas tienen inmuebles en el sitemap; 146 con 50 o más, mediana 39. La fecha de última modificación de cada inmueble da las altas recientes, que miden actividad comercial. Hay que quitar los repetidos por idioma.
- **16.** Tour virtual en 36 webs y vídeo insertado en 25: casi ninguna. Captación de propietarios en unas 200 (el patrón hay que afinarlo).
- **7.** La API de la biblioteca de anuncios de Meta (`ads_archive`) devuelve todos los anuncios mostrados en la UE, no solo los políticos; se filtra por España y por tipo (imagen o vídeo) y se busca por identificador de página o por palabras. No da gasto ni resultados. Falta comprobar qué verificación pide el acceso. Primer paso, a mano: enlace a la búsqueda en la ficha y campos «anuncios activos» y «solo imagen / usa vídeo» en el estudio de redes.

## Orden propuesto

0. **Del documento de investigación** (acordado con el usuario el 2026-12-08): la columna Email del CSV, 15, 16 y 18 ya están hechas; quedan 7 a mano, 17 y 19.
1. **2 y 1 juntos** (MX y formatos aprendidos), en cuanto haya verificaciones reales. Son los que más bajan el coste por contacto.
2. **3** (resultados de Smartlead), tras la primera campaña: cierra el círculo de bajas y rebotes.
3. **4** (índice al día), tras la primera indexación real.
4. **6** cuando el abogado dé el plazo. El resto, según lo que enseñen los primeros lotes.
