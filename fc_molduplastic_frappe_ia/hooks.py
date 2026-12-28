app_name = "fc_molduplastic_frappe_ia"
app_title = "Molduplastic IA"
app_publisher = "Futurecasting"
app_description = "Aplicación de frappe para Molduplastic para integrar funcionalidades relacionadas con IA"
app_email = "jaime@futurecasting.io"
app_license = "mit"

# Apps
# ------------------

# El asistente consulta Pieza, Recoleccion, Taller y los catálogos (Aseguradora,
# Marcas, Estatus, Taller-Plazas, Recolector-Talleres, Catalogo Datos), que
# define la app hermana. Sin ella el site queda instalado pero sin datos.
required_apps = ["fc_molduplastic_frappe_app"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "fc_molduplastic_frappe_ia",
# 		"logo": "/assets/fc_molduplastic_frappe_ia/logo.png",
# 		"title": "Molduplastic IA",
# 		"route": "/fc_molduplastic_frappe_ia",
# 		"has_permission": "fc_molduplastic_frappe_ia.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/fc_molduplastic_frappe_ia/css/fc_molduplastic_frappe_ia.css"
# app_include_js = "/assets/fc_molduplastic_frappe_ia/js/fc_molduplastic_frappe_ia.js"

# include js, css files in header of web template
# web_include_css = "/assets/fc_molduplastic_frappe_ia/css/fc_molduplastic_frappe_ia.css"
# web_include_js = "/assets/fc_molduplastic_frappe_ia/js/fc_molduplastic_frappe_ia.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "fc_molduplastic_frappe_ia/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "fc_molduplastic_frappe_ia/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "fc_molduplastic_frappe_ia.utils.jinja_methods",
# 	"filters": "fc_molduplastic_frappe_ia.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "fc_molduplastic_frappe_ia.install.before_install"
# after_install = "fc_molduplastic_frappe_ia.install.after_install"

# Integridad de los DocTypes de la app hermana (2026-11-27). `remove_orphan_doctypes`
# borra Pieza/Carga Archivo al final del migrate si su controlador no importa
# (faltan thefuzz/unidecode en el env). El before_migrate corta antes del borrado;
# el after_migrate corre después y restaura los que ya se habían perdido.
before_migrate = [
	"fc_molduplastic_frappe_ia.molduplastic_ia.instalacion.verificar_dependencias_entorno",
	"fc_molduplastic_frappe_ia.molduplastic_ia.instalacion.verificar_dependencias_hermana",
]
after_migrate = [
	"fc_molduplastic_frappe_ia.molduplastic_ia.instalacion.restaurar_doctypes_hermana"
]

# Uninstallation
# ------------

# before_uninstall = "fc_molduplastic_frappe_ia.uninstall.before_uninstall"
# after_uninstall = "fc_molduplastic_frappe_ia.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "fc_molduplastic_frappe_ia.utils.before_app_install"
# after_app_install = "fc_molduplastic_frappe_ia.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "fc_molduplastic_frappe_ia.utils.before_app_uninstall"
# after_app_uninstall = "fc_molduplastic_frappe_ia.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "fc_molduplastic_frappe_ia.notifications.get_notification_config"

# Permissions
# -----------
# Lectura de documento único (las query conditions solo filtran listados).
has_permission = {
	"Pieza": "fc_molduplastic_frappe_ia.molduplastic_ia.permissions.has_permission_pieza",
	"Recoleccion": "fc_molduplastic_frappe_ia.molduplastic_ia.permissions.has_permission_recoleccion",
	"Taller": "fc_molduplastic_frappe_ia.molduplastic_ia.permissions.has_permission_taller",
}

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Aislamiento por tenant (Aseguradora): el executor de IA y el Desk filtran
# por las mismas condiciones. Fuente de verdad: User Permissions.
permission_query_conditions = {
	"Pieza": "fc_molduplastic_frappe_ia.molduplastic_ia.permissions.condicion_pieza",
	"Recoleccion": "fc_molduplastic_frappe_ia.molduplastic_ia.permissions.condicion_recoleccion",
	"Taller": "fc_molduplastic_frappe_ia.molduplastic_ia.permissions.condicion_taller",
	"IA Conversacion": "fc_molduplastic_frappe_ia.molduplastic_ia.permissions.condicion_conversacion",
	"IA Reporte": "fc_molduplastic_frappe_ia.molduplastic_ia.permissions.condicion_reporte",
}

# (Sin doc_events de tenant: el tenant de Taller se deriva en vivo desde Pieza,
# no hay tabla de mapeo que mantener.)
# Punto 5: cualquier cambio en las tablas que consulta el asistente invalida la
# caché semántica y los agregados materializados. La sincronización masiva no
# pasa por doc_events y bumpa la época explícitamente al terminar.
doc_events = {
	"Pieza": {
		"validate": "fc_molduplastic_frappe_ia.molduplastic_ia.catalogos.validar_catalogo_documento",
		"on_update": "fc_molduplastic_frappe_ia.molduplastic_ia.agregados.invalidar_por_documento",
		"on_trash": "fc_molduplastic_frappe_ia.molduplastic_ia.agregados.invalidar_por_documento",
	},
	"Recoleccion": {
		"on_update": "fc_molduplastic_frappe_ia.molduplastic_ia.agregados.invalidar_por_documento",
		"on_trash": "fc_molduplastic_frappe_ia.molduplastic_ia.agregados.invalidar_por_documento",
	},
	"Taller": {
		"validate": "fc_molduplastic_frappe_ia.molduplastic_ia.catalogos.validar_catalogo_documento",
		"on_update": "fc_molduplastic_frappe_ia.molduplastic_ia.agregados.invalidar_por_documento",
		"on_trash": "fc_molduplastic_frappe_ia.molduplastic_ia.agregados.invalidar_por_documento",
	},
	"Taller-Plazas": {
		"validate": "fc_molduplastic_frappe_ia.molduplastic_ia.catalogos.validar_catalogo_documento",
	},
	"Marcas": {
		"validate": "fc_molduplastic_frappe_ia.molduplastic_ia.catalogos.validar_catalogo_documento",
	},
	"Catalogo Datos": {
		"validate": "fc_molduplastic_frappe_ia.molduplastic_ia.catalogos.validar_catalogo_documento",
	},
}

# Scheduled Tasks
# ---------------

# Alertas proactivas y digest (dueño, punto 3): evaluación diaria; el digest
# diario o semanal solo se envía cuando coincide con `alertas_frecuencia`.
scheduler_events = {
	"daily": [
		"fc_molduplastic_frappe_ia.molduplastic_ia.motor_alertas.tarea_diaria",
		# Días 1 y 16: cierres del mes anterior + seguimiento quincenal del mes
		# en curso para las 12 métricas de `calidad_datos.METRICAS_CORTE`.
		"fc_molduplastic_frappe_ia.molduplastic_ia.calidad_datos.tarea_cortes_quincenales",
		# Punto 5: limpia agregados materializados de épocas viejas/expirados.
		"fc_molduplastic_frappe_ia.molduplastic_ia.agregados.tarea_mantenimiento",
		# Observabilidad técnica: eventos del día y aviso solo si hay algo anómalo.
		"fc_molduplastic_frappe_ia.molduplastic_ia.observabilidad.tarea_observabilidad_diaria",
	],
	"weekly": [
		"fc_molduplastic_frappe_ia.molduplastic_ia.motor_alertas.tarea_semanal",
		# Punto 5: evaluación continua del set dorado contra la corrida anterior.
		"fc_molduplastic_frappe_ia.molduplastic_ia.evaluacion_continua.tarea_evaluacion_continua",
		"fc_molduplastic_frappe_ia.molduplastic_ia.observabilidad.tarea_observabilidad_semanal",
	],
}

# Testing
# -------

# before_tests = "fc_molduplastic_frappe_ia.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "fc_molduplastic_frappe_ia.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "fc_molduplastic_frappe_ia.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["fc_molduplastic_frappe_ia.utils.before_request"]
# after_request = ["fc_molduplastic_frappe_ia.utils.after_request"]

# Job Events
# ----------
# before_job = ["fc_molduplastic_frappe_ia.utils.before_job"]
# after_job = ["fc_molduplastic_frappe_ia.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"fc_molduplastic_frappe_ia.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

