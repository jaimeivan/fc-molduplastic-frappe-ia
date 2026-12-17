"""Bitácora de la interpretación con el agente real (experimental, 2026-12-15).

No es una prueba automática de la suite: llama a `api.ask` con
`interpretacion_agente=1`, o sea, con el agente real y el modo experimental
(las familias deterministas de negocio se omiten; los guardas de catálogo,
tenant, validación y SQL del servidor siguen activos).

Máximo 20 preguntas por corrida (el dueño lo fijó para no quemar tokens). No
usa mocks: cada respuesta consume tokens reales y se guarda en IA Mensaje e
IA API Log.

Uso desde el bench:

    cd /home/frappe/frappe-bench
    IA_EVAL_UNIVERSO=Afirme \
      bench --site molduplastic.jarritohost.net execute \
      fc_molduplastic_frappe_ia.molduplastic_ia.evaluacion_interpretacion.ejecutar

Los archivos quedan en `evaluacion/interpretacion_agente/` del repo:
`resultados.csv` (una fila por pregunta, con spec, interpretación, respuesta y
métricas) y `resultados.md` (resumen legible para revisión).
"""

import csv
import json
import os
import time
from pathlib import Path

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import api
from fc_molduplastic_frappe_ia.molduplastic_ia.permissions import lista_aseguradoras

LIMITE_MAXIMO = 20


# El set que pidió el dueño (15) más 5 casos de abreviación, erratas, contexto y
# valor de catálogo. El orden importa para los seguimientos: las preguntas 1-3
# comparten conversación ("los dos datos que solicité"); la 8 sigue a la 7.
PREGUNTAS = (
	{
		"id": 1,
		"categoria": "contexto_base",
		"pregunta": "¿cuántas piezas ingresaron en septiembre?",
	},
	{
		"id": 2,
		"categoria": "contexto_base",
		"pregunta": "muestrame el desgloce por estado",
	},
	{
		"id": 3,
		"categoria": "seguimiento",
		"pregunta": "Muéstrame los dos datos que solicite",
	},
	{
		"id": 4,
		"categoria": "taller",
		"pregunta": "dame la efectividad de GUADALAJARA REMOTO",
	},
	{
		"id": 5,
		"categoria": "efectividad_agencia_plaza",
		"pregunta": "cuales son las 10 agencias con mejor efectividad de entrega en guadalajara",
	},
	{
		"id": 6,
		"categoria": "efectividad_taller_estado",
		"pregunta": (
			"Cuales son los centros de reparacion con mejor rendimiento de "
			"recolección en Ciudad de México?"
		),
	},
	{
		"id": 7,
		"categoria": "efectividad_taller_estado_sinonimo",
		"pregunta": (
			"Cuales son los centros de reparación con mejor eficiencia de "
			"recolección en Ciudad de Mexico?"
		),
	},
	{
		"id": 8,
		"categoria": "seguimiento_dimension",
		"pregunta": "y por taller?",
	},
	{
		"id": 9,
		"categoria": "ranking_siniestros",
		"pregunta": "cuales son los 10 vehiculos con mayor siniestralidad",
	},
	{
		"id": 10,
		"categoria": "ranking_plazas_entrega",
		"pregunta": "cuales son las 5 plazas con menor entrega de piezas",
	},
	{
		"id": 11,
		"categoria": "estatus_plaza",
		"pregunta": "Cuantas piezas tienen como estatus Pago de daños en la plaza de GDL",
	},
	{
		"id": 12,
		"categoria": "parte_anio",
		"pregunta": "cantidad de motores que se cambiaron en el 2026",
	},
	{
		"id": 13,
		"categoria": "taller_recolectadas",
		"pregunta": "cuantas piezas se recolectaron en MISOL AUTOMOTRIZ",
	},
	{
		"id": 14,
		"categoria": "catalogo_taller",
		"pregunta": "en donde se encuentra ubicado el centro de reforma motors automotriz?",
	},
	{
		"id": 15,
		"categoria": "no_entregadas_todas_plazas",
		"pregunta": "Muéstrame las piezas no entregadas de todas las plaza",
	},
	{
		"id": 16,
		"categoria": "no_recolectadas_todas_plazas",
		"pregunta": "Muéstrame las piezas no recolectadas de todas las plazas",
	},
	{
		"id": 17,
		"categoria": "extra_errata_abreviatura",
		"pregunta": "kntas pizas ingresaron en sep?",
	},
	{
		"id": 18,
		"categoria": "extra_abreviatura_plaza",
		"pregunta": "cual es la efectividad de entrega en GDL",
	},
	{
		"id": 19,
		"categoria": "extra_valor_inexistente",
		"pregunta": "piezas no entregadas de la plaza ZZZ",
	},
	{
		"id": 20,
		"categoria": "extra_puntuacion_conjuncion",
		"pregunta": "muestrame piezas por marca i por estado",
	},
)


def _universo():
	"""Universo de la corrida: IA_EVAL_UNIVERSO o el primero configurado."""
	deseado = (os.environ.get("IA_EVAL_UNIVERSO") or "").strip()
	filas = lista_aseguradoras()
	if deseado and deseado.upper() == "TODAS":
		return "TODAS", "Todas las aseguradoras"
	for fila in filas:
		nombre = str(fila.get("nombre") or "")
		if deseado and deseado.lower() in (nombre.lower(), str(fila.get("name")).lower()):
			return fila["name"], nombre
	if not filas:
		frappe.throw("No hay aseguradoras configuradas para la evaluación.")
	fila = filas[0]
	return fila["name"], fila.get("nombre") or fila["name"]


def _resumen_tabla(resultado):
	"""Resumen de la tabla sin volcar todas las filas al CSV."""
	columnas = resultado.get("columnas") or []
	filas = resultado.get("filas") or []
	return {
		"columnas": columnas,
		"filas_mostradas": len(filas),
		"primeras_filas": filas[:3],
	}


def _logs(consulta_id):
	"""Filas del log del turno agrupadas por operación."""
	if not consulta_id:
		return {}
	filas = frappe.get_all(
		"IA API Log",
		filters={"consulta_id": consulta_id},
		fields=[
			"operacion", "estado", "proveedor", "modelo", "es_fallback",
			"motivo_fallback", "tokens_entrada", "tokens_salida", "latencia_ms",
			"latencia_construccion_ms", "latencia_bd_ms", "latencia_total_ms",
			"modo_respuesta", "intencion", "analisis_omitido",
			"consultas_complementarias", "latencia_analisis_ms", "hallazgos",
			"verificacion", "error", "motivo_consulta",
		],
		order_by="creation asc",
	)
	por_operacion = {}
	for fila in filas:
		por_operacion.setdefault(fila["operacion"], []).append(fila)
	return por_operacion


def _metricas(logs):
	"""Tiempos y consumo del turno (spec + explicación + complementarias)."""
	spec = (logs.get("generate_spec") or [{}])[-1]
	explain = (logs.get("explain") or [{}])[-1]
	complementarias = logs.get("complementary") or []
	return {
		"proveedor": explain.get("proveedor") or spec.get("proveedor") or "",
		"modelo": explain.get("modelo") or spec.get("modelo") or "",
		"es_fallback": bool(explain.get("es_fallback") or spec.get("es_fallback")),
		"motivo_fallback": explain.get("motivo_fallback") or spec.get("motivo_fallback") or "",
		"tokens_entrada": int(spec.get("tokens_entrada") or 0)
		+ int(explain.get("tokens_entrada") or 0)
		+ sum(int(c.get("tokens_entrada") or 0) for c in complementarias),
		"tokens_salida": int(spec.get("tokens_salida") or 0)
		+ int(explain.get("tokens_salida") or 0)
		+ sum(int(c.get("tokens_salida") or 0) for c in complementarias),
		"latencia_llm_spec_ms": int(spec.get("latencia_ms") or 0),
		"latencia_llm_explain_ms": int(explain.get("latencia_ms") or 0),
		"latencia_construccion_ms": int(explain.get("latencia_construccion_ms") or 0),
		"latencia_bd_ms": int(explain.get("latencia_bd_ms") or 0),
		"latencia_analisis_ms": int(explain.get("latencia_analisis_ms") or 0),
		"latencia_total_ms": int(explain.get("latencia_total_ms") or 0),
		"modo_respuesta": explain.get("modo_respuesta") or "",
		"intencion_log": explain.get("intencion") or spec.get("intencion") or "",
		"analisis_omitido": bool(explain.get("analisis_omitido")),
		"consultas_complementarias": int(
			explain.get("consultas_complementarias") or len(complementarias)
		),
		"hallazgos": explain.get("hallazgos") or "",
		"verificacion": explain.get("verificacion") or "",
		"complementarias": len(complementarias),
		"error": explain.get("error") or spec.get("error") or "",
		"estado_log": explain.get("estado") or spec.get("estado") or "",
	}


def _fila_csv(item, res, logs):
	metricas = _metricas(logs)
	interp = res.get("interpretacion") or {}
	spec = res.get("spec") or {}
	tabla = _resumen_tabla(
		{"columnas": res.get("columnas"), "filas": res.get("filas") or []}
	)
	return {
		"id": item["id"],
		"categoria": item["categoria"],
		"pregunta_original": item["pregunta"],
		"ok": bool(res.get("ok")),
		"mensaje_error": res.get("mensaje") or "",
		"pregunta_interpretada": res.get("pregunta_interpretada") or "",
		"interpretacion_json": json.dumps(interp, ensure_ascii=False),
		"intencion_agente": interp.get("intencion") or "",
		"medida": interp.get("medida") or "",
		"dimensiones": ",".join(interp.get("dimensiones") or []),
		"agrupacion": ",".join(interp.get("agrupacion") or []),
		"filtros_json": json.dumps(interp.get("filtros") or [], ensure_ascii=False),
		"periodo_json": json.dumps(interp.get("periodo") or {}, ensure_ascii=False),
		"comparacion_json": json.dumps(interp.get("comparacion") or {}, ensure_ascii=False),
		"alternativas_json": json.dumps(interp.get("alternativas") or [], ensure_ascii=False),
		"supuestos_json": json.dumps(interp.get("supuestos") or [], ensure_ascii=False),
		"spec_json": json.dumps(spec, ensure_ascii=False),
		"aclaracion": "sí" if res.get("sugerencias_modo") == "Aclaración" else "no",
		"sin_consulta": bool(res.get("sin_consulta")),
		"sin_tabla": res.get("columnas") is None,
		"columnas": json.dumps(tabla["columnas"], ensure_ascii=False),
		"filas_mostradas": tabla["filas_mostradas"],
		"primeras_filas_json": json.dumps(
			tabla["primeras_filas"], ensure_ascii=False, default=str
		),
		"respuesta": (res.get("respuesta") or "")[:8000],
		"texto_sugerencias": res.get("texto_sugerencias") or "",
		"sugerencias_modo": res.get("sugerencias_modo") or "",
		"preguntas_sugeridas_json": json.dumps(
			res.get("preguntas_sugeridas") or [], ensure_ascii=False
		),
		"periodo_respuesta": res.get("periodo") or "",
		"rango_json": json.dumps(res.get("rango") or {}, ensure_ascii=False),
		**{f"metrica_{k}": v for k, v in metricas.items()},
	}


def _celda(valor, limite=110):
	texto = str(valor or "").replace("\n", " ").replace("|", "/")
	return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def _leer_csv(ruta):
	"""Filas ya escritas (para reanudar sin perder las preguntas anteriores)."""
	if not ruta.exists():
		return []
	with ruta.open(newline="", encoding="utf-8") as archivo:
		return list(csv.DictReader(archivo))


def _escribir(rutas, filas, universo_nombre, inicio, desde=1):
	carpeta = Path(rutas)
	carpeta.mkdir(parents=True, exist_ok=True)
	csv_path = carpeta / "resultados.csv"
	# Unión de columnas: la bitácora se escribe tras cada turno y puede
	# reanudarse con un esquema un poco más nuevo.
	columnas = []
	for fila in filas:
		for clave in fila:
			if clave not in columnas:
				columnas.append(clave)
	with csv_path.open("w", newline="", encoding="utf-8") as archivo:
		escritor = csv.DictWriter(archivo, fieldnames=columnas, extrasaction="ignore")
		escritor.writeheader()
		for fila in filas:
			escritor.writerow({clave: fila.get(clave, "") for clave in columnas})

	lineas = [
		"# Evaluación de interpretación con el agente real",
		"",
		f"- Universo: {universo_nombre}",
		f"- Inicio: {inicio}",
		f"- Preguntas: {len(filas)} (máximo 20; sin mocks)",
		"- Modo: `interpretacion_agente=1` (rutas deterministas de negocio omitidas)",
		"- Detalle completo: `resultados.csv`",
		"",
		"| # | Categoría | Pregunta | Interpretó | Medida / agrupación | Spec | Respuesta (inicio) | Tiempo total | Tokens | Fallback | Aclaración |",
		"|---|---|---|---|---|---|---|---|---|---|---|",
	]
	for fila in filas:
		spec = json.loads(fila["spec_json"] or "{}")
		aggs = ", ".join(
			f"{a.get('func')}({a.get('field')})={a.get('alias')}"
			for a in spec.get("aggregations") or []
		)
		dim = ",".join(spec.get("group_by") or [])
		medida = fila["medida"] + (f" / {fila['agrupacion']}" if fila["agrupacion"] else "")
		lineas.append(
			"| {id} | {cat} | {p} | {pi} | {medida} | {spec} | {resp} | {ms} ms | {tok} | {fb} | {acl} |".format(
				id=fila["id"],
				cat=_celda(fila["categoria"], 24),
				p=_celda(fila["pregunta_original"]),
				pi=_celda(fila["pregunta_interpretada"], 90),
				medida=_celda(medida, 60),
				spec=_celda(f"aggs=[{aggs}]; group_by=[{dim}]", 90),
				resp=_celda(fila["respuesta"], 120),
				ms=fila["metrica_latencia_total_ms"],
				tok=int(fila["metrica_tokens_entrada"] or 0)
				+ int(fila["metrica_tokens_salida"] or 0),
				fb="sí" if fila["metrica_es_fallback"] else "no",
				acl=fila["aclaracion"],
			)
		)
	lineas += [
		"",
		"## Notas",
		"",
		"- `spec_json` es la Query Spec validada y ejecutada; la interpretación",
		"  viaja aparte y no se usa para construir SQL por sí sola.",
		"- Las respuestas con `aclaracion = sí` no consultaron la base.",
		"- El tiempo total es el de la fila `explain`; incluye el análisis",
		"  complementario cuando se ejecutó.",
		"- Los fallbacks y errores quedan en `metrica_estado_log`, `metrica_error`",
		"  y `metrica_motivo_fallback` del CSV.",
	]
	(carpeta / "resultados.md").write_text("\n".join(lineas) + "\n", encoding="utf-8")
	return csv_path, carpeta / "resultados.md"


def ejecutar(universo=None):
	"""Corre el set (máximo 20) contra el agente real y escribe la bitácora."""
	frappe.set_user("Administrator")
	env = os.environ.get("IA_EVAL_UNIVERSO")
	if universo:
		os.environ["IA_EVAL_UNIVERSO"] = str(universo)
	universo_id, universo_nombre = _universo()
	limite = int(os.environ.get("IA_EVAL_LIMITE") or LIMITE_MAXIMO)
	limite = max(1, min(limite, LIMITE_MAXIMO, len(PREGUNTAS)))
	desde = int(os.environ.get("IA_EVAL_DESDE") or 1)
	desde = max(1, min(desde, limite))
	inicio = frappe.utils.now()
	rutas = Path(__file__).resolve().parents[2] / "evaluacion" / "interpretacion_agente"
	# Reanudar conserva lo ya medido: el total de preguntas de la corrida no
	# pasa de 20, aunque la bitácora se escriba en varias ejecuciones.
	filas = [
		fila
		for fila in _leer_csv(rutas / "resultados.csv")
		if int(fila.get("id") or 0) < desde
	]
	conversacion = None
	for item in PREGUNTAS[desde - 1 : limite]:
		t0 = time.perf_counter()
		res = api.ask(
			item["pregunta"],
			conversacion=conversacion,
			universo=universo_id,
			interpretacion_agente=1,
		)
		if res.get("conversacion"):
			conversacion = res["conversacion"]
		logs = _logs(res.get("consulta_id"))
		fila = _fila_csv(item, res, logs)
		fila["metrica_tiempo_pared_ms"] = int((time.perf_counter() - t0) * 1000)
		filas.append(fila)
		print(
			f"[{item['id']:>2}/{limite}] {item['pregunta'][:58]!r} "
			f"ok={bool(res.get('ok'))} "
			f"interp={fila['pregunta_interpretada'][:48]!r} "
			f"total={fila['metrica_latencia_total_ms']}ms "
			f"tokens={fila['metrica_tokens_entrada'] + fila['metrica_tokens_salida']}",
			flush=True,
		)
		# Se escribe tras cada turno: si la corrida se corta (tiempo, proveedor),
		# la bitácora parcial queda para revisión.
		_escribir(rutas, filas, universo_nombre, inicio, desde=desde)

	csv_path, md_path = _escribir(rutas, filas, universo_nombre, inicio, desde=desde)
	if env is None:
		os.environ.pop("IA_EVAL_UNIVERSO", None)
	print(f"Universo: {universo_nombre} ({universo_id})")
	print(f"Conversación: {conversacion}")
	print(f"CSV: {csv_path}")
	print(f"Resumen: {md_path}")
	return {
		"ok": True,
		"universo": universo_id,
		"universo_nombre": universo_nombre,
		"conversacion": conversacion,
		"preguntas": len(filas),
		"csv": str(csv_path),
		"resumen": str(md_path),
	}
