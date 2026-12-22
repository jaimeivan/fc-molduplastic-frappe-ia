import frappe
from frappe import _
from frappe.model.document import Document


class IACorteDimensionConfig(Document):
	def validate(self):
		from fc_molduplastic_frappe_ia.molduplastic_ia import calidad_datos

		if self.dimension not in calidad_datos.DIMENSIONES_CORTE:
			frappe.throw(_("La dimensión seleccionada no está permitida para cortes."))
		if self.frecuencia not in ("Cierre", "Seguimiento", "Ambos"):
			frappe.throw(_("Frecuencia no válida. Usa Cierre, Seguimiento o Ambos."))
		self.activo = 1 if self.activo else 0
		self.incluir_todos = 1 if self.incluir_todos else 0
		self.incluir_resto = 1 if self.incluir_resto else 0
		try:
			self.top_n = int(self.top_n or 0)
		except (TypeError, ValueError):
			self.top_n = 0
		if self.top_n < 0:
			frappe.throw(_("Top N no puede ser negativo."))
		try:
			self.min_piezas = int(self.min_piezas or 0)
		except (TypeError, ValueError):
			self.min_piezas = 0
		if self.min_piezas < 0:
			frappe.throw(_("El mínimo de piezas no puede ser negativo."))
		self.metricas = calidad_datos.normalizar_metricas_config(self.metricas)
