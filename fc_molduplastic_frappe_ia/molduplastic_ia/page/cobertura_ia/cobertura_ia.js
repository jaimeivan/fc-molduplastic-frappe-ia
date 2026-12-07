/* Cobertura del análisis: cuántas respuestas traen lectura y cuántas se omiten.
   Los datos salen de IA API Log; el endpoint es solo para administradores. */

frappe.pages["cobertura-ia"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Cobertura del análisis",
		single_column: true,
	});
	const API = "fc_molduplastic_frappe_ia.molduplastic_ia.api";
	const KEY = "ia-cobertura-periodo";
	const nf = new Intl.NumberFormat("es-MX");
	let opcionesPeriodo = [];
	let secuencia = 0;
	let seleccion = { clave: "este_mes", desde: "", hasta: "" };

	const $body = page.body;
	$body.html(`
		<style>
			.ia-cob-controls { display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin: 8px 0 16px; }
			.ia-cob-controls label { margin:0; color:var(--text-muted); }
			.ia-cob-controls select, .ia-cob-controls input { width:auto; min-width:180px; }
			#ia-cob-dates { display:none; align-items:center; gap:6px; }
			#ia-cob-range { color:var(--text-muted); font-size:12px; }
			.ia-cob-summary { display:flex; gap:22px; flex-wrap:wrap; margin:12px 0; padding:16px; border:1px solid var(--border-color); border-radius:8px; background:var(--card-bg); }
			.ia-cob-metric { min-width:130px; }
			.ia-cob-metric .valor { font-size:25px; font-weight:600; line-height:1.2; }
			.ia-cob-metric .etiqueta { color:var(--text-muted); font-size:12px; }
			.ia-cob-table { width:100%; border-collapse:collapse; margin:8px 0 18px; }
			.ia-cob-table th, .ia-cob-table td { border:1px solid var(--border-color); padding:6px 10px; text-align:right; }
			.ia-cob-table th:first-child, .ia-cob-table td:first-child { text-align:left; }
			.ia-cob-table th { background:var(--bg-light-gray); }
			.ia-cob-title { margin:18px 0 4px; font-weight:600; }
			.ia-cob-note { color:var(--text-muted); font-size:12px; margin:4px 0 12px; }
			#ia-cob-empty { color:var(--text-muted); padding:14px 0; }
			#ia-cob-error { color:var(--red-600); padding:10px 0; }
		</style>
		<div class="ia-cob-controls">
			<label for="ia-cob-period">Período</label>
			<select id="ia-cob-period" class="form-control input-xs"></select>
			<span id="ia-cob-dates">
				<input type="date" id="ia-cob-from" class="form-control input-xs">
				<span>a</span>
				<input type="date" id="ia-cob-to" class="form-control input-xs">
			</span>
			<span id="ia-cob-range"></span>
		</div>
		<div class="ia-cob-summary">
			<div class="ia-cob-metric"><div id="ia-cob-respuestas" class="valor">—</div><div class="etiqueta">Respuestas</div></div>
			<div class="ia-cob-metric"><div id="ia-cob-con" class="valor">—</div><div class="etiqueta">Con análisis</div></div>
			<div class="ia-cob-metric"><div id="ia-cob-cobertura" class="valor">—</div><div class="etiqueta">Cobertura</div></div>
			<div class="ia-cob-metric"><div id="ia-cob-omitidas" class="valor">—</div><div class="etiqueta">Omitidas por tiempo</div></div>
			<div class="ia-cob-metric"><div id="ia-cob-latencia" class="valor">—</div><div class="etiqueta">Latencia media del análisis</div></div>
			<div class="ia-cob-metric"><div id="ia-cob-consultas" class="valor">—</div><div class="etiqueta">Consultas complementarias</div></div>
		</div>
		<div id="ia-cob-error" style="display:none"></div>
		<div id="ia-cob-empty" style="display:none">No hay respuestas registradas en el período.</div>
		<div id="ia-cob-glosario" class="ia-cob-note"></div>
		<div id="ia-cob-definicion" class="ia-cob-note"></div>
		<div class="ia-cob-title">Por intención</div>
		<div id="ia-cob-intenciones"></div>
		<div class="ia-cob-title">Por modo de respuesta</div>
		<div id="ia-cob-modos"></div>
	`);

	function leerSeleccion() {
		try {
			const valor = JSON.parse(localStorage.getItem(KEY) || "null");
			if (valor && valor.clave) {
				seleccion = { clave: valor.clave, desde: valor.desde || "", hasta: valor.hasta || "" };
			}
		} catch (e) {
			/* iniciar en el mes actual */
		}
	}

	function guardarSeleccion() {
		try {
			localStorage.setItem(KEY, JSON.stringify(seleccion));
		} catch (e) {
			/* modo privado */
		}
	}

	function fechaCorta(iso) {
		if (!iso) return "";
		const fecha = new Date(String(iso).slice(0, 10) + "T00:00:00");
		return isNaN(fecha.getTime())
			? String(iso)
			: fecha.toLocaleDateString("es-MX", { day: "numeric", month: "long", year: "numeric" });
	}

	function pintarRango() {
		if (seleccion.clave === "personalizado") {
			const desde = fechaCorta(seleccion.desde);
			const hasta = fechaCorta(seleccion.hasta);
			$body.find("#ia-cob-range").text(desde && hasta ? `Del ${desde} al ${hasta}` : "Elige las fechas");
			return;
		}
		const opcion = opcionesPeriodo.find((x) => x.clave === seleccion.clave);
		$body.find("#ia-cob-range").text(opcion ? opcion.rango_texto : "");
	}

	function sincronizarControles() {
		const personalizado = seleccion.clave === "personalizado";
		$body.find("#ia-cob-period").val(seleccion.clave);
		$body.find("#ia-cob-dates").css("display", personalizado ? "inline-flex" : "none");
		$body.find("#ia-cob-from").val(seleccion.desde);
		$body.find("#ia-cob-to").val(seleccion.hasta);
		pintarRango();
		guardarSeleccion();
	}

	function numero(valor) {
		return valor === null || valor === undefined ? "—" : nf.format(valor);
	}

	function porcentaje(valor) {
		return valor === null || valor === undefined ? "—" : `${Number(valor).toFixed(1)}%`;
	}

	function milisegundos(valor) {
		if (valor === null || valor === undefined) return "—";
		const ms = Number(valor);
		return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
	}

	function tabla(contenedor, columnas, filas) {
		const $wrap = $body.find(contenedor).empty();
		if (!filas.length) return;
		const $tabla = $("<table>").addClass("ia-cob-table");
		const $head = $("<tr>").appendTo($("<thead>").appendTo($tabla));
		columnas.forEach((columna) => $("<th>").text(columna).appendTo($head));
		const $tbody = $("<tbody>").appendTo($tabla);
		filas.forEach((fila) => {
			const $tr = $("<tr>").appendTo($tbody);
			fila.forEach((valor) => $("<td>").text(valor).appendTo($tr));
		});
		$tabla.appendTo($wrap);
	}

	function pintar(datos) {
		const resumen = datos.resumen || {};
		$body.find("#ia-cob-respuestas").text(numero(resumen.respuestas));
		$body.find("#ia-cob-con").text(numero(resumen.con_analisis));
		$body.find("#ia-cob-cobertura").text(porcentaje(resumen.cobertura_pct));
		$body.find("#ia-cob-omitidas").text(
			resumen.omitidas ? `${numero(resumen.omitidas)} (${porcentaje(resumen.omitidas_pct)})` : "0"
		);
		$body.find("#ia-cob-latencia").text(milisegundos(resumen.latencia_media));
		$body.find("#ia-cob-consultas").text(
			resumen.consultas_media === null || resumen.consultas_media === undefined
				? "—"
				: Number(resumen.consultas_media).toFixed(2)
		);
		$body.find("#ia-cob-range").text(datos.rango_texto || "");

		const glosario = datos.glosario || {};
		$body
			.find("#ia-cob-glosario")
			.html(
				`Glosario: ${numero(glosario.validadas)} validadas · ${numero(
					glosario.borradores
				)} en borrador · ${numero(
					glosario.acciones_pendientes
				)} con acciones pendientes. <a href="${frappe.utils.escape_html(
					glosario.settings_url || "/app/molduplastic-ia-settings"
				)}">Abrir configuración</a>`
			);
		$body.find("#ia-cob-definicion").text(datos.definicion || "");

		const vacio = !(datos.por_intencion || []).length;
		$body.find("#ia-cob-empty").css("display", vacio ? "block" : "none");
		if (vacio) {
			$body.find("#ia-cob-intenciones, #ia-cob-modos").empty();
			return;
		}

		tabla(
			"#ia-cob-intenciones",
			["Intención", "Respuestas", "Con análisis", "Omitidas", "Cobertura", "Latencia media"],
			(datos.por_intencion || []).map((fila) => [
				fila.intencion,
				numero(fila.respuestas),
				numero(fila.con_analisis),
				numero(fila.omitidas),
				porcentaje(fila.cobertura_pct),
				milisegundos(fila.latencia_media),
			])
		);
		tabla(
			"#ia-cob-modos",
			["Modo", "Respuestas", "Con análisis", "Omitidas", "Cobertura"],
			(datos.por_modo || []).map((fila) => [
				fila.modo,
				numero(fila.respuestas),
				numero(fila.con_analisis),
				numero(fila.omitidas),
				porcentaje(fila.cobertura_pct),
			])
		);
	}

	function cargar() {
		const pedido = ++secuencia;
		$body.find("#ia-cob-error").hide();
		frappe.call({
			method: API + ".cobertura_analisis",
			args: {
				periodo: seleccion.clave,
				desde: seleccion.desde,
				hasta: seleccion.hasta,
			},
		}).then((r) => {
			if (pedido !== secuencia) return;
			const datos = r.message || {};
			if (!datos.ok) {
				$body.find("#ia-cob-error").text(datos.mensaje || "No se pudo cargar la cobertura.").show();
				return;
			}
			pintar(datos);
		}).fail(() => {
			if (pedido !== secuencia) return;
			$body.find("#ia-cob-error").text("No se pudo cargar la cobertura.").show();
		});
	}

	function cargarPeriodos() {
		frappe.call({ method: API + ".periodos" }).then((r) => {
			const datos = r.message || {};
			opcionesPeriodo = datos.periodos || [];
			if (!opcionesPeriodo.some((opcion) => opcion.clave === seleccion.clave)) {
				seleccion = { clave: datos.defecto || "este_mes", desde: "", hasta: "" };
			}
			if (seleccion.clave === "personalizado" && !(seleccion.desde && seleccion.hasta)) {
				seleccion = { clave: datos.defecto || "este_mes", desde: "", hasta: "" };
			}
			const $select = $body.find("#ia-cob-period").empty();
			opcionesPeriodo.forEach((opcion) => {
				$("<option>").val(opcion.clave).text(opcion.etiqueta).appendTo($select);
			});
			sincronizarControles();
			cargar();
		}).fail(() => {
			$body
				.find("#ia-cob-error")
				.text("No se pudieron cargar los períodos.")
				.show();
		});
	}

	leerSeleccion();
	$body.find("#ia-cob-period").on("change", function () {
		seleccion.clave = $(this).val();
		sincronizarControles();
		cargar();
	});
	$body.find("#ia-cob-from, #ia-cob-to").on("change", function () {
		seleccion.clave = "personalizado";
		seleccion.desde = $body.find("#ia-cob-from").val();
		seleccion.hasta = $body.find("#ia-cob-to").val();
		guardarSeleccion();
		pintarRango();
		cargar();
	});
	cargarPeriodos();
};
