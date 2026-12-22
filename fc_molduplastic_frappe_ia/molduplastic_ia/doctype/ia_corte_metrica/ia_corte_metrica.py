import frappe
from frappe import _
from frappe.model.document import Document


class IACorteMetrica(Document):
	def validate(self):
		if not self.metrica:
			frappe.throw(_("Indica la métrica del corte."))
		metric = frappe.db.get_value(
			"IA Metrica", self.metrica, ["clave", "etiqueta"], as_dict=True
		)
		if not metric:
			frappe.throw(_("La métrica seleccionada no existe."))
		if not self.metrica_clave:
			self.metrica_clave = metric.get("clave") or ""
		if not self.etiqueta:
			self.etiqueta = metric.get("etiqueta") or self.metrica_clave
		if not self.periodo:
			frappe.throw(_("Indica el período del corte."))
		if self.tipo_corte not in ("Cierre", "Seguimiento"):
			self.tipo_corte = "Cierre"
		if not self.fecha_corte:
			self.fecha_corte = frappe.utils.now_datetime()
		if self.aseguradora and not frappe.db.exists("Aseguradora", self.aseguradora):
			frappe.throw(_("La aseguradora seleccionada no existe."))
		if not self.origen:
			self.origen = "Manual"
