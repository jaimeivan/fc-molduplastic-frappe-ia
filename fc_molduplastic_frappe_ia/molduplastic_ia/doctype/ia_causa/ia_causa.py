import json

import frappe
from frappe import _
from frappe.model.document import Document

from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_causas, causas, metas


class IACausa(Document):
	def validate(self):
		self.clave = causas.normalizar_clave(self.clave)
		if not self.clave or len(self.clave) < 2:
			frappe.throw(_("La clave de la causa no es válida."))
		if not (self.titulo or "").strip():
			frappe.throw(_("La causa necesita un título."))
		if self.regla not in causas.REGLAS:
			frappe.throw(_("La regla de la causa no es válida."))
		if self.categoria not in causas.CATEGORIAS:
			self.categoria = "Otros"
		if self.analisis_tipo not in causas.TIPOS_ANALISIS:
			self.analisis_tipo = "General"
		if self.confianza_maxima not in causas.CONFIANZAS:
			self.confianza_maxima = "Hipotesis"
		if self.estado not in causas.ESTADOS:
			self.estado = "Propuesta"
		self.activo = 1 if self.activo else 0
		try:
			parametros = causas.normalizar_parametros(self.parametros)
		except ValueError as e:
			frappe.throw(_(str(e)))
		self.parametros = json.dumps(parametros, ensure_ascii=False) if parametros else ""
		desde = metas._fecha(self.vigencia_desde)
		hasta = metas._fecha(self.vigencia_hasta)
		if desde and hasta and hasta < desde:
			frappe.throw(_("La vigencia hasta no puede ser anterior a la vigencia desde."))
		if self.aseguradora and not frappe.db.exists("Aseguradora", self.aseguradora):
			frappe.throw(_("La aseguradora seleccionada no existe."))
		if self.responsable and not frappe.db.exists("User", self.responsable):
			frappe.throw(_("El responsable seleccionado no existe."))
		for fila in self.alcance or []:
			dimension = metas.limpiar_dimension(fila.dimension)
			if not dimension:
				frappe.throw(
					_("Dimensión no válida en el alcance: {0}.").format(fila.dimension)
				)
			fila.dimension = dimension
			fila.valor = metas.valores_mencionados(fila.valor)
		self._validar_duplicado()

	def _validar_duplicado(self):
		filtros = {"clave": self.clave}
		if self.name:
			filtros["name"] = ["!=", self.name]
		if frappe.db.exists("IA Causa", filtros):
			frappe.throw(_("Ya existe una causa con esa clave."))

	def on_update(self):
		catalogo_causas.limpiar_cache()

	def on_trash(self):
		catalogo_causas.limpiar_cache()
