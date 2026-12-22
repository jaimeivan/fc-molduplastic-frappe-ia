"""Enlaza evaluación continua y agregados materializados en el Workspace."""

import frappe

SHORTCUTS = (
	{
		"label": "Evaluación continua",
		"type": "Page",
		"link_to": "evaluacion-ia",
		"icon": "check-circle",
	},
	{
		"label": "Corridas de evaluación",
		"type": "DocType",
		"link_to": "IA Evaluacion Corrida",
		"icon": "list",
	},
	{
		"label": "Set de evaluación",
		"type": "DocType",
		"link_to": "IA Evaluacion",
		"icon": "clipboard",
	},
	{
		"label": "Agregados materializados",
		"type": "DocType",
		"link_to": "IA Agregado",
		"icon": "database",
	},
)


def execute():
	try:
		frappe.reload_doc("molduplastic_ia", "page", "evaluacion-ia")
	except Exception:
		pass
	workspace_name = "Administración Molduplastic IA"
	if not frappe.db.exists("Workspace", workspace_name):
		return
	workspace = frappe.get_doc("Workspace", workspace_name)
	agregado = False
	for shortcut in SHORTCUTS:
		if any(
			existente.type == shortcut["type"] and existente.link_to == shortcut["link_to"]
			for existente in workspace.shortcuts
		):
			continue
		workspace.append("shortcuts", shortcut)
		agregado = True
	if agregado:
		workspace.save(ignore_permissions=True)
