"""Del BORME a personas candidatas: qué cargos deciden y cómo se elige la empresa buscada por nombre.

Los cargos del BORME son abreviaturas sin estandarizar ("Adm. Unico", "ADM.SOLIDAR.", "Cons.Del.Man";
lista de referencia en https://docs.librebor.me/reference/designations/). Cuentan los que dirigen:
administrador único, solidario o mancomunado, consejero delegado, presidente, gerente y socio único.
No cuentan apoderados, secretarios, vocales, auditores, liquidadores, ni los cargos concursales,
judiciales, provisionales o suplentes. Solo personas físicas, y como mucho 2 por empresa.
"""

import re

from radar.fuentes.librebor import EmpresaBorme
from radar.nombres import nombre_borme, sin_tildes
from radar.zonas import nombre_provincia

MAX_PERSONAS_BORME = 2
_NO_CUENTAN = ("conc", "judic", "sup", "liquid", "prov", "honor", "hech", "adjunt", "interin", "vice")
# Formas que publica el BORME (sociedades mercantiles). Una comunidad de bienes, una sociedad civil o una
# cooperativa no están en él: no se gasta una consulta en buscarlas.
_MERCANTIL = re.compile(r"(?:\bS\.?\s*[AL]\.?(?:\s*[ULP]\.?)?(?:\s*N\.?\s*E\.?)?|SOCIEDAD\s+(?:LIMITADA|AN[OÓ]NIMA)"
                        r"(?:\s+(?:UNIPERSONAL|LABORAL|PROFESIONAL|NUEVA\s+EMPRESA))?)\s*$", re.IGNORECASE)
_FORMA_FINAL = {"s", "l", "a", "u", "p", "ne", "n", "e", "sl", "sa", "slu", "sau", "sll", "slp", "slne", "sociedad",
                "limitada", "anonima", "unipersonal", "laboral", "profesional", "nueva", "empresa"}


def cargo_de(rol: str) -> tuple[str, int] | None:
    """("administrador único", orden) para un cargo que decide; None para los demás."""
    r = sin_tildes(rol or "").replace(" ", "")
    if not r or any(x in r for x in _NO_CUENTAN):
        return None
    if r.startswith("adm"):
        if "unic" in r:
            return "administrador único", 0
        if "gerente" in r:
            return "administrador gerente", 1
        if "sol" in r:
            return "administrador solidario", 2
        if "man" in r or "conj" in r:
            return "administrador mancomunado", 3
        return "administrador", 4
    if r.startswith(("cons.del", "con.del", "consdel", "consejerodelegado", "consejeradelegada")):
        return "consejero delegado", 1
    if r.startswith(("socio", "soc.")) and "unic" in r:
        return "socio único", 1
    if r.startswith(("presid", "pres.")):
        return "presidente", 5
    if r.startswith(("gerente", "dir.gerente", "directorgerente")):
        return "gerente", 6
    return None


def candidatos_borme(empresa: EmpresaBorme) -> list[dict]:
    """Personas que dirigen la sociedad, de más a menos prioridad: {nombre, cargo, detalle}."""
    elegidas: dict[str, tuple] = {}
    for c in empresa.cargos:
        if str(c.get("type") or "Person").lower() != "person":
            continue  # un administrador que es otra sociedad no es una persona a quien escribir
        cargo = cargo_de(str(c.get("role") or ""))
        nombre = nombre_borme(str(c.get("name_person") or ""), c.get("slug_person")) if cargo else None
        if nombre is None:
            continue
        actual = elegidas.get(nombre.clave)
        if actual is None or cargo[1] < actual[1]:
            elegidas[nombre.clave] = (nombre, cargo[1], cargo[0], str(c.get("role") or ""), c.get("date_from"))
    salida = []
    for nombre, _orden, cargo, rol, desde in sorted(elegidas.values(), key=lambda x: x[1])[:MAX_PERSONAS_BORME]:
        detalle = f"«{rol}» en el BORME" + (f" desde {desde}" if desde else "") + f", {empresa.nombre}"
        salida.append({"nombre": nombre, "cargo": cargo, "detalle": detalle})
    return salida


def es_mercantil(razon_social: str) -> bool:
    return _MERCANTIL.search(razon_social.strip().rstrip(".;, ")) is not None


def clave_razon(texto: str) -> str:
    """"Clínica Dental Sonrisa, S.L.U." → "clinica dental sonrisa": para comparar nombres de sociedad."""
    palabras = re.sub(r"[^a-z0-9ñ]+", " ", sin_tildes(texto)).split()
    while palabras and palabras[-1] in _FORMA_FINAL:
        palabras.pop()
    return " ".join(palabras)


def elegir_empresa(resultados: list[dict], razon_social: str, provincia: str | None) -> tuple[str | None, str]:
    """(slug, motivo): la única empresa con el mismo nombre (y la misma provincia, si hay varias)."""
    clave = clave_razon(razon_social)
    iguales = [r for r in resultados if clave and clave_razon(str(r.get("name") or "")) == clave]
    activas = [r for r in iguales if r.get("status") in (None, "active")] or iguales
    if len(activas) > 1 and provincia:
        activas = [r for r in activas if nombre_provincia(str(r.get("province") or "")) == provincia]
    if len(activas) == 1:
        return str(activas[0]["slug"]), "encontrada por la razón social"
    if not activas:
        return None, "ninguna sociedad del BORME con esa razón social"
    return None, f"{len(activas)} sociedades con esa razón social: no se elige ninguna"
