"""Enlaza calidad de datos y cortes de métricas en el Workspace (idempotente)."""

import frappe

SHORTCUTS = (
	{
		"label": "Calidad de datos",
		"type": "Page",
		"link_to": "calidad-ia",
		"icon": "shield",
	},
	{
		"label": "Cortes de métricas",
		"type": "DocType",
		"link_to": "IA Corte Metrica",
		"icon": "clock",
	},
)


def execute():
	try:
		frappe.reload_doc("molduplastic_ia", "page", "calidad-ia")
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
