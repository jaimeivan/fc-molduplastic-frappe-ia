/* Evaluación continua del set dorado y capa agregada (solo administrador).
   Muestra la última corrida, su gate de regresión contra la anterior y el
   estado de la caché semántica / agregados materializados. */

frappe.pages["evaluacion-ia"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Evaluación continua",
		single_column: true,
	});
	const API = "fc_molduplastic_frappe_ia.molduplastic_ia.api";
	const nf = new Intl.NumberFormat("es-MX", { maximumFractionDigits: 2 });
	const $body = page.body;

	$body.html(`
		<style>
			.ia-ev-controls { display:flex; gap:8px; flex-wrap:wrap; margin:10px 0 16px; align-items:center; }
			.ia-ev-controls input { width:auto; min-width:170px; }
			.ia-ev-summary { display:flex; gap:20px; flex-wrap:wrap; margin:12px 0; padding:14px 16px; border:1px solid var(--border-color); border-radius:8px; background:var(--card-bg); }
			.ia-ev-metric { min-width:105px; }
			.ia-ev-metric .valor { font-size:22px; font-weight:600; line-height:1.2; }
			.ia-ev-metric .etiqueta { color:var(--text-muted); font-size:12px; }
			.ia-ev-table { width:100%; border-collapse:collapse; margin:6px 0 18px; }
			.ia-ev-table th, .ia-ev-table td { border:1px solid var(--border-color); padding:6px 8px; text-align:left; vertical-align:top; font-size:12px; }
			.ia-ev-table th { background:var(--bg-light-gray); }
			.ia-ev-title { font-weight:600; margin:18px 0 6px; font-size:15px; }
			.ia-ev-muted { color:var(--text-muted); font-size:12px; }
			.ia-ev-ok { color:var(--green-600); font-weight:600; }
			.ia-ev-bad { color:var(--red-600); font-weight:600; }
			.ia-ev-warn { color:#b7791f; font-weight:600; }
			.ia-ev-gate { padding:10px 12px; border-radius:6px; margin:8px 0 14px; border:1px solid var(--border-color); }
			.ia-ev-gate.ok { background:rgba(56,160,90,.08); border-color:var(--green-600); }
			.ia-ev-gate.bad { background:rgba(220,70,70,.08); border-color:var(--red-600); }
			.ia-ev-pre { white-space:pre-wrap; font-family:inherit; margin:4px 0 12px; }
			.ia-ev-error { color:var(--red-600); padding:8px 0; }
		</style>
		<div class="ia-ev-controls">
			<label for="ia-ev-universo">Universo</label>
			<input id="ia-ev-universo" class="form-control input-xs" placeholder="TODAS / Afirme / GNP">
			<button class="btn btn-primary btn-sm" id="ia-ev-correr">Correr evaluación</button>
			<button class="btn btn-default btn-sm" id="ia-ev-refrescar">Actualizar</button>
			<a class="btn btn-default btn-sm" href="/app/ia-evaluacion-corrida">Corridas</a>
			<a class="btn btn-default btn-sm" href="/app/ia-evaluacion">Set de evaluación</a>
			<a class="btn btn-default btn-sm" href="/app/molduplastic-ia-settings">Configuración</a>
			<span id="ia-ev-estado" class="ia-ev-muted"></span>
		</div>
		<div id="ia-ev-error" class="ia-ev-error" style="display:none"></div>
		<div class="ia-ev-title">Última corrida</div>
		<div id="ia-ev-gate" class="ia-ev-gate" style="display:none"></div>
		<div class="ia-ev-summary">
			<div class="ia-ev-metric"><div id="ia-ev-apto" class="valor">—</div><div class="etiqueta">Gate</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-total" class="valor">—</div><div class="etiqueta">Preguntas</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-ok" class="valor">—</div><div class="etiqueta">Correctas</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-exactitud" class="valor">—</div><div class="etiqueta">Exactitud numérica</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-intencion" class="valor">—</div><div class="etiqueta">Fidelidad intención</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-cobertura" class="valor">—</div><div class="etiqueta">Cobertura</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-analisis" class="valor">—</div><div class="etiqueta">Análisis</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-sugerencias" class="valor">—</div><div class="etiqueta">Sugerencias</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-latencia" class="valor">—</div><div class="etiqueta">Latencia prom.</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-costo" class="valor">—</div><div class="etiqueta">Costo</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-fallbacks" class="valor">—</div><div class="etiqueta">Fallbacks</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-regresiones" class="valor">—</div><div class="etiqueta">Regresiones</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-mejoras" class="valor">—</div><div class="etiqueta">Mejoras</div></div>
			<div class="ia-ev-metric"><div id="ia-ev-humana" class="valor">—</div><div class="etiqueta">Precisión humana</div></div>
		</div>
		<div id="ia-ev-resumen" class="ia-ev-pre"></div>
		<div class="ia-ev-title">Resultados por pregunta</div>
		<div id="ia-ev-resultados"></div>
		<div class="ia-ev-title">Comparativa y retroalimentación</div>
		<div id="ia-ev-comparativa"></div>
		<div class="ia-ev-title">Historial de corridas</div>
		<div id="ia-ev-historial"></div>
		<div class="ia-ev-title">Caché semántica y agregados materializados</div>
		<div id="ia-ev-cache"></div>
		<div class="ia-ev-controls">
			<button class="btn btn-default btn-sm" id="ia-ev-invalidar">Invalidar caché</button>
			<button class="btn btn-default btn-sm" id="ia-ev-limpiar">Limpiar agregados caducados</button>
			<a class="btn btn-default btn-sm" href="/app/ia-agregado">Ver agregados</a>
			<span id="ia-ev-cache-estado" class="ia-ev-muted"></span>
		</div>
	`);

	function llamar(metodo, args) {
		return frappe.call({ method: `${API}.${metodo}`, args: args || {} }).then((r) => r.message || {});
	}
	function escapar(texto) {
		return frappe.utils.escape_html(String(texto === null || texto === undefined ? "" : texto));
	}
	function numero(valor) {
		return valor === null || valor === undefined || valor === "" ? "—" : nf.format(Number(valor));
	}
	function pct(valor) {
		return valor === null || valor === undefined ? "—" : `${Number(valor).toFixed(1)}%`;
	}
	function fechaCorta(valor) {
		if (!valor) return "—";
		const texto = String(valor).replace(" ", "T").slice(0, 19);
		const fecha = new Date(texto);
		return isNaN(fecha.getTime()) ? String(valor) : fecha.toLocaleString("es-MX", { dateStyle: "short", timeStyle: "short" });
	}
	function error(mensaje) {
		const $e = $body.find("#ia-ev-error");
		if (!mensaje) { $e.hide().text(""); return; }
		$e.text(mensaje).show();
	}
	function tabla(contenedor, columnas, filas, clases) {
		const $wrap = $body.find(contenedor).empty();
		if (!filas.length) {
			$wrap.append('<div class="ia-ev-muted">Sin registros.</div>');
			return;
		}
		const $tabla = $("<table>").addClass("ia-ev-table");
		const $head = $("<tr>").appendTo($("<thead>").appendTo($tabla));
		columnas.forEach((col, i) => $("<th>").addClass(clases && clases[i] ? clases[i] : "").text(col).appendTo($head));
		const $tb = $("<tbody>").appendTo($tabla);
		filas.forEach((fila) => {
			const $tr = $("<tr>").appendTo($tb);
			fila.forEach((valor, i) => $("<td>").addClass(clases && clases[i] ? clases[i] : "").html(valor).appendTo($tr));
		});
		$wrap.append($tabla);
	}
	function delta(valor, sufijo) {
		if (valor === null || valor === undefined) return "—";
		const n = Number(valor);
		const signo = n > 0 ? "+" : "";
		return `${signo}${n.toFixed(2)}${sufijo || ""}`;
	}

	function pintarCorrida(detalle) {
		const corrida = (detalle && detalle.corrida) || {};
		const resultados = (detalle && detalle.resultados) || [];
		$body.find("#ia-ev-apto").html(
			corrida.apto
				? '<span class="ia-ev-ok">Apta</span>'
				: `<span class="ia-ev-bad">${corrida.total === undefined ? "—" : "No apta"}</span>`
		);
		$body.find("#ia-ev-total").text(numero(corrida.total));
		$body.find("#ia-ev-ok").text(corrida.total ? `${numero(corrida.ok_count)} / ${numero(corrida.total)}` : "—");
		$body.find("#ia-ev-exactitud").text(pct(corrida.exactitud_numerica_pct));
		$body.find("#ia-ev-intencion").text(pct(corrida.fidelidad_intencion_pct));
		$body.find("#ia-ev-cobertura").text(pct(corrida.cobertura_respuesta_pct));
		$body.find("#ia-ev-analisis").text(pct(corrida.analisis_pct));
		$body.find("#ia-ev-sugerencias").text(pct(corrida.sugerencias_pct));
		$body.find("#ia-ev-latencia").text(corrida.latencia_promedio_ms ? `${numero(corrida.latencia_promedio_ms)} ms` : "—");
		$body.find("#ia-ev-costo").text(corrida.costo_total_usd !== undefined ? `$${Number(corrida.costo_total_usd || 0).toFixed(4)}` : "—");
		$body.find("#ia-ev-fallbacks").text(numero(corrida.fallbacks));
		$body.find("#ia-ev-regresiones").text(numero(corrida.regresiones));
		$body.find("#ia-ev-mejoras").text(numero(corrida.mejoras));
		$body.find("#ia-ev-humana").text(pct(corrida.precision_humana_pct));
		$body.find("#ia-ev-resumen").text(corrida.resumen || "");
		const $gate = $body.find("#ia-ev-gate").removeClass("ok bad").show();
		$gate.addClass(corrida.apto ? "ok" : "bad").html(
			`<strong>${escapar(corrida.motivo_gate || "Sin corrida registrada.")}</strong>` +
			(corrida.fecha ? `<div class="ia-ev-muted">${escapar(fechaCorta(corrida.fecha))} · ${escapar(corrida.origen || "")} · ${escapar(corrida.version_app || "")} · ${escapar(corrida.universo || "")}</div>` : "")
		);
		const filas = resultados.map((r) => {
			const ok = r.ok ? '<span class="ia-ev-ok">Sí</span>' : '<span class="ia-ev-bad">No</span>';
			const num = r.numerico_aplica
				? (r.numerico_ok ? '<span class="ia-ev-ok">Sí</span>' : '<span class="ia-ev-bad">No</span>')
				: "—";
			return [
				escapar(r.id_evaluacion || ""),
				escapar(r.pregunta || ""),
				escapar(r.intencion_obtenida || r.intencion_esperada || ""),
				r.valor_esperado === null || r.valor_esperado === undefined ? "—" : escapar(r.valor_esperado),
				r.valor_obtenido === null || r.valor_obtenido === undefined ? "—" : escapar(r.valor_obtenido),
				num,
				ok,
				escapar(r.error_principal || ""),
				escapar((r.errores || []).join(", ")),
				escapar(r.correccion_humana || ""),
				r.latencia_total_ms ? `${numero(r.latencia_total_ms)} ms` : "—",
				r.tokens_entrada || r.tokens_salida ? `${numero((r.tokens_entrada || 0) + (r.tokens_salida || 0))}` : "—",
				r.es_fallback ? '<span class="ia-ev-warn">Sí</span>' : "No",
			];
		});
		tabla("#ia-ev-resultados",
			["ID", "Pregunta", "Intención", "Esperado", "Obtenido", "Numérico", "OK", "Error", "Errores", "Corrección humana", "Latencia", "Tokens", "Fallback"],
			filas);

		const comparativa = corrida.comparativa || {};
		const $comp = $body.find("#ia-ev-comparativa").empty();
		if (comparativa.disponible) {
			const deltas = comparativa.deltas || {};
			const filasDelta = Object.keys(deltas).map((k) => [escapar(k), escapar(delta(deltas[k], k.includes("pct") ? " pp" : ""))]);
			$comp.append('<div class="ia-ev-muted">Contra la corrida anterior: ' + escapar(comparativa.comparada_con || "—") + '</div>');
			if (filasDelta.length) {
				const $t = $("<table>").addClass("ia-ev-table");
				filasDelta.forEach((f) => $("<tr>").append($("<td>").text(f[0])).append($("<td>").html(f[1])).appendTo($t));
				$comp.append($t);
			}
			(comparativa.regresiones || []).forEach((r) => $comp.append(`<div class="ia-ev-bad">Regresión ${escapar(r.id)} · ${escapar(r.pregunta)} · ${escapar(r.motivo)}</div>`));
			(comparativa.mejoras || []).forEach((r) => $comp.append(`<div class="ia-ev-ok">Mejora ${escapar(r.id)} · ${escapar(r.pregunta)} · ${escapar(r.motivo)}</div>`));
		} else {
			$comp.append('<div class="ia-ev-muted">Primera corrida: no hay comparativa previa.</div>');
		}
		const retro = corrida.retroalimentacion || [];
		if (retro.length) {
			const $t = $("<table>").addClass("ia-ev-table");
			retro.slice(0, 20).forEach((r) => {
				$("<tr>").append($("<td>").text(r.tipo || ""))
					.append($("<td>").text(r.pregunta || ""))
					.append($("<td>").text(r.error || ""))
					.append($("<td>").text(r.sugerencia || ""))
					.appendTo($t);
			});
			$comp.append('<div class="ia-ev-title">Retroalimentación</div>').append($t);
		}
	}

	function pintarHistorial(corridas) {
		const filas = (corridas || []).map((c) => [
			escapar(fechaCorta(c.fecha)),
			escapar(c.origen || ""),
			c.apto ? '<span class="ia-ev-ok">Sí</span>' : '<span class="ia-ev-bad">No</span>',
			escapar(c.universo || ""),
			`${numero(c.ok_count)} / ${numero(c.total)}`,
			pct(c.exactitud_numerica_pct),
			pct(c.fidelidad_intencion_pct),
			numero(c.regresiones),
			numero(c.mejoras),
			escapar(c.motivo_gate || ""),
		]);
		tabla("#ia-ev-historial",
			["Fecha", "Origen", "Apta", "Universo", "OK", "Exactitud", "Intención", "Regresiones", "Mejoras", "Gate"],
			filas);
	}

	function pintarCache(datos) {
		const stats = datos.stats || {};
		const mat = datos.materializados || {};
		const cfg = datos.config || {};
		const filas = [
			["Capa", datos.habilitado ? '<span class="ia-ev-ok">Activa</span>' : '<span class="ia-ev-warn">Inactiva</span>'],
			["Materialización", datos.materializacion_habilitada ? '<span class="ia-ev-ok">Activa</span>' : '<span class="ia-ev-warn">Inactiva</span>'],
			["Época de datos", escapar(datos.epoch || "")],
			["TTL caché / materializado", `${escapar(cfg.cache_ttl_seg || "")} s / ${escapar(cfg.materializacion_ttl_seg || "")} s`],
			["Aciertos caché semántica", numero(stats.hits_semantica)],
			["Aciertos materializado", numero(stats.hits_materializado)],
			["Fallos / escrituras", `${numero(stats.misses)} / ${numero(stats.escrituras)}`],
			["Hit rate", pct(stats.hit_rate_pct)],
			["Ahorro acumulado", `${numero(stats.ahorro_ms)} ms`],
			["Agregados (vigentes / total)", `${numero(mat.vigentes)} / ${numero(mat.total)} (hits ${numero(mat.hits)})`],
			["Agregados expirados", numero(mat.expirados)],
			["Último agregado", escapar(mat.ultimo || "—")],
		];
		const $t = $("<table>").addClass("ia-ev-table");
		filas.forEach((f) => $("<tr>").append($("<td>").text(f[0])).append($("<td>").html(f[1])).appendTo($t));
		$body.find("#ia-ev-cache").empty().append($t);
	}

	function cargar() {
		error("");
		return Promise.all([
			llamar("cache_agregados_estado"),
			llamar("evaluacion_corridas", { limite: 20 }),
		]).then(([estado, historial]) => {
			pintarCache(estado || {});
			const corridas = (historial || {}).corridas || [];
			pintarHistorial(corridas);
			if (!corridas.length) {
				$body.find("#ia-ev-gate").removeClass("ok bad").addClass("bad").show().text("Todavía no hay corridas de evaluación continua.");
				return;
			}
			return llamar("evaluacion_corrida_detalle", { nombre: corridas[0].name }).then(pintarCorrida);
		}).catch((err) => {
			error((err && err.message) || "No pude cargar la evaluación continua.");
		});
	}

	$body.on("click", "#ia-ev-correr", function () {
		const $btn = $(this);
		$btn.prop("disabled", true);
		$body.find("#ia-ev-estado").text("Encolando corrida…");
		error("");
		llamar("ejecutar_evaluacion_continua", {
			universo: $body.find("#ia-ev-universo").val() || null,
			comparar: 1,
			encolar: 1,
		}).then((datos) => {
			if (datos.ok && datos.encolado) {
				$body.find("#ia-ev-estado").text(`Corrida encolada (${datos.job_name}). Actualiza en unos minutos.`);
			} else if (datos.ok) {
				$body.find("#ia-ev-estado").text(datos.resumen || "Corrida terminada.");
				cargar();
			} else {
				error(datos.mensaje || "No pude ejecutar la evaluación.");
			}
		}).catch((err) => error((err && err.message) || "No pude ejecutar la evaluación."))
			.always(() => $btn.prop("disabled", false));
	});
	$body.on("click", "#ia-ev-refrescar", () => cargar());
	$body.on("click", "#ia-ev-invalidar", function () {
		const $btn = $(this);
		$btn.prop("disabled", true);
		llamar("invalidar_cache_agregados", { motivo: "panel" }).then((r) => {
			$body.find("#ia-ev-cache-estado").text(r.ok ? `Caché invalidada (época ${r.epoch}).` : "No pude invalidar.");
			cargar();
		}).catch(() => error("No pude invalidar la caché.")).always(() => $btn.prop("disabled", false));
	});
	$body.on("click", "#ia-ev-limpiar", function () {
		const $btn = $(this);
		$btn.prop("disabled", true);
		llamar("limpiar_agregados_materializados", { conservar_vigentes: 1 }).then((r) => {
			$body.find("#ia-ev-cache-estado").text(r.ok ? `Eliminados ${r.eliminados || 0} agregados caducados.` : "No pude limpiar.");
			cargar();
		}).catch(() => error("No pude limpiar los agregados.")).always(() => $btn.prop("disabled", false));
	});

	cargar();
};
