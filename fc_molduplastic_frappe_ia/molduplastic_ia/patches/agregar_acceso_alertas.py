"""Enlaza alertas, reglas y presupuestos en el Workspace (idempotente)."""

import frappe

SHORTCUTS = (
	{
		"label": "Alertas y presupuestos",
		"type": "Page",
		"link_to": "alertas-ia",
		"icon": "bell",
	},
	{
		"label": "Reglas de alerta",
		"type": "DocType",
		"link_to": "IA Regla Alerta",
		"icon": "settings",
	},
	{
		"label": "Alertas",
		"type": "DocType",
		"link_to": "IA Alerta",
		"icon": "alert-triangle",
	},
	{
		"label": "Presupuestos",
		"type": "DocType",
		"link_to": "IA Presupuesto",
		"icon": "wallet",
	},
)


def execute():
	try:
		frappe.reload_doc("molduplastic_ia", "page", "alertas-ia")
	except Exception:
		pass
	workspace_name = "Administración Molduplastic IA"
	if not frappe.db.exists("Workspace", workspace_name):
		return
	workspace = frappe.get_doc("Workspace", workspace_name)
	agregado = False
	for shortcut in SHORTCUTS:
		if any(
			existente.type == shortcut["type"]
			and existente.link_to == shortcut["link_to"]
			for existente in workspace.shortcuts
		):
			continue
		workspace.append("shortcuts", shortcut)
		agregado = True
	if agregado:
		workspace.save(ignore_permissions=True)
