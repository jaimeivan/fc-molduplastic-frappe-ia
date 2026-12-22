"""Enlaza el catálogo de alias de datos en el Workspace de administración."""

import frappe

SHORTCUT = {
	"label": "Alias de valores",
	"type": "DocType",
	"link_to": "IA Alias Dato",
	"icon": "tag",
}


def execute():
	workspace_name = "Administración Molduplastic IA"
	if not frappe.db.exists("Workspace", workspace_name):
		return
	workspace = frappe.get_doc("Workspace", workspace_name)
	if any(
		existente.type == SHORTCUT["type"] and existente.link_to == SHORTCUT["link_to"]
		for existente in workspace.shortcuts
	):
		return
	workspace.append("shortcuts", SHORTCUT)
	workspace.save(ignore_permissions=True)
