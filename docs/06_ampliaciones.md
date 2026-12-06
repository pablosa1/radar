# 06. Ampliaciones posibles

Ideas para después de la versión 1. **Ninguna está hecha**: cada una se decide antes con el usuario. Las que necesitan una dependencia nueva, algo de pago o tocar la configuración del equipo lo dicen.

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
| 11 | Instagram por API oficial | Estudio de redes automático en cuentas profesionales | 0 € | App de desarrollador de Meta y cuenta profesional de Instagram | Medio |
| 12 | Encontrar perfiles con una API de búsqueda | El enlace a sus redes aunque su web no lo ponga | Según el servicio | Elegir servicio, clave en `.env` y aprobarlo | Pequeño |
| 13 | Calendario de llamadas | Ver y gestionar en el panel las llamadas con los interesados, cada una con su ficha | 0 € (o el del calendario que se conecte) | Decidir qué calendario usa el cliente y si se conecta por API | Medio |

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

**9. IA para casos difíciles.** Ya prevista en docs/01: detrás de un interruptor y registrando qué dato vino de la IA. Serviría para sacar nombre y cargo de un párrafo libre o para clasificar el sector por el texto de la web. El proveedor recibiría texto con nombres, así que haría de encargado del tratamiento: consultarlo con el abogado.

**10. Subir a Smartlead por API.** Cargar `smartlead.csv` y `smartlead_generico.csv` en sus campañas sin pasar por la importación a mano. Radar escribiría en un servicio externo: siempre con confirmación y la clave en `.env`. Con la misma API se podrían traer los resultados del punto 3.

**11. Instagram por API oficial.** La API de Instagram da seguidores, publicaciones y fechas de otras cuentas, pero solo si son de empresa o de creador. En las clínicas dentales revisadas el 2026-12-06 la mayoría son cuentas personales, así que el estudio de redes se hace a mano (docs/02). Si con más lotes se ve que muchas cuentas sí son profesionales, se puede rellenar automáticamente esa parte y dejar a mano solo el resto.

**12. Encontrar perfiles con una API de búsqueda.** Cuando la web no enlaza sus redes, hoy la persona abre una búsqueda preparada. Una API oficial de búsqueda (la de Google u otra) haría esa búsqueda sola y dejaría el enlace al perfil en la cola. Buscar en Google con un programa sin su API no se puede: sus condiciones y su robots.txt lo prohíben. Antes de elegir servicio, comprobar disponibilidad, condiciones y precio en su documentación oficial.

**13. Calendario de llamadas.** Una pantalla "Llamadas" en el panel con las reuniones agendadas con los interesados, en vista de semana y de lista. Cada llamada lleva la empresa (enlace a su ficha, con las señales y el estudio de redes), quién decide, el servicio y la oferta de entrada que se propuso, y lo que respondió. Después de la llamada, un clic para decir cómo fue (hecha y válida, no válida, no se presentó, reprogramada) y una nota: con eso se mide el coste por reunión válida y se afina a quién escribir. Dos maneras de llenarlo:
- **A mano**, desde la ficha de la empresa ("agendar llamada"): sin dependencias ni servicios externos.
- **Conectado al calendario donde reservan los interesados** (el que elija el cliente): Radar leería las reservas por su API oficial y las cruzaría con la empresa por el email. Es una fuente externa con datos de personas (nombre, email, hora): clave en `.env`, solo lectura y visto bueno antes. Antes de elegir, comprobar la API y sus condiciones en su documentación oficial.

Tablas nuevas: `llamadas(id, empresa_id, persona_id, empieza, termina, estado, resultado, nota, origen, creada_en)`. La exportación diaria a un `.ics` permitiría verlas en cualquier calendario sin conectar nada. Una llamada no cuenta como envío: Radar sigue sin enviar emails.

## Orden propuesto

1. **2 y 1 juntos** (MX y formatos aprendidos), en cuanto haya verificaciones reales. Son los que más bajan el coste por contacto.
2. **3** (resultados de Smartlead), tras la primera campaña: cierra el círculo de bajas y rebotes.
3. **4** (índice al día), tras la primera indexación real.
4. **6** cuando el abogado dé el plazo. El resto, según lo que enseñen los primeros lotes.
