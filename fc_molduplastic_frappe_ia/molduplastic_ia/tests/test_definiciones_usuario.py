"""Dos niveles de definición: técnica (metodología) y simple (usuario)."""

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	ayuda,
	medidas,
	modelo_semantico,
)

JERGA = (
	"estatus",
	"id_estatus",
	"fecha_hora_carga",
	"count",
	"distinct",
	"a1",
	"a2",
	"case",
	"recolectable",
	"preciovale",
	"200-206",
	"100",
	"206",
)


class TestDefinicionesUsuario(FrappeTestCase):
	def test_todas_las_medidas_tienen_definicion_usuario_simple(self):
		self.assertEqual(modelo_semantico.validar_modelo(), [])
		for clave, base in modelo_semantico.MEDIDAS.items():
			with self.subTest(medida=clave):
				usuario = modelo_semantico.definicion_usuario(clave)
				self.assertTrue(usuario, clave)
				self.assertEqual(medidas.definicion_usuario(clave), usuario)
				self.assertEqual(
					modelo_semantico.validar_definicion_usuario(usuario), [], clave
				)
				texto = usuario.lower()
				for termino in JERGA:
					self.assertNotIn(termino, texto, f"{clave}: {termino}")

	def test_definicion_tecnica_se_conserva_para_metodologia(self):
		tecnica = modelo_semantico.definicion_tecnica("no_recolectadas")
		self.assertIn("estatus 200-206", tecnica)
		self.assertEqual(tecnica, modelo_semantico.MEDIDAS["no_recolectadas"]["definicion"])
		self.assertEqual(medidas.definicion_tecnica("efectividad"), "Recolectadas (A1+A2) sobre ingresadas; porcentaje.")

	def test_validar_definicion_usuario_rechaza_jerga_y_vacios(self):
		self.assertTrue(modelo_semantico.validar_definicion_usuario(""))
		self.assertTrue(
			modelo_semantico.validar_definicion_usuario(
				"Piezas con estatus 100 y conteo COUNT DISTINCT en el período."
			)
		)
		self.assertTrue(
			modelo_semantico.validar_definicion_usuario(
				"Piezas del período que el taller recogió. Se muestran aparte. No suman."
			)
		)

	def test_listado_de_medidas_usa_lenguaje_llano(self):
		res = ayuda.responder("que medidas puedo consultar", user="Administrator")
		texto = res["texto"]
		self.assertIn(
			"**No recolectadas**: Piezas que sí se podían recoger, pero que no se recolectaron en el período.",
			texto,
		)
		self.assertIn(
			"**Efectividad**: Porcentaje de piezas recolectadas respecto de las piezas ingresadas.",
			texto,
		)
		for termino in ("estatus", "A1+A2", "COUNT DISTINCT", "200-206", "preciovale"):
			self.assertNotIn(termino.lower(), texto.lower())

	def test_definicion_de_medida_en_chat_es_simple(self):
		res = ayuda.responder("¿Qué es efectividad?", user="Administrator")
		self.assertEqual(res["tipo"], "definicion")
		self.assertIn(
			"Porcentaje de piezas recolectadas respecto de las piezas ingresadas.",
			res["texto"],
		)
		self.assertNotIn("A1+A2", res["texto"])
		self.assertNotIn("inconsistentes recolectadas", res["texto"])

	def test_metodologia_conserva_el_detalle_tecnico(self):
		res = ayuda.responder("¿Cómo se calcula la efectividad?", user="Administrator")
		self.assertEqual(res["clave"], "metodologia_efectividad")
		self.assertIn("recolectadas en periodo + inconsistentes recolectadas", res["texto"])
		self.assertIn("estatus 100", res["texto"])

	def test_dimensiones_tienen_definicion_usuario_simple(self):
		for campo in modelo_semantico.DIMENSIONES_PIEZA:
			with self.subTest(dimension=campo):
				usuario = modelo_semantico.definicion_usuario_dimension(campo)
				self.assertTrue(usuario, campo)
				self.assertEqual(
					modelo_semantico.validar_definicion_usuario(usuario), [], campo
				)
				for termino in JERGA:
					self.assertNotIn(termino, usuario.lower(), f"{campo}: {termino}")

	def test_conceptos_tienen_definicion_usuario_simple(self):
		for clave, datos in modelo_semantico.CONCEPTOS_NEGOCIO.items():
			with self.subTest(concepto=clave):
				self.assertTrue(datos.get("definicion"))
				usuario = modelo_semantico.definicion_usuario_concepto(clave)
				self.assertTrue(usuario, clave)
				self.assertEqual(
					modelo_semantico.validar_definicion_usuario(usuario), [], clave
				)
				for termino in JERGA:
					self.assertNotIn(termino, usuario.lower(), f"{clave}: {termino}")
		for clave in ("plaza", "region", "tipo_pieza"):
			usuario = modelo_semantico.definicion_usuario_concepto(clave)
			self.assertEqual(
				usuario, modelo_semantico.definicion_usuario_dimension(
					modelo_semantico._CONCEPTO_A_DIMENSION[clave]
				)
			)

	def test_definiciones_tecnicas_de_dimensiones_y_conceptos_se_conservan(self):
		self.assertIn("10 Taller", modelo_semantico.definicion_tecnica_dimension("tipo_carga"))
		self.assertIn("10 Taller", modelo_semantico.definicion_tecnica_concepto("cdr"))
		self.assertIn("300 Pendiente", modelo_semantico.definicion_tecnica_concepto("recoleccion"))
		self.assertGreaterEqual(
			len(modelo_semantico.definicion_usuario_dimension("taller_asignado")), 30
		)

	def test_listado_de_dimensiones_usa_lenguaje_llano(self):
		res = ayuda.responder("que dimensiones puedo consultar", user="Administrator")
		self.assertEqual(res["clave"], "capacidades_dimensiones")
		texto = res["texto"]
		self.assertIn(
			"**Taller**: Taller o centro de reparación donde se atienden y recogen las piezas.",
			texto,
		)
		self.assertIn(
			"**Tipo de pieza**: Categoría de la pieza, por ejemplo facia, faro, parrilla o motor.",
			texto,
		)
		for termino in ("estatus 300", "10 corresponde", "MOTOR, FARO", "FACIA"):
			self.assertNotIn(termino, texto)

	def test_definiciones_de_conceptos_en_chat_son_simples(self):
		casos = {
			"¿Qué es CDR?": "Centro de Reparación",
			"¿Qué es una plaza?": "Zona o ciudad",
			"¿Qué es una región?": "Agrupación geográfica",
			"¿Qué es un tipo de pieza?": "Categoría de la pieza",
			"¿Qué es una recolección?": "Proceso por el que un taller recoge",
		}
		for pregunta, esperado in casos.items():
			with self.subTest(pregunta=pregunta):
				res = ayuda.responder(pregunta, user="Administrator")
				self.assertIsNotNone(res, pregunta)
				self.assertEqual(res["tipo"], "definicion")
				self.assertIn(esperado, res["texto"])
				for termino in ("10 Taller", "300 Pendiente", "301", "FACIA"):
					self.assertNotIn(termino, res["texto"])
