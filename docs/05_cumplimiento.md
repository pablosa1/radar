# 05. Cumplimiento, límites y costes

Este documento recoge reglas técnicas, no asesoramiento legal. Antes del primer uso real, el abogado debe revisar los puntos marcados con ⚖️ (pendiente en el [plan piloto](../../Plan_Piloto_Murcia.md)).

## 1. Rastreo respetuoso

- **robots.txt obligatorio.** Se lee antes de cualquier otra petición al dominio. Si prohíbe una ruta para nuestro identificador o para `*`, esa ruta no se descarga. Se respeta `Crawl-delay`.
- **Identificador propio:** `RadarBot/0.1 (+<URL de contacto de Crece>)`. No se finge ser un navegador. La URL está pendiente.
- **Ritmo:** máximo 1 petición por segundo por dominio y 10 dominios en paralelo. Tiempo de espera de 15 s por petición. Como mucho 2 reintentos ante errores temporales (5xx, tiempo agotado). Ante un 429 o 503, se deja ese dominio para el final.
- **Volumen por empresa:** como máximo 3 + 1 (GTM) + 3 sub-sitemaps + 6 páginas internas = 13 peticiones. Los sub-sitemaps solo se piden si el sitemap es un índice, y se deja de pedir en cuanto se cuentan 300 páginas (decidido el 2026-12-04; antes eran 10 peticiones sin sub-sitemaps).
- **Solo páginas públicas:** nada de iniciar sesión, enviar formularios, saltar captchas ni usar proxies para esquivar bloqueos.
- **Fuentes prohibidas** (README de Crece): LinkedIn y Google Maps. Tampoco se visitan Instagram, TikTok ni Facebook; solo se anota si la web enlaza a ellas.
- Las páginas descargadas se guardan en caché como máximo 90 días, solo para no volver a pedirlas.

## 2. Datos personales ⚖️

Nombre, cargo y email profesional de una persona son **datos personales** aunque sean de trabajo, así que aplica el RGPD.

- **Minimización:** solo nombre, cargo, email profesional y de dónde salió cada dato. Ni teléfonos personales, ni fotos, ni redes personales, ni datos de empleados que no deciden.
- **Origen y fecha de cada dato**, para poder informar a la persona de dónde se obtuvo su dato (artículo 14 del RGPD) si lo pide o en el primer email.
- **Lista de exclusión central:** quien pide la baja entra en la lista. Se cruza antes de verificar y antes de exportar. El README exige ejecutar las bajas en menos de 24 horas.
- **Derecho de supresión:** `radar olvidar --email` borra a la persona, sus emails, sus observaciones y su caché, y deja solo el email en la lista de exclusión para no volver a contactarla.
- **Conservación:** proponer al abogado un plazo, por ejemplo 12 meses sin uso, tras el cual las personas se borran automáticamente.
- **Base legal:** previsiblemente interés legítimo, con su evaluación documentada. Lo confirma el abogado.
- **Envío comercial:** el email en frío en España está restringido por la LSSI. Esto afecta al uso en Smartlead, no a Radar, pero Radar no debe usarse para enviar hasta que el abogado lo apruebe.
- **Proveedores externos:** los verificadores reciben el email (y Hunter, el dominio). Hay que revisar sus condiciones y si actúan como encargados del tratamiento.
- **Seguridad:** la base de datos y las exportaciones se quedan en el equipo, fuera de git. El panel solo escucha en local.

## 3. Licencias

- **Sellbird es AGPL-3.0.** Radar **no copia** su código, sus prompts ni sus archivos de datos. Se usa solo como referencia de funcionalidad (qué señales existen y qué páginas leer), algo que no está protegido por la licencia.
- Las versiones antiguas, cuando se llamaba Harvey (hasta la 0.3.x), eran MIT según su documentación. No está comprobado. Si alguna vez se quiere reutilizar código, comprobar antes la licencia de esa versión concreta y mantener su aviso.
- Revisar la licencia de cada dependencia antes de añadirla.

## 4. Costes

| Concepto | Coste |
| --- | --- |
| Perfil, señales, decisores, formato de email | 0 € (solo tiempo y conexión) |
| Verificación | 1 crédito por persona. Con unas 660 empresas al mes y el cupo gratis de Reoon (600 al mes, comprobar), el coste es casi 0 € |
| Servidor | 0 €, se ejecuta en el equipo |

Controles: estimación antes de verificar, `--max-creditos` obligatorio, caché de 90 días y registro de cada crédito en la tabla `creditos`.

## 5. Límites conocidos

- **Webs hechas con JavaScript** (Wix y otras): sin navegador se ve menos contenido. Se marcan con `web_js`.
- **Pymes sin página de equipo:** en muchos bares y comercios no habrá nombre en la web. El aviso legal ayuda en autónomos, pero en sociedades solo da la razón social. Habrá bastantes empresas que solo tengan email genérico (grupo C).
- **Píxel ≠ anuncios activos:** ver [02_senales.md](02_senales.md).
- **Formato de email deducido:** si la empresa no publica ningún email personal, el candidato es una suposición, y solo se usa si el verificador lo confirma.
- **Servidores que aceptan todo** (catch-all): el verificador no puede confirmar el buzón y queda como `arriesgado`.
