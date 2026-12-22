import frappe
from frappe import _
from frappe.model.document import Document


class IAEvaluacionCorrida(Document):
	def validate(self):
		if not self.fecha:
			self.fecha = frappe.utils.now_datetime()
		if self.estado not in ("Completada", "Fallida"):
			self.estado = "Completada"
		if self.origen not in ("Manual", "Programada", "Endpoint"):
			self.origen = "Manual"
