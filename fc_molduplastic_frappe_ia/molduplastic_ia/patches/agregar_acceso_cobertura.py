"""Crea la Page de cobertura del análisis y la enlaza en el Workspace.

Idempotente: si la Page ya existe solo actualiza el JSON estándar; si el
shortcut ya está, no lo duplica.
"""

import frappe


def execute():
	frappe.reload_doc("molduplastic_ia", "page", "cobertura-ia")
	workspace_name = "Administración Molduplastic IA"
	if not frappe.db.exists("Workspace", workspace_name):
		return
	workspace = frappe.get_doc("Workspace", workspace_name)
	if any(
		shortcut.type == "Page" and shortcut.link_to == "cobertura-ia"
		for shortcut in workspace.shortcuts
	):
		return
	workspace.append(
		"shortcuts",
		{
			"label": "Cobertura del análisis",
			"type": "Page",
			"link_to": "cobertura-ia",
			"icon": "activity",
		},
	)
	workspace.save(ignore_permissions=True)
