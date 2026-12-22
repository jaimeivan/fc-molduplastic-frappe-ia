import frappe
from frappe.model.document import Document


class IAResumenAlertas(Document):
	def validate(self):
		if not self.fecha_hora:
			self.fecha_hora = frappe.utils.now_datetime()
