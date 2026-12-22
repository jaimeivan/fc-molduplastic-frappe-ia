/* Alertas proactivas y presupuestos (solo administrador).
   Muestra alertas abiertas del período, la ejecución real/forecast contra
   presupuesto y permite evaluar reglas o enviar el digest. */

frappe.pages["alertas-ia"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Alertas y presupuestos",
		single_column: true,
	});
	const API = "fc_molduplastic_frappe_ia.molduplastic_ia.api";
	const nf = new Intl.NumberFormat("es-MX", { maximumFractionDigits: 2 });
	const $body = page.body;

	$body.html(`
		<style>
			.ia-al-controls { display:flex; gap:8px; flex-wrap:wrap; margin:10px 0 16px; align-items:center; }
			.ia-al-card { border:1px solid var(--border-color); border-radius:8px; padding:12px 14px; margin:10px 0; background:var(--card-bg); }
			.ia-al-table { width:100%; border-collapse:collapse; margin:6px 0 18px; }
			.ia-al-table th, .ia-al-table td { border:1px solid var(--border-color); padding:6px 8px; text-align:left; vertical-align:top; }
			.ia-al-table th { background:var(--bg-light-gray); }
			.ia-al-title { font-weight:600; margin:18px 0 6px; font-size:15px; }
			.ia-al-muted { color:var(--text-muted); font-size:12px; }
			.ia-al-actions button { margin-right:4px; }
			.ia-al-error { color:var(--red-600); padding:8px 0; }
			.ia-al-sev-Alta { color:var(--red-600); font-weight:600; }
			.ia-al-sev-Media { color:#b7791f; font-weight:600; }
			.ia-al-sev-Baja { color:var(--text-muted); font-weight:600; }
		</style>
		<div class="ia-al-controls">
			<button class="btn btn-primary btn-sm" id="ia-al-evaluar">Evaluar alertas ahora</button>
			<button class="btn btn-default btn-sm" id="ia-al-digest">Generar / enviar digest</button>
			<button class="btn btn-default btn-sm" id="ia-al-refrescar">Actualizar</button>
			<a class="btn btn-default btn-sm" href="/app/ia-regla-alerta">Configurar reglas</a>
			<a class="btn btn-default btn-sm" href="/app/ia-presupuesto">Presupuestos</a>
			<a class="btn btn-default btn-sm" href="/app/molduplastic-ia-settings">Configuración</a>
			<span id="ia-al-estado" class="ia-al-muted"></span>
		</div>
		<div id="ia-al-error" class="ia-al-error" style="display:none"></div>
		<div class="ia-al-title">Alertas abiertas</div>
		<div id="ia-alertas"></div>
		<div class="ia-al-title">Ejecución de presupuestos</div>
		<div id="ia-al-presupuestos"></div>
	`);

	function llamar(metodo, args) {
		return frappe.call({ method: `${API}.${metodo}`, args: args || {} }).then((r) => r.message || {});
	}

	function escapar(texto) {
		return frappe.utils.escape_html(String(texto === null || texto === undefined ? "" : texto));
	}

	function textoEstado(datos) {
		$body.find("#ia-al-estado").text(datos || "");
	}

	function mostrarError(mensaje) {
		const $e = $body.find("#ia-al-error");
		if (!mensaje) {
			$e.hide().text("");
			return;
		}
		$e.text(mensaje).show();
	}

	function fechaCorta(valor) {
		if (!valor) return "—";
		const texto = String(valor).replace(" ", "T").slice(0, 19);
		const fecha = new Date(texto);
		return isNaN(fecha.getTime()) ? String(valor) : fecha.toLocaleString("es-MX", { dateStyle: "short", timeStyle: "short" });
	}

	function pintarAlertas(datos) {
		const $wrap = $body.find("#ia-alertas").empty();
		const alertas = (datos || {}).alertas || [];
		if (!alertas.length) {
			$wrap.append('<div class="ia-al-muted">No hay alertas registradas.</div>');
			return;
		}
		const $tabla = $("<table>").addClass("ia-al-table");
		$("<thead>").html("<tr><th>Título</th><th>Severidad</th><th>Estado</th><th>Fecha</th><th>Mensaje</th><th>Enlaces</th><th>Acciones</th></tr>").appendTo($tabla);
		const $tbody = $("<tbody>").appendTo($tabla);
		alertas.forEach((a) => {
			const $tr = $("<tr>").appendTo($tbody);
			$tr.append(`<td><strong>${escapar(a.titulo)}</strong>${a.regla_etiqueta ? `<div class="ia-al-muted">Regla: ${escapar(a.regla_etiqueta)}</div>` : ""}</td>`);
			$tr.append(`<td class="ia-al-sev-${escapar(a.severidad)}">${escapar(a.severidad || "Media")}</td>`);
			$tr.append(`<td>${escapar(a.estado || "Abierta")}</td>`);
			$tr.append(`<td>${escapar(fechaCorta(a.fecha_hora))}${Number(a.veces || 1) > 1 ? `<div class="ia-al-muted">${escapar(a.veces)} veces</div>` : ""}</td>`);
			$tr.append(`<td>${escapar(a.mensaje || "")}${a.pregunta_sugerida ? `<div class="ia-al-muted">Pregunta sugerida: ${escapar(a.pregunta_sugerida)}</div>` : ""}</td>`);
			const enlaces = [];
			if (a.conversacion) enlaces.push(`<button class="btn btn-xs btn-default ia-al-abrir-conv" data-name="${escapar(a.conversacion)}">Conversación</button>`);
			if (a.indicador) enlaces.push(`<button class="btn btn-xs btn-default ia-al-abrir-ind" data-name="${escapar(a.indicador)}">Indicador</button>`);
			$tr.append(`<td>${enlaces.join(" ") || "—"}</td>`);
			const acciones = [];
			if (a.estado === "Abierta") acciones.push(`<button class="btn btn-xs btn-default ia-al-accion" data-name="${escapar(a.name)}" data-estado="Reconocida">Reconocer</button>`);
			if (a.estado !== "Cerrada") acciones.push(`<button class="btn btn-xs btn-default ia-al-accion" data-name="${escapar(a.name)}" data-estado="Cerrada">Cerrar</button>`);
			$tr.append(`<td class="ia-al-actions">${acciones.join(" ") || "—"}</td>`);
		});
		$wrap.append($tabla);
	}

	function pintarPresupuestos(datos) {
		const $wrap = $body.find("#ia-al-presupuestos").empty();
		const lista = (datos || {}).presupuestos || [];
		if (!lista.length) {
			$wrap.append('<div class="ia-al-muted">No hay presupuestos activos configurados.</div>');
			return;
		}
		const resumen = (datos || {}).resumen || {};
		$wrap.append(`<div class="ia-al-muted">Total: ${escapar(resumen.total || lista.length)} · Cumplen: ${escapar(resumen.cumplen || 0)} · En alerta: ${escapar(resumen.alerta || 0)} · No cumplen: ${escapar(resumen.no_cumplen || 0)}</div>`);
		const $tabla = $("<table>").addClass("ia-al-table");
		$("<thead>").html("<tr><th>Presupuesto</th><th>Métrica</th><th>Período</th><th>Real</th><th>Presupuestado</th><th>Forecast</th><th>Avance</th><th>Desviación</th><th>Cumplimiento</th></tr>").appendTo($tabla);
		const $tbody = $("<tbody>").appendTo($tabla);
		lista.forEach((item) => {
			const p = item.presupuesto || {};
			const ev = item.evaluacion || {};
			const f = item.formateado || {};
			const errores = item.error ? `<div class="ia-al-error">${escapar(item.error)}</div>` : "";
			const periodo = ev.periodo || {};
			const perTxt = periodo.desde ? `${escapar(periodo.desde)} a ${escapar(periodo.hasta)}` : "—";
			const avance = ev.avance_pct === null || ev.avance_pct === undefined ? "—" : `${Number(ev.avance_pct).toFixed(1)}%`;
			const desv = ev.desviacion_forecast_pct !== null && ev.desviacion_forecast_pct !== undefined
				? `${Number(ev.desviacion_forecast_pct).toFixed(1)}% (forecast)`
				: (ev.desviacion_pct === null || ev.desviacion_pct === undefined ? "—" : `${Number(ev.desviacion_pct).toFixed(1)}% (real)`);
			const $tr = $("<tr>").appendTo($tbody);
			$tr.append(`<td><strong>${escapar(p.etiqueta || "")}</strong>${errores}</td>`);
			$tr.append(`<td>${escapar((item.metrica || {}).etiqueta || p.metrica_clave || "—")}</td>`);
			$tr.append(`<td>${perTxt}</td>`);
			$tr.append(`<td>${escapar(f.real || "—")}</td>`);
			$tr.append(`<td>${escapar(f.presupuestado || "—")}</td>`);
			$tr.append(`<td>${escapar(f.forecast || "—")}${ev.forecast_metodo === "run_rate" ? '<div class="ia-al-muted">run-rate</div>' : ""}</td>`);
			$tr.append(`<td>${escapar(avance)}</td>`);
			$tr.append(`<td>${escapar(desv)}</td>`);
			$tr.append(`<td>${escapar(ev.cumplimiento || "Sin datos")}${ev.avance_tiempo_pct !== null && ev.avance_tiempo_pct !== undefined ? `<div class="ia-al-muted">tiempo: ${Number(ev.avance_tiempo_pct).toFixed(0)}%</div>` : ""}</td>`);
		});
		$wrap.append($tabla);
	}

	function cargar() {
		mostrarError("");
		return Promise.all([
			llamar("alertas_listar", { limite: 100 }),
			llamar("presupuestos_listar"),
		]).then(([alertas, presupuestos]) => {
			pintarAlertas(alertas);
			pintarPresupuestos(presupuestos);
		}).catch((err) => {
			mostrarError((err && err.message) || "No pude cargar las alertas.");
		});
	}

	$body.on("click", "#ia-al-refrescar", () => cargar());
	$body.on("click", "#ia-al-evaluar", function () {
		const $btn = $(this);
		$btn.prop("disabled", true);
		textoEstado("Evaluando reglas…");
		llamar("evaluar_alertas", { forzar: 1 }).then((r) => {
			if (r && r.ok) {
				textoEstado(`Evaluación lista: ${r.nuevas || 0} nuevas, ${r.actualizadas || 0} actualizadas, ${r.cerradas || 0} cerradas.`);
			} else {
				mostrarError((r && r.mensaje) || "No pude evaluar las alertas.");
			}
			return cargar();
		}).catch((err) => mostrarError((err && err.message) || "No pude evaluar las alertas."))
			.always(() => $btn.prop("disabled", false));
	});
	$body.on("click", "#ia-al-digest", function () {
		const $btn = $(this);
		$btn.prop("disabled", true);
		textoEstado("Generando digest…");
		llamar("enviar_digest_alertas", { frecuencia: "Diario" }).then((r) => {
			if (r && r.ok === false) {
				mostrarError(r.error || r.mensaje || "No pude enviar el digest.");
			} else if (r && r.alertas) {
				textoEstado(`Digest ${r.estado || "Generado"}: ${r.alertas} alerta(s), ${(r.destinatarios || []).length} destinatario(s).`);
			} else {
				textoEstado((r && (r.motivo || r.estado)) || "Sin alertas para el digest.");
			}
		}).catch((err) => mostrarError((err && err.message) || "No pude generar el digest."))
			.always(() => $btn.prop("disabled", false));
	});
	$body.on("click", ".ia-al-accion", function () {
		const nombre = $(this).data("name");
		const estado = $(this).data("estado");
		llamar("alerta_actualizar_estado", { nombre, estado }).then(() => cargar())
			.catch((err) => mostrarError((err && err.message) || "No pude actualizar la alerta."));
	});
	$body.on("click", ".ia-al-abrir-conv", function () {
		frappe.set_route("Form", "IA Conversacion", $(this).data("name"));
	});
	$body.on("click", ".ia-al-abrir-ind", function () {
		frappe.set_route("Form", "IA Indicador", $(this).data("name"));
	});

	cargar();
};
