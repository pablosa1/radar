# Radar

Herramienta interna de Crece. Recibe un CSV con las webs de las empresas que se van a contactar y devuelve, para cada una:

1. **Señales** detectadas en su web (anuncios, tecnología, vacantes, redes, web abandonada…).
2. **Quién decide** (nombre y cargo), sacado de las páginas públicas de la propia empresa.
3. **Su email**, deducido del formato de la empresa y **verificado** antes de exportarlo.
4. Un **grupo A, B o C** según la ficha del cliente, y un CSV listo para importar en Smartlead.

Todo se guarda en una base SQLite local y se consulta en un **panel local** en el navegador.

Radar **no envía emails** ni escribe mensajes. El envío sigue en Smartlead, con los buzones de Zapmail.

## Origen

Toma como referencia funcional cuatro piezas del proyecto open source [Sellbird](https://github.com/ethanplusai/sellbird): perfil de la web, señales, decisores y verificación de email. **No se copia su código**, porque Sellbird tiene licencia AGPL-3.0 (ver [docs/05_cumplimiento.md](docs/05_cumplimiento.md)). Se reescribe desde cero, adaptado a España y a la ficha de cada cliente.

## Documentos

| Documento | Contenido |
| --- | --- |
| [docs/01_especificacion.md](docs/01_especificacion.md) | Qué hace, flujo completo, entrada y salidas (CSV) |
| [docs/02_senales.md](docs/02_senales.md) | Catálogo de señales: qué significan y cómo se detectan |
| [docs/03_decisores_y_emails.md](docs/03_decisores_y_emails.md) | Cómo se encuentra a quien decide, su email y cómo se verifica |
| [docs/04_arquitectura.md](docs/04_arquitectura.md) | Stack, módulos, base de datos, ficha de cliente, comandos y panel |
| [docs/05_cumplimiento.md](docs/05_cumplimiento.md) | robots.txt, ritmo de peticiones, datos personales, licencias y costes |
| [PROMPT_INICIO.md](PROMPT_INICIO.md) | Prompt para arrancar el proyecto en una sesión nueva de Claude Code |
| [CAMBIOS.md](CAMBIOS.md) | Qué se ha añadido o modificado en cada fase |

## Primer uso previsto

Piloto de [Mafix Studios](../Plan_Piloto_Murcia.md): agencia de redes sociales y Meta Ads en Murcia, con la hostelería como primer sector.

## Pendiente de decidir

- [ ] Instalar Python 3.12 en el equipo (ver el plan piloto, sección 9).
- [ ] Verificador por defecto: Reoon (600 comprobaciones gratis al mes) o Reacher autoalojado, que es el que propone el plan piloto.
- [ ] URL de contacto que irá en el identificador del rastreador (User-Agent).
- [ ] Revisión del abogado: base legal para guardar nombre, cargo y email de decisores (RGPD) y uso posterior en email comercial (LSSI).
- [ ] Señales clave de Mafix, a confirmar en la entrevista con el cliente.
