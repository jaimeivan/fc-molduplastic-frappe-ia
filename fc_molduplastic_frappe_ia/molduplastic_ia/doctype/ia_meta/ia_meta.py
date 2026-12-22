import datetime

import frappe
from frappe import _
from frappe.model.document import Document

from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_metas, metas


class IAMeta(Document):
	def validate(self):
		metric = frappe.db.get_value(
			"IA Metrica", self.metrica, ["clave", "etiqueta"], as_dict=True
		)
		if not metric:
			frappe.throw(_("La métrica seleccionada no existe."))
		self.metrica_clave = metric.get("clave") or ""
		if not (self.etiqueta or "").strip():
			self.etiqueta = metric.get("etiqueta") or self.metrica_clave
		if self.periodo not in metas.PERIODOS:
			frappe.throw(_("Periodo no válido."))
		hoy = datetime.date.today()
		try:
			self.anio = int(self.anio) if self.anio else hoy.year
			self.periodo_numero = int(self.periodo_numero or 0)
		except (TypeError, ValueError):
			frappe.throw(_("Año y número de periodo deben ser enteros."))
		if self.periodo == "Personalizado":
			desde = metas._fecha(self.desde)
			hasta = metas._fecha(self.hasta)
			if not desde or not hasta:
				frappe.throw(_("Indica Desde y Hasta para el periodo Personalizado."))
			if hasta < desde:
				frappe.throw(_("Hasta no puede ser anterior a Desde."))
			self.anio = desde.year
			self.periodo_numero = 0
		elif self.periodo == "Año":
			self.periodo_numero = 0
			self.desde = None
			self.hasta = None
		elif self.periodo == "Trimestre":
			if self.periodo_numero not in (1, 2, 3, 4):
				self.periodo_numero = (hoy.month - 1) // 3 + 1
			self.desde = None
			self.hasta = None
		else:
			if self.periodo_numero not in range(1, 13):
				self.periodo_numero = hoy.month
			self.desde = None
			self.hasta = None
		if self.meta_valor is None:
			frappe.throw(_("Indica el valor de la meta."))
		try:
			self.tolerancia = max(0.0, float(self.tolerancia or 0))
		except (TypeError, ValueError):
			frappe.throw(_("La tolerancia debe ser un número."))
		if not self.estado:
			self.estado = "Activa"
		for fila in self.alcance or []:
			dimension = metas.limpiar_dimension(fila.dimension)
			if not dimension:
				frappe.throw(
					_("Dimensión no válida en el alcance: {0}.").format(fila.dimension)
				)
			fila.dimension = dimension
			fila.valor = metas.valores_mencionados(fila.valor)
		self._validar_duplicado()
		self._validar_metrica_gobernada()

	def _validar_metrica_gobernada(self):
		metric = frappe.db.get_value(
			"IA Metrica", self.metrica, ["tipo"], as_dict=True
		)
		if not metric:
			return
		# Las metas aplican a cualquier medida base o fórmula gobernada; la
		# definición de la métrica es la que pasa por la validación de `IA Metrica`.

	def _validar_duplicado(self):
		if self.estado != "Activa":
			return
		clave = metas.clave_unica_meta(self._a_dict())
		filtros = {
			"estado": "Activa",
			"metrica_clave": self.metrica_clave,
		}
		if self.name:
			filtros["name"] = ["!=", self.name]
		for otra in frappe.get_all(
			"IA Meta",
			filters=filtros,
			fields=[
				"name", "metrica", "metrica_clave", "periodo", "anio",
				"periodo_numero", "desde", "hasta",
			],
		):
			otra["alcance"] = frappe.get_all(
				"IA Meta Alcance",
				filters={"parent": otra["name"]},
				fields=["dimension", "valor"],
			)
			if metas.clave_unica_meta(otra) == clave:
				frappe.throw(
					_("Ya existe una meta activa para esa métrica, período y alcance.")
				)

	def _a_dict(self):
		return {
			"metrica": self.metrica,
			"metrica_clave": self.metrica_clave,
			"periodo": self.periodo,
			"anio": self.anio,
			"periodo_numero": self.periodo_numero,
			"desde": self.desde,
			"hasta": self.hasta,
			"alcance": [
				{"dimension": fila.dimension, "valor": fila.valor}
				for fila in (self.alcance or [])
			],
		}

	def on_update(self):
		catalogo_metas.limpiar_cache()

	def on_trash(self):
		catalogo_metas.limpiar_cache()
