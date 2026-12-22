import frappe
from frappe import _
from frappe.model.document import Document


class IACorteDimension(Document):
	def validate(self):
		if not self.corte:
			frappe.throw(_("Indica el corte al que pertenece la dimensión."))
		padre = frappe.db.get_value(
			"IA Corte Metrica",
			self.corte,
			["metrica", "metrica_clave", "etiqueta", "aseguradora", "periodo", "desde", "hasta", "tipo_corte", "fecha_corte", "origen"],
			as_dict=True,
		)
		if not padre:
			frappe.throw(_("El corte indicado no existe."))
		if not self.metrica:
			self.metrica = padre.metrica
		if not self.metrica_clave:
			self.metrica_clave = padre.metrica_clave
		if not self.etiqueta:
			self.etiqueta = padre.etiqueta or self.metrica_clave
		if not self.tipo_corte:
			self.tipo_corte = padre.tipo_corte
		if self.tipo_corte not in ("Cierre", "Seguimiento"):
			frappe.throw(_("Tipo de corte no válido. Usa Cierre o Seguimiento."))
		if not self.aseguradora:
			self.aseguradora = padre.aseguradora
		if not self.periodo:
			self.periodo = padre.periodo
		if not self.periodo:
			frappe.throw(_("Indica el período del corte."))
		if not self.desde:
			self.desde = padre.desde
		if not self.hasta:
			self.hasta = padre.hasta
		if not self.fecha_corte:
			self.fecha_corte = padre.fecha_corte or frappe.utils.now_datetime()
		if not self.origen:
			self.origen = padre.origen or "Manual"
		if self.aseguradora and not frappe.db.exists("Aseguradora", self.aseguradora):
			frappe.throw(_("La aseguradora seleccionada no existe."))
		if not frappe.db.exists("IA Metrica", self.metrica):
			frappe.throw(_("La métrica del corte no existe."))
		if self.dimension not in _dimensiones_corte():
			frappe.throw(_("La dimensión seleccionada no está permitida para cortes."))
		if self.valor_dimension is None:
			self.valor_dimension = ""
		if not self.valor_legible:
			self.valor_legible = _valor_legible(self.dimension, self.valor_dimension)
		self.es_otros = 1 if self.es_otros else 0
		self.restatement = 1 if self.restatement else 0
		if self.orden is None:
			self.orden = 0


def _dimensiones_corte():
	from fc_molduplastic_frappe_ia.molduplastic_ia import calidad_datos

	return calidad_datos.DIMENSIONES_CORTE


def _valor_legible(dimension, valor):
	from fc_molduplastic_frappe_ia.molduplastic_ia import calidad_datos

	return calidad_datos.valor_legible_dimension(dimension, valor)
