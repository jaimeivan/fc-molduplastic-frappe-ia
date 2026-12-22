import datetime

import frappe
from frappe import _
from frappe.model.document import Document

from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_presupuestos, metas, presupuestos


class IAPresupuesto(Document):
	def validate(self):
		metric = frappe.db.get_value(
			"IA Metrica", self.metrica, ["clave", "etiqueta", "estado"], as_dict=True
		)
		if not metric:
			frappe.throw(_("La métrica seleccionada no existe."))
		if metric.get("estado") != "Validado":
			frappe.throw(_("La métrica debe estar Validada para usarse en un presupuesto."))
		self.metrica_clave = metric.get("clave") or ""
		if not (self.etiqueta or "").strip():
			self.etiqueta = metric.get("etiqueta") or self.metrica_clave
		if self.periodo not in presupuestos.PERIODOS:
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
		try:
			self.valor_presupuestado = float(self.valor_presupuestado)
		except (TypeError, ValueError):
			frappe.throw(_("Indica el valor presupuestado."))
		if self.valor_presupuestado <= 0:
			frappe.throw(_("El valor presupuestado debe ser mayor que cero."))
		try:
			self.tolerancia_pct = max(0.0, float(self.tolerancia_pct or 0))
		except (TypeError, ValueError):
			frappe.throw(_("La tolerancia debe ser un número."))
		if self.tolerancia_pct > 100:
			frappe.throw(_("La tolerancia porcentual no puede pasar de 100."))
		if self.aseguradora and not frappe.db.exists("Aseguradora", self.aseguradora):
			frappe.throw(_("La aseguradora seleccionada no existe."))
		if not self.estado:
			self.estado = "Activo"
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
		if self.estado != "Activo":
			return
		clave = presupuestos.clave_presupuesto(self._a_dict())
		for otra in frappe.get_all(
			"IA Presupuesto",
			filters={"estado": "Activo", "metrica_clave": self.metrica_clave},
			fields=[
				"name", "metrica", "metrica_clave", "periodo", "anio",
				"periodo_numero", "desde", "hasta", "aseguradora",
			],
		):
			if self.name and otra["name"] == self.name:
				continue
			otra["alcance"] = frappe.get_all(
				"IA Meta Alcance",
				filters={"parent": otra["name"], "parenttype": "IA Presupuesto"},
				fields=["dimension", "valor"],
			)
			if presupuestos.clave_presupuesto(otra) == clave:
				frappe.throw(
					_("Ya existe un presupuesto activo para esa métrica, período y alcance.")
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
			"aseguradora": self.aseguradora,
			"alcance": [
				{"dimension": fila.dimension, "valor": fila.valor}
				for fila in (self.alcance or [])
			],
		}

	def on_update(self):
		catalogo_presupuestos.limpiar_cache()

	def on_trash(self):
		catalogo_presupuestos.limpiar_cache()
