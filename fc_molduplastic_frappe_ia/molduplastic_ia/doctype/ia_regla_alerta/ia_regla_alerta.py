import frappe
from frappe import _
from frappe.model.document import Document

from fc_molduplastic_frappe_ia.molduplastic_ia import alertas, metas


class IAReglaAlerta(Document):
	def validate(self):
		if not (self.etiqueta or "").strip():
			frappe.throw(_("La regla necesita un nombre."))
		tipo = alertas.tipo_canonico(self.tipo_regla)
		if not tipo:
			frappe.throw(_("Tipo de regla no válido."))
		if self.severidad not in alertas.SEVERIDADES:
			self.severidad = "Media"
		if not self.periodo_alerta:
			self.periodo_alerta = "Mes actual"
		if self.periodo_alerta not in alertas.PERIODOS_REGLA:
			frappe.throw(_("Periodo de la regla no válido."))
		try:
			self.umbral = max(0.0, float(self.umbral or 0))
		except (TypeError, ValueError):
			frappe.throw(_("El umbral debe ser un número."))
		if not self.umbral:
			self.umbral = 0.0
		if self.dimension:
			dimension = metas.limpiar_dimension(self.dimension)
			if not dimension:
				frappe.throw(_("Dimensión no válida: {0}.").format(self.dimension))
			self.dimension = dimension
		else:
			self.dimension = None
		self.valor = metas.valores_mencionados(self.valor)
		if self.valor and not self.dimension:
			frappe.throw(_("Indica la dimensión del valor que filtra la regla."))
		if self.dimension == "region" and not self.valor and tipo == "caida_efectividad":
			# Región sin valor concreto es solo alcance global de la regla:
			# se conserva para que el administrador lo corrija si quería acotar.
			pass
		if self.aseguradora and not frappe.db.exists("Aseguradora", self.aseguradora):
			frappe.throw(_("La aseguradora seleccionada no existe."))
		if self.metrica:
			metric = frappe.db.get_value(
				"IA Metrica", self.metrica, ["estado", "clave"], as_dict=True
			)
			if not metric:
				frappe.throw(_("La métrica seleccionada no existe."))
			if metric.get("estado") != "Validado":
				frappe.throw(_("La métrica de la regla debe estar Validada."))
		if self.meta_objetivo and not frappe.db.exists("IA Meta", self.meta_objetivo):
			frappe.throw(_("La meta seleccionada no existe."))
		if self.presupuesto and not frappe.db.exists("IA Presupuesto", self.presupuesto):
			frappe.throw(_("El presupuesto seleccionado no existe."))
		if self.indicador and not frappe.db.exists("IA Indicador", self.indicador):
			frappe.throw(_("El indicador seleccionado no existe."))
		if self.conversacion and not frappe.db.exists("IA Conversacion", self.conversacion):
			frappe.throw(_("La conversación seleccionada no existe."))
		if tipo == "kpi_bajo_meta":
			if not self.meta_objetivo and not self.metrica:
				frappe.throw(_("La regla KPI bajo meta necesita una Meta o una Métrica."))
			if self.metrica and not self.meta_objetivo:
				meta_por_defecto = frappe.db.get_value(
					"IA Metrica", self.metrica, "meta_por_defecto"
				)
				if meta_por_defecto in (None, ""):
					frappe.throw(
						_(
							"La métrica no tiene meta por defecto; enlaza una Meta o define "
							"la meta por defecto en la métrica."
						)
					)
		if not self.activa:
			self.activa = 0
		else:
			self.activa = 1
