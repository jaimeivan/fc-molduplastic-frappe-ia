"""Enlaza el catálogo de causas en el Workspace administrativo (idempotente)."""

import frappe

SHORTCUT = {
	"label": "Causas de negocio",
	"type": "DocType",
	"link_to": "IA Causa",
	"icon": "branch",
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
