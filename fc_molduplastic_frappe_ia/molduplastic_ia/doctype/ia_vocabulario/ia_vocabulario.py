import frappe
from frappe import _
from frappe.model.document import Document

from fc_molduplastic_frappe_ia.molduplastic_ia import vocabulario


class IAVocabulario(Document):
	def validate(self):
		self.termino = vocabulario.normalizar_termino(self.termino)
		if not self.termino:
			frappe.throw(_("Escribe el término que usa la persona."))
		elegido = vocabulario.normalizar_destino(self.canonico)
		if not elegido:
			frappe.throw(
				_("«{0}» no es un término que el asistente ya entienda. Elige uno de la lista.").format(
					self.canonico
				)
			)
		self.canonico = elegido
		self.activo = 1 if self.activo else 0
		if self.origen == "Código" and self._difiere_del_codigo():
			# Si el administrador cambió una regla de código, deja de ser la
			# copia literal y pasa a contar como vocabulario aprendido.
			self.origen = "Administrador"

	def _difiere_del_codigo(self):
		for termino, canonico in vocabulario.REGLAS:
			if vocabulario.normalizar_termino(termino) == self.termino:
				return vocabulario.normalizar_termino(canonico) != vocabulario.normalizar_termino(
					self.canonico
				)
		return True

	def on_update(self):
		vocabulario.limpiar_cache()

	def on_trash(self):
		vocabulario.limpiar_cache()
