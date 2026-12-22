import frappe
from frappe import _
from frappe.model.document import Document

from fc_molduplastic_frappe_ia.molduplastic_ia import alertas


class IAAlerta(Document):
	def validate(self):
		if not (self.titulo or "").strip():
			frappe.throw(_("La alerta necesita un título."))
		if self.estado not in ("Abierta", "Reconocida", "Cerrada"):
			self.estado = "Abierta"
		if self.severidad not in alertas.SEVERIDADES:
			self.severidad = "Media"
		if not self.veces:
			self.veces = 1
		if not self.fecha_hora:
			self.fecha_hora = frappe.utils.now_datetime()
		if not self.ultima_vez:
			self.ultima_vez = self.fecha_hora
		if self.estado == "Cerrada" and not self.cerrada_en:
			self.cerrada_en = frappe.utils.now_datetime()
		if self.estado in ("Abierta", "Reconocida"):
			self.cerrada_en = None
