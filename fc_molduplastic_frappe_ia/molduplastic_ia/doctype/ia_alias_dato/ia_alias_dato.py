import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from fc_molduplastic_frappe_ia.molduplastic_ia import alias_valores


class IAAliasDato(Document):
	def validate(self):
		self.campo = (self.campo or "").strip()
		if self.campo not in alias_valores.CAMPOS:
			frappe.throw(_("Elige un campo válido para el alias."))
		self.alias = " ".join((self.alias or "").split())
		if not self.alias:
			frappe.throw(_("Escribe el alias o variante que viene en los datos."))
		self.alias_normalizado = alias_valores.normalizar_alias(self.alias)
		if not self.alias_normalizado:
			frappe.throw(_("El alias no tiene caracteres válidos."))
		canonico = alias_valores.canonico_valido(self.campo, self.valor_canonico)
		if not canonico:
			frappe.throw(
				_(
					"«{0}» no es un valor canónico válido para {1}."
				).format(self.valor_canonico or "", self.campo)
			)
		self.valor_canonico = canonico
		if self.alias_normalizado == alias_valores.normalizar_alias(self.valor_canonico):
			frappe.throw(
				_("El alias «{0}» es igual al valor canónico; no hace falta registrarlo.").format(
					self.alias
				)
			)
		filtros = {
			"campo": self.campo,
			"alias_normalizado": self.alias_normalizado,
		}
		if self.name:
			filtros["name"] = ["!=", self.name]
		if frappe.db.exists("IA Alias Dato", filtros):
			frappe.throw(
				_("Ya existe un alias «{0}» para {1}.").format(self.alias, self.campo)
			)
		self.activo = 1 if self.activo else 0
		if self.estado == "Validado":
			if not self.validado_por:
				self.validado_por = frappe.session.user
			if not self.fecha_validacion:
				self.fecha_validacion = now_datetime()
		else:
			self.validado_por = ""
			self.fecha_validacion = None
		if not self.origen:
			self.origen = "Manual"

	def _invalidar(self):
		alias_valores.limpiar_cache()
		try:
			from fc_molduplastic_frappe_ia.molduplastic_ia import agregados as _agregados

			_agregados.invalidar_cache("alias_dato")
		except Exception:
			pass

	def on_update(self):
		self._invalidar()

	def on_trash(self):
		self._invalidar()
