"""Validación y auditoría de valores genéricos en catálogos del negocio.

Los catálogos reales contienen valores sucios que coinciden con palabras del
habla normal (`Pieza.tipo = TODAS`, `Taller-Plazas.name = VER`, etc.). El
asistente ya los excluye al interpretar preguntas; aquí se:

- auditan para que un administrador sepa qué valores existen;
- bloquean al capturar un documento nuevo o al cambiar el campo a un valor
  genérico (se permite el valor existente sin cambios y el entrecomillado
  explícito).
"""

import json

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas

# DocType -> campos que son nombre/valor de catálogo y pueden coincidir con
# palabras comunes. Solo se revisa el campo cuando el documento es nuevo o el
# valor cambió; los datos históricos sucios no rompen su edición.
CAMPOS_CATALOGO = {
	"Pieza": ("tipo",),
	"Taller-Plazas": ("name",),
	"Marcas": ("name",),
	"Taller": ("name", "nombre"),
	"Catalogo Datos": ("name", "descripcion"),
}


def es_generico_sin_comillas(valor):
	"""True si el valor es una palabra genérica sin comillas explícitas."""
	texto = str(valor or "").strip()
	if not texto:
		return False
	if len(texto) >= 2 and texto[0] == texto[-1] and texto[0] in ('"', "'"):
		return False
	return _reglas.norm_mayus(texto) in _reglas.palabras_genericas_valor()


def valores_genericos(valores):
	"""Lista ordenada de valores de una colección que son genéricos."""
	return sorted({
		str(v) for v in (valores or [])
		if es_generico_sin_comillas(v)
	})


def validar_valor_catalogo(campo, valor, anterior=None, es_nuevo=False):
	"""Lanza si se intenta guardar un valor genérico nuevo/cambiado."""
	if not valor or not isinstance(valor, str):
		return
	if not es_nuevo and anterior is not None:
		if _reglas.norm_mayus(str(anterior)) == _reglas.norm_mayus(valor):
			return
	if not es_generico_sin_comillas(valor):
		return
	frappe.throw(
		f"El valor «{valor}» en {campo} es una palabra genérica y no se permite "
		"como valor nuevo de catálogo. Si es un valor real, escríbelo entre "
		"comillas o usa un nombre que no coincida con el habla común.",
		title="Valor de catálogo inválido",
	)


def validar_catalogo_documento(doc, method=None):
	"""Hook validate para DocTypes de catálogo."""
	campos = CAMPOS_CATALOGO.get(getattr(doc, "doctype", ""))
	if not campos:
		return
	es_nuevo = getattr(doc, "is_new", False)
	if callable(es_nuevo):
		es_nuevo = es_nuevo()
	else:
		es_nuevo = bool(es_nuevo)
	for campo in campos:
		valor = doc.get(campo)
		if not valor:
			continue
		anterior = None
		if not es_nuevo:
			try:
				anterior = doc.get_db_value(campo)
			except Exception:
				anterior = None
		validar_valor_catalogo(campo, valor, anterior=anterior, es_nuevo=es_nuevo)


def auditar_catalogos():
	"""Valores genéricos presentes hoy en los catálogos (solo lectura).

	Devuelve un dict por fuente con la lista de valores detectados. Sirve para
	revisión del administrador o desde `bench execute`.
	"""
	fuentes = {}
	try:
		from fc_molduplastic_frappe_ia.molduplastic_ia import api as _api

		catalogos = _api._catalogos_de_valores()
		fuentes["Pieza.tipo"] = valores_genericos(catalogos.get("tipo") or [])
		fuentes["Marcas.name"] = valores_genericos(catalogos.get("marca") or [])
		fuentes["Taller.nombre"] = valores_genericos(catalogos.get("taller_asignado") or [])
		fuentes["Taller-Plazas.name"] = valores_genericos(catalogos.get("id_plaza") or [])
	except Exception:
		pass
	# También revisa tablas directamente si el caché falló o falta una fuente.
	for clave, doctype, campo in (
		("Marcas.name", "Marcas", "name"),
		("Taller.nombre", "Taller", "nombre"),
		("Taller-Plazas.name", "Taller-Plazas", "name"),
		("Catalogo Datos.descripcion", "Catalogo Datos", "descripcion"),
	):
		if clave in fuentes:
			continue
		try:
			valores = [
				f.get(campo)
				for f in frappe.get_all(
					doctype, fields=[campo], limit_page_length=0
				)
			]
		except Exception:
			valores = []
		if valores:
			fuentes[clave] = valores_genericos(valores)
	fuentes["total"] = sum(len(v) for k, v in fuentes.items() if k != "total")
	return fuentes


def reporte_auditoria():
	"""Texto corto con los valores genéricos detectados."""
	datos = auditar_catalogos()
	return json.dumps(datos, ensure_ascii=False, indent=2)


@frappe.whitelist()
def auditar_catalogos_genericos():
	"""Endpoint de solo lectura para administradores."""
	if frappe.session.user == "Guest" or "System Manager" not in frappe.get_roles():
		frappe.throw("Solo el administrador puede auditar los catálogos.", frappe.PermissionError)
	return auditar_catalogos()
