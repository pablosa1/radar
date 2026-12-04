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

## Puesta en marcha (Windows, PowerShell)

Requiere Python 3.12. Desde la carpeta `radar`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m radar iniciar
.\.venv\Scripts\python.exe -m pytest -q
```

Se ejecuta siempre con `.\.venv\Scripts\python.exe -m radar <comando>`. El lanzador `radar.exe` lo bloquea el Control de aplicaciones de Windows.

Las claves de los verificadores van en `.env` (copia `.env.example`). `.env`, `datos/` y `exportaciones/` no se suben a git.

## Primer uso previsto

Piloto de [Mafix Studios](../Plan_Piloto_Murcia.md): agencia de redes sociales y Meta Ads en Murcia, con la hostelería como primer sector.

## Pendiente de decidir

- [x] Instalar Python 3.12 en el equipo.
- [ ] Verificador por defecto: Reoon (600 comprobaciones gratis al mes) o Reacher autoalojado, que es el que propone el plan piloto.
- [x] Contacto del identificador del rastreador: un email, en `RADAR_CONTACTO` de `.env` (no hay web todavía). Cambiar por la URL de Crece cuando exista.
- [x] 5 webs reales para la primera prueba de la fase 2 (inmobiliarias de Murcia).
- [x] Sitemaps índice: hasta 3 sub-sitemaps por empresa, parando al contar 300 páginas. Límite por empresa subido a 13 peticiones (docs/05). Sin tramos de tamaño por ahora: para Mafix la web no es el foco.
- [ ] Portadas que responden 401/403 (bloqueo antibots, acceso restringido): ahora cuentan como `caida`. Decidir si merecen un estado propio.
- [ ] Qué significa "encaja en el segmento" para el grupo B. Necesario en la fase 6.
- [ ] Añadir `uvicorn` como dependencia para servir el panel. No está en docs/04, se pregunta en la fase 7.
- [ ] Revisión del abogado: base legal para guardar nombre, cargo y email de decisores (RGPD) y uso posterior en email comercial (LSSI).
- [ ] Señales clave de Mafix, a confirmar en la entrevista con el cliente.
