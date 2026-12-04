# 03. Decisores, emails y verificación

## 1. Encontrar a quien decide

### Páginas que se leen

Como máximo **6 páginas internas por empresa**, además de las 3 del perfil. Se eligen en este orden:

1. Enlaces del menú o del pie cuyo texto o ruta coincida con: `equipo`, `nosotros`, `quienes-somos`, `sobre-nosotros`, `conocenos`, `about`, `team`, `historia`.
2. `contacto` / `contact`.
3. **`aviso-legal`** y **`politica-de-privacidad`** *(propio de España)*. La LSSI obliga a publicar el titular de la web. En autónomos y negocios pequeños suele aparecer **el nombre del dueño**, y en la política de privacidad, el "responsable del tratamiento". En empresas con forma de sociedad aparece la razón social y el CIF, que también se guardan.
4. Si no hay enlaces, se prueban esas rutas directamente, siempre que robots.txt lo permita.

### Cómo se extraen las personas

Por orden de fiabilidad:

1. **Datos estructurados** (`schema.org`): `Person`, `founder`, `employee` con `name` y `jobTitle`. Confianza alta.
2. **Tarjetas de equipo**: bloques repetidos con nombre + cargo (encabezado + párrafo corto). Confianza alta.
3. **Frases**: "fundado por X", "X, fundadora", "gerente: X", "dirigido por X", "al frente está X", "X, chef y propietario". Confianza media.
4. **Aviso legal / privacidad**: "titular: X", "responsable: X", "D./Dña. X", "X, con NIF…". Si es una persona física, se marca `LIKELY_OWNER`. Si es una sociedad (S.L., S.A., S.L.U.), se guarda como razón social, no como persona. Confianza media.

**Validación del nombre:** 2 a 4 palabras con mayúscula inicial. Debe incluir un nombre de pila de una lista de nombres españoles frecuentes (archivo de datos ampliable). No puede contener palabras de empresa (S.L., Restaurante, Grupo…).

### Cargos y prioridad

La ficha del cliente define los cargos preferidos en orden. Por defecto:

1. Propietario/a, dueño/a, fundador/a, socio/a, CEO, gerente, director/a general.
2. Director/a o responsable de marketing, comunicación o redes.
3. Director/a de operaciones, de sala, chef ejecutivo (hostelería).

Se guardan **como máximo 2 personas por empresa**, las de mayor prioridad. Si nadie tiene cargo reconocible pero aparece en el aviso legal como persona física, se toma como dueño probable.

### Nombres españoles

- Se separa nombre de pila y apellidos. "María José García López" → nombre "María José", apellido1 "García", apellido2 "López".
- Se conservan las tildes en el nombre mostrado, y se quitan para construir emails (`maria.jose`, `garcia`).
- Partículas: "de", "del", "de la" van con el apellido ("Juan de la Cruz" → apellido1 "de la Cruz", para email `delacruz`).

## 2. Deducir el email

### Aprender el formato de la empresa

1. Se recogen **todos los emails publicados** en las páginas descargadas, incluidos los `mailto:` y los ofuscados simples (`[arroba]`, `(at)`, el email ofuscado de Cloudflare).
2. Se separan en **genéricos** (info, hola, contacto, reservas, admin, administracion, rrhh, ventas, comercial, pedidos, eventos…) y **personales**.
3. Si hay emails personales con un nombre que coincide con una persona encontrada, se deduce el formato. Ejemplo: `mgarcia@` + "María García" → `inicial+apellido1`.
4. Se guarda como señal `EMAIL_PATTERN` con su evidencia.

### Formatos contemplados

`nombre`, `nombre.apellido1`, `nombreapellido1`, `inicial+apellido1`, `inicial.apellido1`, `nombre.inicial`, `nombre_apellido1`, `apellido1`, `nombre.apellido1.apellido2`.

### Candidato

- Si se conoce el formato → **un único candidato** por persona.
- Si no se conoce → el formato más frecuente en pymes españolas, por orden configurable (por defecto `nombre`, luego `nombre.apellido1`). Se verifica **solo el primero** (opción `--max-candidatos`, por defecto 1, como Sellbird). Así no se gastan créditos probando combinaciones.
- Si el email de la persona ya aparece publicado tal cual en la web → se usa ese, con confianza alta.
- Dominio del email: el de la web. Si todos los emails publicados usan otro dominio (por ejemplo `@gmail.com` o un dominio de grupo), se guarda como aviso y **no se inventa** un email en ese otro dominio, salvo que esté publicado.

### Email genérico como alternativa

Si no hay persona, o no se puede verificar su email, se guarda el mejor genérico publicado (prioridad: `hola`, `info`, `contacto`…). Siempre va marcado como `generico` y por defecto cae en el grupo C.

## 3. Verificar

### Interfaz común

Todos los verificadores implementan la misma interfaz:

```
verificar(email) -> ResultadoVerificacion(
    estado: verificado | arriesgado | invalido | desconocido,
    detalle_proveedor: texto,
    creditos_gastados: número,
    fecha
)
```

`arriesgado` = el servidor acepta cualquier dirección (catch-all) y no se puede confirmar.

### Proveedores

| Proveedor | Para qué | Cupo gratis (según la documentación de Sellbird, **comprobar en la web del proveedor**) |
| --- | --- | --- |
| **Reoon** | Verificador por defecto | 600 comprobaciones al mes |
| **ZeroBounce** | Alternativa. Mejor con dominios de Google Workspace o Microsoft 365 que aceptan todo | 100 al mes |
| **Hunter** | Verificador y búsqueda por dominio | 25–50 al mes (la documentación de Sellbird se contradice) |
| **Reacher** (autoalojado) | Opción del plan piloto. Sin coste por crédito, pero hace la comprobación SMTP desde nuestro servidor | — |

Los puntos de acceso, la autenticación y el significado de cada respuesta se toman de la **documentación oficial de cada proveedor** al implementarlo. No se deben suponer. Las claves van en `.env`, nunca en el código ni en la base de datos.

### Reglas

- Cache de 90 días por email.
- Cruce con la lista de exclusión antes de cada llamada.
- Límite de créditos por ejecución y registro de cada crédito gastado (proveedor, fecha, lote).
- Se respetan los límites de velocidad del proveedor. Ante un error temporal, 3 reintentos con espera creciente. Ante falta de créditos, se para la fase y se informa.
- **Nunca** se exporta a `smartlead.csv` un email `invalido`, `desconocido` o sin verificar. `arriesgado` solo entra si la ficha lo permite (por defecto, no).

## 4. Datos que se guardan de cada persona

`nombre_completo`, `nombre`, `apellido1`, `apellido2`, `cargo`, `prioridad_cargo`, `es_probable_dueno`, `metodo_extraccion` (schema, tarjeta, frase, aviso_legal), `confianza`, `url_origen`, `fecha_extraccion`.

No se guarda nada más de la persona: ni teléfono personal, ni foto, ni redes personales. Ver [05_cumplimiento.md](05_cumplimiento.md).
