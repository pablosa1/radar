# Resumen: «GTM Engineering in 2026 – A Complete Walkthrough»

Vídeo de Patrick Spychalski (YouTube, 1 h 21 min, en inglés): https://www.youtube.com/watch?v=3jIhI-joTMc

Resumen hecho el 2026-12-16 a partir de la transcripción automática de YouTube. Es material de referencia para decidir el nicho y la forma de trabajar de Crece; no es una decisión del proyecto.

**Quién habla:** es cofundador de una agencia de «go-to-market engineering» (The Kiln), que monta sistemas automáticos de prospección y ventas, y antes trabajó al principio de Clay. Dice que lo que cuenta caduca rápido: vale para unos 4–8 meses a partir de septiembre de 2026.

## 1. Cinco principios

1. **Las herramientas y los modelos cambian muy rápido.** No firmes contratos de 1–2 años y construye sistemas que se puedan adaptar a los modelos nuevos.
2. **Simple y fácil de usar.** Advierte contra el «síndrome del constructor»: un flujo sencillo acaba convertido en un monstruo que solo entiende quien lo hizo. El resultado tiene que llegarle al comercial hecho, sin que tenga que hacer nada. El mayor problema es que la gente lo adopte.
3. **Todo irá hacia agentes.** Se acaba eso de montar flujos a base de clics. El ingeniero de GTM será quien dirige a los agentes y quien decide qué sistemas hacer.
4. **Los datos siguen siendo lo principal.** La calidad cambia muchísimo de un proveedor a otro. Con buenas cascadas de proveedores («waterfalls») se cubren muchos más contactos.
5. **Cada sistema tiene que llevar claramente a más ventas cerradas.** Desconfía de las herramientas de IA que lo prometen. Su ejemplo son los «AI SDR»: datos malos y mensajes genéricos escritos por IA.

Todos los sistemas tienen la misma forma: **conseguir los datos → enriquecerlos y ordenarlos → razonar con un LLM → entregar el resultado** (un mensaje en Slack, un email…). Lo nuevo es el paso de razonamiento.

## 2. Los 12 casos de uso

1. **Definir el cliente ideal (ICP):** no lo decidas por intuición. Dale a un LLM los datos del CRM de unas 100–500 ventas cerradas y busca qué tienen en común los clientes que duran. Su ejemplo: las startups rellenan más formularios, pero las grandes empresas se quedan 5 años. Si no tienes tantas ventas, prueba mensajes distintos con varios tipos de cliente y mira cuál responde.
2. **Puntuar empresas:** hay tres formas de hacerlo: con una fórmula fija, con un agente o con un agente que aplica la fórmula y explica por qué. Recomienda dos puntuaciones separadas:
   - una de **encaje**, con datos que cambian poco;
   - otra de **señales**, con datos que cambian rápido y que avisan para actuar.

   Reparte las empresas en niveles 1, 2 y 3 en vez de un sí o no. Para calibrar, prueba la puntuación con 10–20 empresas que sabes que son un 10 y 10–20 que sabes que son un 0. Tienen que salir perfectas antes de pasar a los casos dudosos.
3. **Señales:** cuidado con el ruido; si llegan demasiados avisos, el equipo deja de leerlos. Las señales no valen todas lo mismo. Las que recomienda:
   - **visitas a la web** (con RB2B, pero filtrando las identificaciones falsas);
   - **ofertas de empleo**, la más infravalorada según él: lo que vale es el *texto* de las ofertas, no solo que existan (menciona Centreion);
   - **contactos que cambian de empresa** (antiguos clientes que se van a otra), con más del 90 % de conversión según dice;
   - **uso del producto**, en productos que se prueban gratis antes de comprar (por ejemplo, 15 personas de Google en el plan gratuito);
   - **señales propias** que no usa nadie más.
4. **Construir listas:** los datos se han abaratado muchísimo. Según el público:
   - si está en LinkedIn: Blitz API, Clay o Deepline;
   - **negocios locales** (dentistas, talleres…): Serper o Google Maps para la lista base, Exa o Parallel para filtrar, y el email sacado de su web y validado con ZeroBounce;
   - tiendas online: Store Leads;
   - sectores con registros públicos: hacer un programa propio que lea los registros, en vez de pagar a un proveedor.
5. **Prospección totalmente automática:** sirve cuando el ticket es bajo y hay muchas empresas a las que escribir, o cuando ya tienes un mensaje probado que funciona. Sus consejos:
   - **no dejes que la IA escriba el texto entero**: plantilla de un buen redactor con huecos que rellena la IA;
   - la **entregabilidad** falla en el 60–70 % de las empresas: no más de 15–20 emails al día por buzón, buzones de Google y Microsoft creados a mano y no servidores privados baratos;
   - lo que más cambia la tasa de respuesta es **la oferta y la primera frase**.
6. **«Copilotos» con una persona en medio:** lo mismo que la automática, pero un comercial revisa y retoca cada mensaje, o solo recibe la investigación y escribe él. El toque humano funciona mejor.
7. **Formularios de la web y reparto de contactos:** cada campo de más en el formulario baja mucho la conversión. Pide solo nombre y email y completa el resto con enriquecimiento, pero para eso necesitas una cobertura cercana al 100 %. Los contactos se reparten al comercial en el CRM y *después* de enriquecerlos.
8. **Reuniones:** antes, un dosier automático hecho con una skill de Claude conectada al grabador de llamadas, al email, a Slack y a un proveedor de datos. Después, un agente que actualiza el CRM, con un botón para que una persona lo apruebe.
9. **Propuestas:** una skill de Claude entrenada con propuestas anteriores y la transcripción de la llamada, que redacta en Google Docs sin que se note que es IA.
10. **Material para cuentas grandes (ABM):** Claude Design es la opción rápida, pero ya se le nota el estilo. Lo mejor es tener skills propias con herramientas de diseño (Hyperframes, Higgsfield), una por tipo de material, juntas en un plugin.
11. **Eventos presenciales:** saca todos los posts de LinkedIn que mencionan el evento, filtra con Claude quién va de verdad, quédate con los que encajan y escríbeles «nos vemos allí». Un cliente consiguió 30 respuestas positivas con 100–200 mensajes en Dreamforce.
12. **Limpieza del CRM** (para él, lo más importante): los datos se quedan viejos, son erróneos, faltan o no siguen un formato. La solución es normalizar, validar y volver a enriquecer en un proceso continuo con Clay, que escribe en el CRM de forma predecible y no deja que lo haga un agente.

## 3. Herramientas

- **Claude:** la que más futuro tiene. Recomienda mucho hacer un **plugin de Claude para todo el equipo de ventas**, con las skills hechas por una sola persona.
- **Clay:** se encarga de que todo funcione a escala (miles de filas a la vez, conexión con el CRM, mercado de proveedores de datos), pero su precio es complicado.
- **Datos y envío:** Deepline (cascada de datos como MCP), Blitz API (unos 500 $ al mes por datos de LinkedIn sin límite), Serper (Google Maps), RB2B, Instantly y Smartlead (envío automático), Outreach (equipos grandes) y lemlist (varios canales, aunque LinkedIn bloquea cuentas).
- **CRM:** no desaparecerán. Salesforce para empresas grandes, Attio es el más orientado a la IA y HubSpot está en medio.
- **Otras:** Railway, n8n, Gong, Fathom, Granola, Gamma y almacenes de datos (Snowflake, BigQuery…).
- **¿Sustituirá Claude Code a Clay?** No del todo. Clay sigue siendo mejor para el CRM y la seguridad, y tiene algunos datos exclusivos. Claude Code es más barato y flexible para casi todo lo demás. Avisa de que trabajó en Clay y puede ser parcial.

## 4. Hacia dónde va

Los agentes acabarán haciéndolo todo: crear y probar flujos, escribir y analizar campañas. El ingeniero de GTM será quien decide qué está bien y dirige a los agentes. Muchas herramientas acabarán siendo «solo un MCP». Recomienda aprender ya Claude Code y herramientas parecidas.

## Lo que toca a Radar

- Para negocios locales, su receta es casi la de Radar: lista desde Google Maps, email sacado de la web y validado.
- Van en la línea de Radar su insistencia en la calidad de los datos, la puntuación por niveles con las señales aparte y el aviso de no dejar a la IA el texto completo de los emails (los casos de email con plantilla de [07_casos_de_email.md](../07_casos_de_email.md)).
- Recuerda que algunas de sus fuentes (LinkedIn, scraping de redes) están fuera de las reglas de Radar ([05_cumplimiento.md](../05_cumplimiento.md)).
