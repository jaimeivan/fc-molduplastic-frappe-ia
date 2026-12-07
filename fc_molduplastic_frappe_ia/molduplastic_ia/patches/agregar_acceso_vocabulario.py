"""Enlaza el vocabulario aprendido y su cola de revisión en el Workspace.

Idempotente: cada shortcut se agrega solo si no existe.
"""

import frappe

SHORTCUTS = (
	{
		"label": "Preguntas no entendidas",
		"type": "DocType",
		"link_to": "IA Pregunta No Entendida",
		"icon": "help-circle",
	},
	{
		"label": "Vocabulario IA",
		"type": "DocType",
		"link_to": "IA Vocabulario",
		"icon": "book-open",
	},
)


def execute():
	workspace_name = "Administración Molduplastic IA"
	if not frappe.db.exists("Workspace", workspace_name):
		return
	workspace = frappe.get_doc("Workspace", workspace_name)
	agregados = False
	for shortcut in SHORTCUTS:
		if any(
			existente.type == shortcut["type"] and existente.link_to == shortcut["link_to"]
			for existente in workspace.shortcuts
		):
			continue
		workspace.append("shortcuts", shortcut)
		agregados = True
	if agregados:
		workspace.save(ignore_permissions=True)
