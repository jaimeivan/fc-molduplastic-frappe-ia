/* Calidad de datos y confianza: perfil por campo, problemas y restatements.
   El perfil se calcula con el alcance del usuario en el servidor. */

frappe.pages["calidad-ia"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Calidad de datos",
		single_column: true,
	});
	const API = "fc_molduplastic_frappe_ia.molduplastic_ia.api";
	const KEY = "ia-calidad-periodo";
	const nf = new Intl.NumberFormat("es-MX");
	let opcionesPeriodo = [];
	let seleccion = { clave: "ultimos_90", desde: "", hasta: "" };

	const $body = page.body;
	$body.html(`
		<style>
			.ia-cal-controls { display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin: 8px 0 16px; }
			.ia-cal-controls select, .ia-cal-controls input { width:auto; min-width:170px; }
			#ia-cal-dates { display:none; align-items:center; gap:6px; }
			.ia-cal-range { color:var(--text-muted); font-size:12px; }
			.ia-cal-summary { display:flex; gap:22px; flex-wrap:wrap; margin:12px 0; padding:16px; border:1px solid var(--border-color); border-radius:8px; background:var(--card-bg); }
			.ia-cal-metric { min-width:120px; }
			.ia-cal-metric .valor { font-size:24px; font-weight:600; line-height:1.2; }
			.ia-cal-metric .etiqueta { color:var(--text-muted); font-size:12px; }
			.ia-cal-table { width:100%; border-collapse:collapse; margin:8px 0 18px; }
			.ia-cal-table th, .ia-cal-table td { border:1px solid var(--border-color); padding:6px 8px; text-align:left; vertical-align:top; }
			.ia-cal-table th { background:var(--bg-light-gray); }
			.ia-cal-table td.num, .ia-cal-table th.num { text-align:right; }
			.ia-cal-title { margin:18px 0 4px; font-weight:600; font-size:15px; }
			.ia-cal-note { color:var(--text-muted); font-size:12px; margin:4px 0 12px; }
			.ia-cal-ok { color:var(--green-600); font-weight:600; }
			.ia-cal-aviso { color:#b7791f; font-weight:600; }
			.ia-cal-critico { color:var(--red-600); font-weight:600; }
			#ia-cal-empty { color:var(--text-muted); padding:14px 0; }
			#ia-cal-error { color:var(--red-600); padding:10px 0; }
		</style>
		<div class="ia-cal-controls">
			<label for="ia-cal-period">Período</label>
			<select id="ia-cal-period" class="form-control input-xs"></select>
			<span id="ia-cal-dates">
				<input type="date" id="ia-cal-from" class="form-control input-xs">
				<span>a</span>
				<input type="date" id="ia-cal-to" class="form-control input-xs">
			</span>
			<button class="btn btn-default btn-xs" id="ia-cal-refrescar">Actualizar</button>
			<button class="btn btn-default btn-xs" id="ia-cal-cortes-ahora">Registrar cortes ahora</button>
			<label for="ia-cal-tipo-corte">Cortes</label>
			<select id="ia-cal-tipo-corte" class="form-control input-xs" style="min-width:130px">
				<option value="">Todos</option>
				<option value="Cierre">Cierre</option>
				<option value="Seguimiento">Seguimiento</option>
			</select>
			<span id="ia-cal-range" class="ia-cal-range"></span>
			<span id="ia-cal-estado" class="ia-cal-range"></span>
		</div>
		<div class="ia-cal-summary">
			<div class="ia-cal-metric"><div id="ia-cal-puntaje" class="valor">—</div><div class="etiqueta">Puntaje de calidad</div></div>
			<div class="ia-cal-metric"><div id="ia-cal-nivel" class="valor">—</div><div class="etiqueta">Nivel</div></div>
			<div class="ia-cal-metric"><div id="ia-cal-total" class="valor">—</div><div class="etiqueta">Registros</div></div>
			<div class="ia-cal-metric"><div id="ia-cal-completitud" class="valor">—</div><div class="etiqueta">Completitud global</div></div>
			<div class="ia-cal-metric"><div id="ia-cal-dup" class="valor">—</div><div class="etiqueta">Duplicados</div></div>
			<div class="ia-cal-metric"><div id="ia-cal-fechas" class="valor">—</div><div class="etiqueta">Fechas inválidas</div></div>
			<div class="ia-cal-metric"><div id="ia-cal-tardanza" class="valor">—</div><div class="etiqueta">Tardanza media de carga</div></div>
		</div>
		<div id="ia-cal-error" style="display:none"></div>
		<div id="ia-cal-empty" style="display:none">No hay registros en el período.</div>
		<div class="ia-cal-note" id="ia-cal-rango-texto"></div>
		<div class="ia-cal-title">Perfil por campo</div>
		<div id="ia-cal-campos"></div>
		<div class="ia-cal-title">Problemas detectados</div>
		<div id="ia-cal-problemas"></div>
		<div class="ia-cal-title">Cortes de métricas y restatements</div>
		<div id="ia-cal-cortes"></div>
	`);

	function escapar(texto) {
		return frappe.utils.escape_html(String(texto === null || texto === undefined ? "" : texto));
	}
	function numero(valor) {
		return valor === null || valor === undefined ? "—" : nf.format(valor);
	}
	function porcentaje(valor) {
		return valor === null || valor === undefined ? "—" : `${Number(valor).toFixed(1)}%`;
	}
	function claseEstado(estado) {
		if (estado === "OK" || estado === "Alta") return "ia-cal-ok";
		if (estado === "Aviso" || estado === "Media") return "ia-cal-aviso";
		return "ia-cal-critico";
	}
	function leerSeleccion() {
		try {
			const valor = JSON.parse(localStorage.getItem(KEY) || "null");
			if (valor && valor.clave) {
				seleccion = { clave: valor.clave, desde: valor.desde || "", hasta: valor.hasta || "" };
			}
		} catch (e) { /* iniciar en ultimos_90 */ }
	}
	function guardarSeleccion() {
		try { localStorage.setItem(KEY, JSON.stringify(seleccion)); } catch (e) { /* privado */ }
	}
	function sincronizarControles() {
		const personalizado = seleccion.clave === "personalizado";
		$body.find("#ia-cal-period").val(seleccion.clave);
		$body.find("#ia-cal-dates").css("display", personalizado ? "inline-flex" : "none");
		$body.find("#ia-cal-from").val(seleccion.desde);
		$body.find("#ia-cal-to").val(seleccion.hasta);
		guardarSeleccion();
	}
	function tabla(contenedor, columnas, filas, clasesNum) {
		const $wrap = $body.find(contenedor).empty();
		if (!filas.length) {
			$wrap.append('<div class="ia-cal-note">Sin registros.</div>');
			return;
		}
		const $tabla = $("<table>").addClass("ia-cal-table");
		const $head = $("<tr>").appendTo($("<thead>").appendTo($tabla));
		columnas.forEach((columna, i) => {
			$("<th>").addClass(clasesNum && clasesNum.indexOf(i) >= 0 ? "num" : "").text(columna).appendTo($head);
		});
		const $tbody = $("<tbody>").appendTo($tabla);
		filas.forEach((fila) => {
			const $tr = $("<tr>").appendTo($tbody);
			fila.forEach((valor, i) => {
				$("<td>").addClass(clasesNum && clasesNum.indexOf(i) >= 0 ? "num" : "").html(valor).appendTo($tr);
			});
		});
		$wrap.append($tabla);
	}
	function pintar(datos) {
		const perfil = datos.perfil || {};
		$body.find("#ia-cal-puntaje").text(perfil.puntaje === null || perfil.puntaje === undefined ? "—" : Number(perfil.puntaje).toFixed(1));
		$body.find("#ia-cal-nivel").html(`<span class="${claseEstado(perfil.nivel)}">${escapar(perfil.nivel || "—")}</span>`);
		$body.find("#ia-cal-total").text(numero(perfil.total));
		$body.find("#ia-cal-completitud").text(porcentaje(perfil.completitud_global_pct));
		const dup = perfil.duplicados || {};
		$body.find("#ia-cal-dup").text(dup.cantidad ? `${numero(dup.cantidad)} (${porcentaje(dup.pct)})` : "0");
		const fechas = perfil.fechas_invalidas || {};
		$body.find("#ia-cal-fechas").text(fechas.cantidad ? `${numero(fechas.cantidad)} (${porcentaje(fechas.pct)})` : "0");
		const tard = perfil.tardanza || {};
		$body.find("#ia-cal-tardanza").text(tard.promedio_horas === null || tard.promedio_horas === undefined ? "—" : `${Number(tard.promedio_horas).toFixed(1)} h`);
		const rango = datos.rango || {};
		$body.find("#ia-cal-rango").text(rango.desde ? `Del ${rango.desde} al ${rango.hasta}` : "Todo el histórico");
		$body.find("#ia-cal-rango-texto").text(`Universo: ${datos.universo || "—"} · Generado: ${perfil.generado_en || "—"}`);
		const filasCampos = (perfil.campos || []).map((c) => [
			escapar(c.etiqueta || c.campo),
			numero(c.total),
			numero(c.nulos),
			c.categoria_nulos ? `${numero(c.nulos_categoria)} (categoría)` : numero(c.nulos_faltantes),
			porcentaje(c.pct_completitud),
			numero(c.valores_distintos),
			`<span class="${claseEstado(c.estado)}">${escapar(c.estado)}</span>`,
			escapar(c.nota || ""),
		]);
		tabla("#ia-cal-campos", ["Campo", "Total", "Nulos", "Faltantes", "Completitud", "Distintos", "Estado", "Nota"], filasCampos, [1, 2, 3, 4, 5]);
		const filasProblemas = (perfil.problemas || []).map((p) => [
			`<span class="${claseEstado(p.severidad)}">${escapar(p.severidad)}</span>`,
			escapar(p.tipo || ""),
			escapar(p.mensaje || ""),
		]);
		tabla("#ia-cal-problemas", ["Severidad", "Tipo", "Detalle"], filasProblemas, []);
	}

	function cargarCortes() {
		const args = { limite: 100 };
		const tipo = $body.find("#ia-cal-tipo-corte").val();
		if (tipo) args.tipo_corte = tipo;
		frappe.call({ method: `${API}.cortes_metricas`, args }).then((r) => {
			const datos = (r && r.message) || {};
			const cortes = datos.cortes || [];
			const filas = cortes.map((c) => {
				const inicial = (c.tipo_corte || "Cierre") === "Seguimiento"
					&& !c.valor_anterior && !c.variacion && !c.variacion_pct;
				const variacion = c.valor_anterior === null || c.valor_anterior === undefined || inicial
					? "—"
					: `${Number(c.variacion) >= 0 ? "+" : ""}${Number(c.variacion || 0).toFixed(2)}`
						+ (c.variacion_pct === null || c.variacion_pct === undefined ? "" : ` (${Number(c.variacion_pct) >= 0 ? "+" : ""}${Number(c.variacion_pct).toFixed(2)}%)`);
				const esCierre = (c.tipo_corte || "Cierre") === "Cierre";
				const restatement = esCierre && c.restatement
					? `<span class="ia-cal-critico">Sí (${escapar(c.valor_anterior)} → ${escapar(c.valor)})</span>`
					: (esCierre ? "No" : "—");
				return [
					escapar(c.fecha_corte || ""),
					escapar(c.tipo_corte || "Cierre"),
					escapar(c.etiqueta || c.metrica_clave || ""),
					escapar(c.periodo || ""),
					escapar(c.aseguradora || "Todas"),
					numero(c.valor),
					escapar(variacion),
					restatement,
					escapar(c.notas || ""),
				];
			});
			tabla("#ia-cal-cortes", ["Corte", "Tipo", "Métrica", "Período", "Aseguradora", "Valor", "Variación", "Restatement", "Notas"], filas, []);
		}).catch(() => {
			$body.find("#ia-cal-cortes").html('<div class="ia-cal-note">No se pudieron cargar los cortes.</div>');
		});
	}

	function cargar() {
		$body.find("#ia-cal-error").hide().text("");
		$body.find("#ia-cal-empty").hide();
		const args = { periodo: seleccion.clave };
		if (seleccion.clave === "personalizado") {
			args.desde = seleccion.desde;
			args.hasta = seleccion.hasta;
		}
		return frappe.call({ method: `${API}.perfil_calidad`, args }).then((r) => {
			const datos = (r && r.message) || {};
			if (!datos.ok) {
				$body.find("#ia-cal-error").text(datos.mensaje || "No pude calcular el perfil.").show();
				return;
			}
			if (!(datos.perfil || {}).total) {
				$body.find("#ia-cal-empty").show();
			}
			pintar(datos);
		}).catch((err) => {
			$body.find("#ia-cal-error").text((err && err.message) || "No pude cargar la calidad de datos.").show();
		});
	}

	leerSeleccion();
	frappe.call({ method: `${API}.periodos` }).then((r) => {
		const msg = (r && r.message) || {};
		opcionesPeriodo = msg.periodos || [];
		const $sel = $body.find("#ia-cal-period").empty();
		opcionesPeriodo.forEach((p) => $("<option>").val(p.clave).text(p.etiqueta).appendTo($sel));
		$("<option>").val("todo").text("Todo el histórico").appendTo($sel);
		if (!opcionesPeriodo.some((p) => p.clave === seleccion.clave) && seleccion.clave !== "todo") {
			seleccion.clave = "ultimos_90";
		}
		sincronizarControles();
		cargar();
		cargarCortes();
	});
	$body.on("change", "#ia-cal-period", function () {
		seleccion.clave = $(this).val();
		sincronizarControles();
		cargar();
	});
	$body.on("change", "#ia-cal-from, #ia-cal-to", function () {
		seleccion.desde = $body.find("#ia-cal-from").val();
		seleccion.hasta = $body.find("#ia-cal-to").val();
		guardarSeleccion();
		if (seleccion.desde && seleccion.hasta) cargar();
	});
	$body.on("change", "#ia-cal-tipo-corte", () => cargarCortes());
	$body.on("click", "#ia-cal-refrescar", () => { cargar(); cargarCortes(); });
	$body.on("click", "#ia-cal-cortes-ahora", function () {
		const $btn = $(this);
		$btn.prop("disabled", true);
		$body.find("#ia-cal-estado").text("Registrando cortes…");
		frappe.call({ method: `${API}.ejecutar_cortes_quincenales`, args: { forzar: 1, incluir_seguimiento: 1, encolar: 1 } }).then((r) => {
			const datos = (r && r.message) || {};
			if (datos.ok && datos.encolado) {
				$body.find("#ia-cal-estado").text("Cortes encolados; la tabla se actualizará al terminar.");
				setTimeout(() => cargarCortes(), 5000);
			} else if (datos.ok) {
				$body.find("#ia-cal-estado").text(
					`Listo: ${datos.creados || 0} creados, ${datos.restatements || 0} restatements, ${datos.seguimientos || 0} seguimientos, ${datos.omitidos || 0} omitidos.`
				);
				cargarCortes();
			} else {
				$body.find("#ia-cal-estado").text((datos && (datos.error || datos.motivo)) || "No pude registrar los cortes.");
			}
		}).catch((err) => {
			$body.find("#ia-cal-estado").text((err && err.message) || "No pude registrar los cortes.");
		}).always(() => $btn.prop("disabled", false));
	});
};
