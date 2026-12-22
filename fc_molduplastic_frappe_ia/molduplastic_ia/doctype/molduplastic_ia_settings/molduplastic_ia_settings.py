import frappe
from frappe import _
from frappe.model.document import Document

# Tope del presupuesto de tiempo (2026-11-12: el doble, 120 → 240 s). El proxy
# corta a los 240 s: el análisis deja una reserva para la respuesta breve de respaldo.
PRESUPUESTO_MAXIMO_SEG = 240
# Tope de intentos por llamada al modelo (1 = sin reintento).
INTENTOS_MAXIMOS = 5

# Valores que un Single que ya existía no tiene cuando se le agregan campos
# nuevos: `load_from_db` solo carga lo guardado, sin defaults. Durante un
# parche se siembran para que las semillas puedan guardar en cualquier orden
# (en la actualización de staging, el primer parche que guardó el Single lo
# rechazó porque `objetivo_efectividad` estaba en 0).
DEFAULTS_EN_PARCHE = {
	"objetivo_efectividad": 75,
	"presupuesto_analisis_seg": PRESUPUESTO_MAXIMO_SEG,
	"dias_maximos_analisis": 366,
	"min_piezas_porcentaje": 50,
	"umbral_caida_pp": 5,
	"umbral_concentracion_pct": 60,
	"tendencia_periodos": 0,
	"intentos_respuesta": 2,
	"max_turnos_contexto": 3,
	"max_chars_contexto": 400,
	"modo_respuesta": "Breve",
	"modo_sugerencias": "Modelo libre",
	"alertas_frecuencia": "Diario",
	"alertas_frescura_horas": 36,
	"cache_agregados_ttl_seg": 600,
	"materializacion_ttl_seg": 3600,
	"evaluacion_universo": "TODAS",
	"evaluacion_min_exactitud": 90,
	"evaluacion_min_ok": 90,
	"agente_max_pasos": 6,
	"agente_max_consultas": 3,
	"agente_presupuesto_seg": 120,
	"agente_max_tokens": 16000,
}
# Estos Check sin valor guardado se leen como apagados; el default es encendido.
CHECKS_EN_PARCHE = (
	"comparar_ano_anterior", "verificacion_cifras", "preguntas_sugeridas_activas",
	"alertas_activas", "alertas_crear_conversacion",
	"cache_agregados_activa", "materializacion_activa", "evaluacion_activa",
)
# Checks cuyo default es apagado: durante un parche se dejan en 0 si no existen.
CHECKS_APAGADOS_EN_PARCHE = ("alertas_enviar_correo", "modo_agente")
# Único campo donde 0 es un valor de negocio y no "sin sembrar".
CERO_VALIDO = {"tendencia_periodos"}


class MolduplasticIASettings(Document):
	def before_validate(self):
		"""Rellena lo que falte mientras corre un parche de migración.

		El administrador conserva la validación estricta: fuera de un parche, un
		0 en el objetivo sigue siendo un error. Durante `migrate` se usan los
		defaults para que un Single viejo pueda guardarse aunque todavía no hayan
		corrido los parches que siembran cada campo.
		"""
		if not (frappe.flags.in_patch or frappe.flags.in_migrate):
			return
		for campo, valor in DEFAULTS_EN_PARCHE.items():
			actual = self.get(campo)
			if actual in (None, "") or (actual == 0 and campo not in CERO_VALIDO):
				self.set(campo, valor)
		for campo in CHECKS_EN_PARCHE:
			if self.get(campo) is None:
				self.set(campo, 1)
		for campo in CHECKS_APAGADOS_EN_PARCHE:
			if self.get(campo) is None:
				self.set(campo, 0)

	def validate(self):
		self._validar_analisis()
		self._validar_agente()

	def _validar_agente(self):
		"""Límites del bucle de agente (Fase 1): 0/vacío usa el respaldo en código."""
		for campo, etiqueta, minimo, maximo in (
			("agente_max_pasos", _("Los pasos del agente"), 1, 12),
			("agente_max_consultas", _("Las consultas exploratorias del agente"), 1, 10),
			("agente_presupuesto_seg", _("El presupuesto del agente"), 5, PRESUPUESTO_MAXIMO_SEG),
			("agente_max_tokens", _("Los tokens máximos del agente"), 500, 100000),
		):
			valor = self.get(campo)
			if valor in (None, ""):
				continue
			try:
				numero = int(valor)
			except (TypeError, ValueError):
				frappe.throw(_("{0} debe ser un número entre {1} y {2}.").format(etiqueta, minimo, maximo))
			if numero == 0:
				# 0 usa el respaldo en código (mismo criterio que vacío).
				continue
			if not minimo <= numero <= maximo:
				frappe.throw(_("{0} debe estar entre {1} y {2}.").format(etiqueta, minimo, maximo))

	def _validar_analisis(self):
		from fc_molduplastic_frappe_ia.molduplastic_ia.api import intenciones_conocidas

		conocidas = intenciones_conocidas()
		for fila in self.get("modo_excepciones") or []:
			if fila.intencion not in conocidas:
				frappe.throw(
					_("Intención desconocida en excepciones: {0}. Válidas: {1}").format(
						fila.intencion, ", ".join(sorted(conocidas))
					)
				)
		for fila in self.get("glosario") or []:
			if fila.intencion not in conocidas:
				frappe.throw(_("Intención desconocida en el glosario: {0}").format(fila.intencion))
			if fila.estado == "Validado":
				self._rechazar_validado_sin_contenido(fila)
		objetivo = float(self.objetivo_efectividad or 0)
		if not 0 < objetivo <= 100:
			frappe.throw(_("El objetivo de efectividad debe estar entre 0 y 100."))
		minimo = int(self.min_piezas_porcentaje or 0)
		if minimo < 1:
			frappe.throw(_("El mínimo de piezas para porcentajes debe ser al menos 1."))
		if float(self.umbral_caida_pp or 0) <= 0:
			frappe.throw(_("El umbral de caída debe ser mayor que cero."))
		if not 0 < float(self.umbral_concentracion_pct or 0) <= 100:
			frappe.throw(_("El umbral de concentración debe estar entre 0 y 100."))
		if not 0 <= int(self.tendencia_periodos or 0) <= 6:
			frappe.throw(_("Los períodos de tendencia deben estar entre 0 y 6."))
		dias = int(self.dias_maximos_analisis or 0)
		if not 1 <= dias <= 366:
			frappe.throw(_("Los días máximos para el análisis deben estar entre 1 y 366."))
		modos = {
			"Playbook",
			"Hallazgos + catálogo",
			"Modelo libre",
		}
		if self.modo_sugerencias and self.modo_sugerencias not in modos:
			frappe.throw(
				_("Modo de sugerencias inválido: {0}. Válidos: {1}").format(
					self.modo_sugerencias, ", ".join(sorted(modos))
				)
			)
		presupuesto = int(self.presupuesto_analisis_seg or 0)
		if not 5 <= presupuesto <= PRESUPUESTO_MAXIMO_SEG:
			frappe.throw(
				_("El presupuesto de tiempo debe estar entre 5 y {0} segundos.").format(
					PRESUPUESTO_MAXIMO_SEG
				)
			)
		# Un campo recién agregado llega vacío (0) en el Single ya guardado: eso no
		# es un valor del administrador y el parche lo siembra. Un valor puesto se
		# valida igual.
		intentos = int(self.intentos_respuesta or 0)
		if intentos and not 1 <= intentos <= INTENTOS_MAXIMOS:
			frappe.throw(
				_("Los intentos por llamada al modelo deben estar entre 1 y {0}.").format(
					INTENTOS_MAXIMOS
				)
			)
		if self.alertas_frecuencia not in ("Diario", "Semanal"):
			frappe.throw(_("La frecuencia del digest debe ser Diario o Semanal."))
		frescura = int(self.alertas_frescura_horas or 0)
		if not 1 <= frescura <= 8760:
			frappe.throw(
				_("Las horas máximas de frescura deben estar entre 1 y 8760.")
			)
		if len(str(self.alertas_destinatarios or "")) > 2000:
			frappe.throw(_("La lista de destinatarios es demasiado larga."))
		self._validar_punto5()

	def _validar_punto5(self):
		"""TTL de caché/materialización y umbrales de la evaluación continua."""
		cache_ttl = int(self.cache_agregados_ttl_seg or 0)
		if cache_ttl and not 30 <= cache_ttl <= 604800:
			frappe.throw(_("El TTL de la caché semántica debe estar entre 30 y 604800 segundos."))
		mat_ttl = int(self.materializacion_ttl_seg or 0)
		if mat_ttl and not 60 <= mat_ttl <= 2592000:
			frappe.throw(
				_("El TTL de los agregados materializados debe estar entre 60 y 2592000 segundos.")
			)
		for campo, etiqueta in (
			("evaluacion_min_exactitud", "La exactitud numérica mínima"),
			("evaluacion_min_ok", "La tasa de éxito mínima"),
		):
			valor = self.get(campo)
			if valor not in (None, ""):
				try:
					numero = float(valor)
				except (TypeError, ValueError):
					frappe.throw(_("{0} debe ser un número entre 0 y 100.").format(etiqueta))
				if not 0 <= numero <= 100:
					frappe.throw(_("{0} debe estar entre 0 y 100.").format(etiqueta))
		universo = str(self.evaluacion_universo or "").strip()
		if len(universo) > 140:
			frappe.throw(_("El universo de evaluación es demasiado largo."))

	def _rechazar_validado_sin_contenido(self, fila):
		"""Marcar Validado sin escribir el contenido no es validar (2026-11-17).

		El parche deja "[pendiente de validación del administrador]" en el umbral,
		las causas y la acción. Una fila así en Validado llegaba al chat como si
		fuera una recomendación, porque el modelo copia la acción "tal cual viene".
		Los campos con marcador ya no se inyectan ni generan sugerencias; además se
		rechaza el cambio de estado para que el aviso no se repita. Una fila que ya
		estaba Validada se puede seguir guardando (así se corrige sin quedar
		bloqueado).
		"""
		from fc_molduplastic_frappe_ia.molduplastic_ia.hallazgos import es_pendiente

		pendientes = [
			etiqueta
			for campo, etiqueta in (
				("umbral", _("umbral")),
				("causas", _("causas")),
				("accion", _("acción")),
			)
			if es_pendiente(fila.get(campo))
		]
		if not pendientes:
			return
		previo = frappe.db.get_value("IA Glosario", fila.name, "estado") if fila.name else None
		if previo == "Validado":
			return
		frappe.throw(
			_(
				"La entrada «{0}» no se puede marcar Validado: {1} sigue con el texto "
				"pendiente de validación. Escribe el contenido del negocio o déjala en "
				"Borrador."
			).format(fila.termino, _(" y ").join(pendientes))
		)
