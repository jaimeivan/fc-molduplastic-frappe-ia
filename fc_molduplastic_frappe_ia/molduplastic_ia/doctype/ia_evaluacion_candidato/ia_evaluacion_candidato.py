import frappe
from frappe.model.document import Document


class IAEvaluacionCandidato(Document):
	def validate(self):
		self.pregunta = " ".join(str(self.pregunta or "").split())
		if not self.pregunta:
			frappe.throw("El candidato necesita una pregunta.")
		if not self.clave:
			import hashlib

			self.clave = hashlib.md5(
				(self.pregunta + "|" + str(self.tipo_fallo or "")).encode("utf-8")
			).hexdigest()
