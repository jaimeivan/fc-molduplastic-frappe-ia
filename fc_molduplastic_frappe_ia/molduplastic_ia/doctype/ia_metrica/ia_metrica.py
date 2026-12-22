import frappe
from frappe import _
from frappe.model.document import Document

from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_metricas, metricas


class IAMetrica(Document):
	def validate(self):
		try:
			normal = catalogo_metricas.validar_documento(self)
		except metricas.MetricaInvalida as e:
			frappe.throw(_(str(e)))
		for campo, valor in normal.items():
			if campo == "dependencias" or hasattr(self, campo):
				setattr(self, campo, valor)
		if self.is_new():
			self.version = 1
			if not self.origen:
				self.origen = "Administrador"
		else:
			anterior = self.get_doc_before_save()
			if anterior and (anterior.expresion or "") != (self.expresion or ""):
				self.version = int(anterior.version or 1) + 1
			elif not self.version:
				self.version = 1
		if not self.estado:
			self.estado = "Borrador"
		if not self.responsable:
			self.responsable = frappe.session.user

	def on_update(self):
		catalogo_metricas.limpiar_cache()

	def on_trash(self):
		catalogo_metricas.limpiar_cache()
