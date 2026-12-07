"""Lista blanca de DocTypes consultables por el asistente IA.

Se construye por introspección del DocType real (frappe.get_meta) y se
restringe a fieldtypes seguros. Resultado cacheado en Redis vía frappe.cache().
"""

import frappe

# DocTypes que el LLM puede ver y consultar. Cualquier otro se rechaza.
DOCTYPES_PERMITIDOS = ("Pieza", "Recoleccion", "Taller")

# Columnas derivadas que el LLM puede agrupar como si fueran campos. La
# expresión SQL la construye el código (ver regiones.py), nunca el LLM.
VIRTUALES = {
	"Pieza": {
		"region_pais": {
			"label": "Región del país",
			"fieldtype": "Virtual",
			"origen": "estadolocalidad",
		},
		# El país de origen no está en Pieza: lo trae la marca (Marcas.cat_origen
		# → Catalogo Datos.descripcion). Se resuelve con una subconsulta sobre
		# UPPER(marca) porque Pieza guarda "Nissan" y el maestro "NISSAN".
		"pais_origen": {
			"label": "País de origen",
			"fieldtype": "Virtual",
			"origen": "marca",
		},
		# Mes de ingreso (YYYY-MM), para series y crecimiento.
		"mes": {
			"label": "Mes de ingreso",
			"fieldtype": "Virtual",
			"origen": "fecha_hora_carga",
		},
		# Semana del mes de ingreso ("YYYY-MM-Sn"): días 1-7, 8-14, 15-21,
		# 22-28 y el resto. Ordenable y rotulada en api._semanas_legibles.
		"semana": {
			"label": "Semana del mes",
			"fieldtype": "Virtual",
			"origen": "fecha_hora_carga",
		}
	},
	"Recoleccion": {
		# El estado es del taller asignado (Recoleccion no lo guarda): se
		# resuelve con una subconsulta sobre Taller.estado.
		"estado": {
			"label": "Estado del taller",
			"fieldtype": "Virtual",
			"origen": "id_taller",
		},
		# La plaza sale de Recolector-Talleres (id_taller_plaza), por el par
		# taller + recolector y con respaldo solo por taller.
		"plaza": {
			"label": "Plaza",
			"fieldtype": "Virtual",
			"origen": "id_taller",
		},
		# La región es la de la plaza (mapa PLAZAS_POR_REGION).
		"region": {
			"label": "Región de la plaza",
			"fieldtype": "Virtual",
			"origen": "plaza",
		},
	},
}

# Fieldtypes que nunca salen al LLM ni entran en specs (adjuntos, tablas, HTML...).
FIELDTYPES_PROHIBIDOS = {
	"Attach",
	"Attach Image",
	"Table",
	"Table MultiSelect",
	"HTML",
	"HTML Editor",
	"Image",
	"Signature",
	"Barcode",
	"Geolocation",
	"Password",
}

# Fieldtypes numéricos aptos para agregaciones sum/avg/min/max.
FIELDTYPES_NUMERICOS = {"Int", "Float", "Currency", "Percent"}

# Campos que el modelo no debe ver: el período de Pieza es `fecha_hora_carga`
# desde el 2026-11-17 y `fechaingreso` está deprecado (el ejecutor lo reescribe
# para que los specs guardados sigan funcionando). El recolector ya no se
# muestra en ninguna respuesta (dueño, 2026-12-03), así que tampoco se expone al
# modelo ni se permite filtrar/agrupar por él.
CAMPOS_OCULTOS = {
	"Pieza": {
		"fechaingreso",
		"recolector",
		"recolector_nombre",
		"id_recolector",
		"id_ruta",
	},
	"Recoleccion": {
		"recolector",
		"id_recolector",
	},
}

CACHE_KEY = "molduplastic_ia:whitelist:v6"
CACHE_TTL = 24 * 60 * 60


def get_whitelist():
	"""Devuelve {doctype: {fields: {fieldname: {label, fieldtype}}, links: {...}}}."""
	whitelist = frappe.cache().get_value(CACHE_KEY)
	if whitelist:
		return whitelist
	whitelist = _construir_whitelist()
	frappe.cache().set_value(CACHE_KEY, whitelist, expires_in_sec=CACHE_TTL)
	return whitelist


def invalidar_whitelist():
	frappe.cache().delete_value(CACHE_KEY)


def _construir_whitelist():
	whitelist = {}
	for doctype in DOCTYPES_PERMITIDOS:
		meta = frappe.get_meta(doctype)
		fields = {}
		links = {}
		for df in meta.fields:
			if df.fieldtype in FIELDTYPES_PROHIBIDOS:
				continue
			if df.fieldname in CAMPOS_OCULTOS.get(doctype, ()):
				continue
			if df.fieldtype in ("Section Break", "Column Break", "Tab Break", "Button", "Heading"):
				continue
			fields[df.fieldname] = {"label": df.label or df.fieldname, "fieldtype": df.fieldtype}
			if df.fieldtype == "Link" and df.options:
				links[df.fieldname] = df.options
		for campo, meta in VIRTUALES.get(doctype, {}).items():
			fields[campo] = dict(meta, virtual=True)
		whitelist[doctype] = {"fields": fields, "links": links}
	return whitelist


def get_contexto_destilado():
	"""Texto compacto para el system prompt: solo doctypes, campos y relaciones."""
	whitelist = get_whitelist()
	lineas = []
	for doctype, info in whitelist.items():
		campos = ", ".join(
			f"{fn} ({v['fieldtype']})" for fn, v in sorted(info["fields"].items())
		)
		lineas.append(f"- {doctype}: {campos}")
		for campo, destino in sorted(info["links"].items()):
			lineas.append(f"  - {doctype}.{campo} -> {destino}")
	return "\n".join(lineas)
