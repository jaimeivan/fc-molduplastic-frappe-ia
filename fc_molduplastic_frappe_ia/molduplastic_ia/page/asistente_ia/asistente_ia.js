/* Asistente IA Molduplastic: chat + historial + reportes + Frappe Charts.
   JS plano (sin frameworks): el Desk v15 no expone Vue global. */

frappe.pages["asistente-ia"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "Asistente IA",
		single_column: true,
	});

	const API = "fc_molduplastic_frappe_ia.molduplastic_ia.api";
	const CLAVE_PERIODO = "ia-periodo-consulta";

	// El período elegido sobrevive a chats nuevos y recargas. Guarda la clave y,
	// para "personalizado", las dos fechas (YYYY-MM-DD). También acepta el
	// formato viejo (solo la clave, guardada como texto).
	function leerPeriodo() {
		const crudo = localStorage.getItem(CLAVE_PERIODO);
		if (!crudo) return { clave: "este_mes", desde: "", hasta: "" };
		try {
			const d = JSON.parse(crudo);
			if (d && d.clave) return { clave: d.clave, desde: d.desde || "", hasta: d.hasta || "" };
		} catch (e) { /* valor viejo */ }
		return { clave: crudo, desde: "", hasta: "" };
	}

	const periodoGuardado = leerPeriodo();
	const state = {
		conv: null,
		vista: "chat",
		cargando: false,
		ultimo: null,
		universo: null,
		universo_nombre: null,
		// Un admin elige universo antes de consultar; el chat lo pide en el
		// primer envío (sin arrancar el loader ni "Analizando la pregunta…").
		admin: false,
		requiere_universo: false,
		universo_pedido: false,
		pendiente: null,
		pendiente_mostrada: false,
		periodo: null,
		periodo_consulta: periodoGuardado.clave,
		periodo_desde: periodoGuardado.desde,
		periodo_hasta: periodoGuardado.hasta,
		periodos: [],
		contexto_actual: null,
		bienvenida: null,
	};

	$(`
		<style>
			#ia-app { display: flex; gap: 12px; height: calc(100vh - 220px); min-height: 480px; }
			#ia-side { width: 260px; border-right: 1px solid var(--border-color); padding-right: 12px; overflow-y: auto; }
			#ia-main { flex: 1; display: flex; flex-direction: column; min-width: 0; }
			#ia-msgs { flex: 1; overflow-y: auto; padding: 8px 4px; }
			.ia-msg { margin-bottom: 12px; max-width: 95%; }
			.ia-user { margin-left: auto; background: var(--bg-blue); border-radius: 8px; padding: 8px 12px; width: fit-content; }
			.ia-bot { background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 8px; padding: 8px 12px; }
			.ia-cob { font-size: 12px; color: var(--text-muted); margin-top: 6px; }
			.ia-progreso { font-size: 12px; color: var(--text-muted); margin-top: 6px; }
			.ia-tbl { width: 100%; font-size: 12px; margin-top: 6px; border-collapse: collapse; }
			.ia-tbl th, .ia-tbl td { border: 1px solid var(--border-color); padding: 4px 8px; text-align: left; }
			.ia-tbl tfoot .ia-total td { font-weight: 600; border-top: 2px solid var(--border-color); }
			.ia-actions { margin-top: 6px; display: flex; gap: 8px; }
			#ia-input-row { display: flex; gap: 8px; margin-top: 8px; }
			.ia-conv { cursor: pointer; padding: 6px 8px; border-radius: 6px; }
			.ia-conv:hover, .ia-conv.active { background: var(--bg-light-gray); }
			.ia-pre { white-space: pre-wrap; }
			.ia-pre.ia-md { white-space: normal; }
			.ia-md p { margin: 0 0 6px; }
			.ia-md table { border-collapse: collapse; margin: 6px 0; font-size: 12px; }
			.ia-md th, .ia-md td { border: 1px solid var(--border-color); padding: 4px 10px; text-align: left; }
			.ia-md th { background: var(--bg-light-gray); }
			.ia-loader span { display: inline-block; width: 7px; height: 7px; margin-right: 4px; border-radius: 50%; background: var(--text-muted); animation: ia-bounce 1.2s infinite; }
			.ia-loader span:nth-child(2) { animation-delay: 0.15s; }
			.ia-loader span:nth-child(3) { animation-delay: 0.3s; }
			@keyframes ia-bounce { 0%, 60%, 100% { transform: translateY(0); opacity: 0.4; } 30% { transform: translateY(-5px); opacity: 1; } }
			#ia-sugerencias { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
			.ia-sugeridas { margin-top: 10px; }
			.ia-sugeridas-intro { font-size: 12px; color: var(--text-muted); margin-bottom: 6px; }
			.ia-sugeridas-msg { display: flex; flex-wrap: wrap; gap: 6px; }
			.ia-calificar { margin-top: 8px; display: flex; justify-content: flex-end; align-items: center; gap: 8px; font-size: 12px; }
			.ia-calificar a { cursor: pointer; }
			.ia-calificar .ia-cal-bien { color: var(--green-600, #2e7d32); font-weight: 600; }
			.ia-calificar .ia-cal-mal { color: var(--red-600, #c62828); font-weight: 600; }
			.ia-calificar-opciones { display: flex; gap: 8px; margin-bottom: 8px; }
			.ia-chip { cursor: pointer; font-size: 12px; padding: 4px 10px; border: 1px solid var(--border-color); border-radius: 14px; background: var(--card-bg); color: var(--text-color); }
			.ia-chip:hover { background: var(--bg-light-gray); }
			#ia-periodo-bar { font-size: 12px; color: var(--text-muted); margin-bottom: 6px; }
			#ia-periodo-row { display: flex; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
			#ia-periodo-row label { margin: 0; font-size: 12px; color: var(--text-muted); }
			#ia-periodo { width: auto; min-width: 230px; }
			#ia-periodo-fechas { display: none; align-items: center; gap: 4px; }
			#ia-periodo-fechas input { width: auto; }
			#ia-periodo-rango { font-size: 12px; color: var(--text-muted); }
			.ia-chart { margin-top: 8px; }
			.ia-tokens-badge { margin: 0 8px 0 0; cursor: pointer; white-space: nowrap; }
			.ia-total-row { font-weight: 600; border-top: 2px solid var(--border-color); }
			.ia-metodologia { margin-top: 8px; padding-top: 6px; border-top: 1px dashed var(--border-color); font-size: 12px; color: var(--text-muted); }
		.ia-bloque-compuesto { margin: 10px 0; }
		.ia-bloque-titulo { font-weight: 600; margin-bottom: 4px; }
			.ia-supuestos, .ia-alternativas, .ia-parcial { margin-top: 8px; font-size: 12px; color: var(--text-muted); }
			.ia-supuestos-titulo, .ia-alternativas-titulo { font-weight: 600; color: var(--text-color); margin-bottom: 3px; }
			.ia-supuestos ul { margin: 0 0 0 18px; padding: 0; }
			.ia-alternativas { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
			.ia-alternativas-titulo { width: 100%; }
			.ia-aclaracion-intro { font-size: 12px; color: var(--text-muted); margin-bottom: 4px; }
			.ia-chip-aclaracion { border-color: var(--primary); }
			.ia-parcial { color: var(--orange-600, #c77700); }
			.ia-metodologia details { margin-top: 4px; }
			.ia-metodologia details > summary { cursor: pointer; color: var(--text-muted); user-select: none; }
			.ia-met-cuerpo { margin-top: 6px; color: var(--text-color); }
			.ia-met-seccion { margin-bottom: 8px; }
			.ia-met-seccion h6 { margin: 0 0 3px; font-size: 12px; font-weight: 600; }
			.ia-met-seccion ul { margin: 0 0 0 18px; padding: 0; }
			.ia-met-seccion table { width: 100%; border-collapse: collapse; font-size: 11px; }
			.ia-met-seccion th, .ia-met-seccion td { border: 1px solid var(--border-color); padding: 2px 6px; text-align: left; vertical-align: top; }
			.ia-metodologia pre { white-space: pre-wrap; word-break: break-word; max-height: 220px; overflow: auto; background: var(--bg-light-gray); padding: 6px; border-radius: 4px; color: var(--text-color); }
			.ia-met-def { border-bottom: 1px dotted var(--text-muted); cursor: help; }
			.ia-met-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
			.ia-traz-tabla { width: 100%; border-collapse: collapse; font-size: 11px; margin-top: 4px; }
			.ia-traz-tabla th, .ia-traz-tabla td { border: 1px solid var(--border-color); padding: 3px 6px; text-align: left; vertical-align: top; }
			#ia-drill-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; margin: 2px 0 4px; font-size: 12px; }
			.ia-drill-chip { cursor: pointer; border: 1px solid var(--border-color); border-radius: 12px; background: var(--card-bg); color: var(--primary); padding: 2px 8px; font-size: 11px; }
			.ia-drill-chip:hover { background: var(--bg-light-gray); }
			.ia-drill-chip.ia-drill-current { cursor: default; color: var(--text-color); font-weight: 600; background: var(--bg-light-gray); }
			.ia-drill-sep { color: var(--text-muted); font-size: 12px; }
			.ia-drill-current { color: var(--text-muted); font-size: 11px; margin-left: 2px; }
			#ia-bienvenida { border: 1px solid var(--border-color); border-radius: 8px; background: var(--card-bg); padding: 12px 14px; margin-bottom: 10px; }
			#ia-bienvenida h5 { margin: 0 0 6px; font-size: 15px; }
			#ia-bienvenida p { margin: 0 0 8px; color: var(--text-muted); font-size: 12px; }
			#ia-bienvenida .ia-bienvenida-ejemplos { display: flex; flex-wrap: wrap; gap: 6px; }
			.ia-siguientes-pasos { margin-top: 10px; display: flex; flex-direction: column; gap: 6px; }
			.ia-accion-grupo { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
			.ia-accion-grupo-titulo { font-size: 11px; color: var(--text-muted); min-width: 76px; }
			.ia-tbl td.ia-drill { cursor: pointer; color: var(--primary); text-decoration: underline dotted; }
			.ia-sugerencia-analisis { margin-top: 8px; padding: 6px 8px; border-left: 3px solid var(--primary); border-radius: 4px; background: var(--bg-light-gray); font-size: 12px; color: var(--text-color); display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
			.ia-sugerencia-analisis .ia-chip { white-space: normal; text-align: left; }
			.ia-sugeridas-ocultar { margin-left: 8px; font-size: 11px; color: var(--text-muted); cursor: pointer; text-decoration: underline; }
		</style>
		<div id="ia-app">
			<div id="ia-side">
				<button id="ia-nueva" class="btn btn-primary btn-sm btn-block">+ Nueva conversación</button>
				<div style="margin:8px 0; display:flex; gap:4px">
					<button id="ia-tab-chat" class="btn btn-primary btn-xs">Chat</button>
					<button id="ia-tab-rep" class="btn btn-default btn-xs">Reportes</button>
				</div>
				<div id="ia-lista"></div>
			</div>
			<div id="ia-main">
				<div id="ia-universo-bar" style="display:none; margin-bottom:6px">
					<span class="label label-info" id="ia-universo-txt"></span>
					<button id="ia-universo-cambiar" class="btn btn-default btn-xs">Cambiar</button>
				</div>
				<div id="ia-periodo-bar" style="display:none"
					title="Desde la fecha de creación más antigua de las piezas hasta su última actualización.">
					<span id="ia-periodo-txt"></span>
				</div>
				<div id="ia-drill-bar" style="display:none"></div>
				<div id="ia-bienvenida" style="display:none"></div>
				<div id="ia-msgs"></div>
				<div id="ia-sugerencias"></div>
				<div id="ia-periodo-row" style="display:none">
					<label for="ia-periodo">Período</label>
					<select id="ia-periodo" class="form-control input-xs"></select>
					<span id="ia-periodo-fechas">
						<input type="date" id="ia-periodo-desde" class="form-control input-xs">
						<span>a</span>
						<input type="date" id="ia-periodo-hasta" class="form-control input-xs">
					</span>
					<span id="ia-periodo-rango"></span>
				</div>
				<div id="ia-input-row">
					<input id="ia-pregunta" class="form-control" placeholder="Pregunta sobre piezas, recolecciones o talleres...">
					<button id="ia-enviar" class="btn btn-primary">Enviar</button>
				</div>
			</div>
		</div>
	`).appendTo(page.body);

	const $msgs = page.body.find("#ia-msgs");
	const $lista = page.body.find("#ia-lista");
	const $input = page.body.find("#ia-pregunta");
	const $tokensBadge = $("<button>").attr({
		type: "button",
		title: "Tokens utilizados en el mes en curso. Clic para ver el detalle.",
		"aria-label": "Ver tokens utilizados",
	}).addClass("btn btn-default btn-sm ia-tokens-badge").text("Tokens utilizados: …");
	page.page_actions.prepend($tokensBadge);

	function formatoNumero(n) {
		return new Intl.NumberFormat("es-MX").format(Number(n) || 0);
	}

	function cargarTokens() {
		frappe.call(API + ".tokens_uso", { periodo: "este_mes" }).then((r) => {
			const d = r.message || {};
			if (!d.ok) return $tokensBadge.hide();
			$tokensBadge.text("Tokens utilizados: " + formatoNumero(d.total)).attr(
				"title",
				`Tokens utilizados en el mes en curso (${d.rango_texto || ""}). Clic para ver el detalle.`
			).show();
		}).catch(() => $tokensBadge.hide());
	}

	$tokensBadge.on("click", () => frappe.set_route("tokens-ia"));

	const esc = (s) => String(s == null ? "" : s);

	function textoCobertura(cob) {
		if (typeof cob === "string") return cob;
		if (cob && cob.texto) return cob.texto;
		// Sin campos con datos incompletos no hay nada que avisar. Antes, una
		// respuesta de efectividad (que llega con cobertura vacía, {}) pintaba
		// "Sin datos en el alcance de tu aseguradora." debajo de una tabla con
		// cifras (conversación pe2dfdlc6a).
		if (!cob || !cob.universo) return "";
		const bajos = Object.entries(cob.campos || {}).filter(([, d]) => (d.pct == null ? 100 : d.pct) < 100);
		if (!bajos.length) return "";
		return bajos
			.map(([campo, d]) => `En ${tituloColumna(campo)}, ${d.pct}% de los registros trae el dato.`)
			.join(" ");
	}

	// El Desk no renderiza Markdown: las tablas del resumen llegaban como texto con
	// pipes y, debajo, se pintaba otra tabla HTML con los alias crudos del
	// resultado. Aquí se convierte el Markdown a HTML (solo respuestas del
	// asistente) y se sanea: lo único que se permite es formato, nunca atributos.
	const ETIQUETAS_OK = new Set([
		"P", "BR", "STRONG", "EM", "B", "I", "UL", "OL", "LI", "HR",
		"TABLE", "THEAD", "TBODY", "TR", "TH", "TD", "CODE", "PRE",
		"H1", "H2", "H3", "H4",
	]);

	function limpiarHtml(html) {
		const cuerpo = new DOMParser().parseFromString("<div>" + html + "</div>", "text/html").body;
		const recorrer = (nodo) => {
			for (const hijo of Array.from(nodo.childNodes)) {
				if (hijo.nodeType === 1) {
					if (!ETIQUETAS_OK.has(hijo.tagName)) {
						recorrer(hijo);
						hijo.replaceWith(...Array.from(hijo.childNodes));
						continue;
					}
					for (const at of Array.from(hijo.attributes)) hijo.removeAttribute(at.name);
					recorrer(hijo);
				} else if (hijo.nodeType !== 3) {
					hijo.remove();
				}
			}
		};
		recorrer(cuerpo);
		return cuerpo.innerHTML;
	}

	function mdAHtml(texto) {
		if (typeof frappe.markdown !== "function") return null;
		frappe.markdown(""); // crea frappe.md2html si aún no existe
		// Converter propio: activar tablas en el compartido cambiaría el resto del Desk.
		if (!frappe.iaMd2html && frappe.md2html && frappe.md2html.constructor) {
			frappe.iaMd2html = new frappe.md2html.constructor();
			frappe.iaMd2html.setOption("tables", true);
			frappe.iaMd2html.setOption("breaks", true);
		}
		if (frappe.iaMd2html) return frappe.iaMd2html.makeHtml(texto || "");
		return frappe.markdown(texto || "");
	}

	// ¿La respuesta ya trae una tabla en Markdown? Entonces no hay que añadir
	// además la tabla HTML del resultado: sería la misma cifra dos veces.
	function traeTabla(texto) {
		return /\|\s*:?-{3,}/.test(texto || "");
	}

	// Encabezados de tabla sin guiones bajos. El resultado crudo trae los
	// nombres del esquema (id_taller, valor_pendientes); se muestran legibles
	// sin tocar las columnas que usa el gráfico.
	const NOMBRES_COLUMNA = {
		id_plaza: "Plaza",
		plaza: "Plaza",
		id_taller: "Taller",
		taller_asignado: "Taller",
		parte_pieza: "Tipo de pieza",
		region_pais: "Región",
		region: "Región",
		tipo_carga: "Tipo CDR",
		tipo: "Submarca",
		modelo: "Modelo",
		marca: "Marca",
		siniestro: "Siniestro",
		id_estatus: "Estatus",
		estadolocalidad: "Estado",
		pais_origen: "País de origen",
		estado: "Estado",
		fechaingreso: "Fecha de ingreso",
		fecha_hora_recoleccion: "Fecha de recolección",
		fecha_inicio: "Fecha de inicio",
		fecha_completado: "Fecha de completado",
		preciovale: "Valor",
	};

	function tituloColumna(c) {
		const clave = String(c || "");
		const nombre = NOMBRES_COLUMNA[clave.toLowerCase()];
		if (nombre) return nombre;
		const texto = clave.replace(/_/g, " ").trim();
		return texto ? texto.charAt(0).toUpperCase() + texto.slice(1) : clave;
	}

	// Una sola celda (una cifra) no necesita tabla: la frase ya la dice.
	function esCifraUnica(tabla) {
		if (!tabla) return false;
		const filas = tabla.filas || [];
		const columnas = tabla.columnas || [];
		if (filas.length !== 1 || columnas.length !== 1) return false;
		const valor = filas[0][0];
		// Un nombre (listado de una sola fila) sí se muestra en tabla; una cifra
		// ("15 piezas") no necesita el cuadro de una casilla.
		if (typeof valor === "number") return true;
		return /^\s*\$?\s*-?[\d.,]+\s*%?\s*$/.test(String(valor == null ? "" : valor));
	}

	// Filas de una tabla Markdown en el texto del modelo (sin encabezado ni
	// separador). Sirve para detectar si el modelo recortó el resultado.
	function filasDeTablaTexto(texto) {
		const lineas = String(texto || "")
			.split("\n")
			.filter((l) => /^\s*\|/.test(l));
		return Math.max(0, lineas.length - 2);
	}

	// Columnas de la primera línea de tabla Markdown del modelo.
	function columnasDeTablaTexto(texto) {
		const linea = String(texto || "")
			.split("\n")
			.find((l) => /^\s*\|/.test(l));
		if (!linea) return 0;
		return Math.max(0, linea.split("|").length - 2);
	}

	// --- Gráficas ---------------------------------------------------------
	// El tipo y los ejes los elige el usuario; la app los propone leyendo la
	// tabla (primera columna no numérica como X, medidas como Y). La config se
	// guarda en `m.grafico` y viaja con el reporte, así el reporte reabre con
	// su gráfica y no depende del criterio del modelo.
	const TIPOS_GRAFICA = [
		{ valor: "bar", etiqueta: "Barras" },
		{ valor: "bar_stacked", etiqueta: "Barras apiladas" },
		{ valor: "line", etiqueta: "Líneas" },
		{ valor: "pie", etiqueta: "Pastel" },
		{ valor: "donut", etiqueta: "Anillo" },
	];
	const TIPO_GRAFICA_LEGADO = { bar: "bar", line: "line", pie: "pie", donut: "donut" };

	// Un valor numérico (admite "$1,234.50" y "50.0%"). Texto, fechas o null
	// devuelven null: así se distingue la medida de la dimensión.
	function numeroDe(valor) {
		if (typeof valor === "number") return isFinite(valor) ? valor : null;
		if (valor === null || valor === undefined) return null;
		const limpio = String(valor).trim().replace(/\s/g, "").replace(/^\$/, "")
			.replace(/,/g, "").replace(/%$/, "");
		if (!/^-?\d+(\.\d+)?$/.test(limpio)) return null;
		return Number(limpio);
	}

	function columnaEsNumero(tabla, indice) {
		let con_dato = 0;
		for (const fila of (tabla && tabla.filas) || []) {
			const valor = fila[indice];
			if (valor === null || valor === undefined || valor === "") continue;
			if (numeroDe(valor) === null) return false;
			con_dato++;
		}
		return con_dato > 0;
	}


	// Construye la fila agregada sin modificar los datos originales (que también
	// alimentan gráficas y reportes). Las columnas con cualquier texto quedan
	// fuera de la suma; los porcentajes se consideran numéricos igual que para
	// las gráficas.


	// Propuesta inicial: la primera columna de texto es el eje X y la primera
	// medida el eje Y. Si el spec trae un render_chart, manda eso (el modelo ya
	// había elegido qué graficar). Sin ninguna columna de texto (una fila de
	// medidas sueltas, ej. pendientes y valor), cada columna es una categoría.
	function sugerirGrafica(tabla, spec) {
		const columnas = (tabla && tabla.columnas) || [];
		if (!columnas.length || !(tabla.filas || []).length) return null;
		const numericas = columnas.filter((c, i) => columnaEsNumero(tabla, i));
		if (!numericas.length) return null;
		const categoricas = columnas.filter((c) => !numericas.includes(c));
		let x = categoricas.length ? categoricas[0] : "__columnas__";
		let y = x === "__columnas__" ? numericas.slice() : [numericas[0]];
		let tipo = "bar";
		const rc = spec && spec.render_chart;
		if (rc && columnas.includes(rc.x) && columnas.includes(rc.y)) {
			x = rc.x;
			y = [rc.y];
			tipo = TIPO_GRAFICA_LEGADO[String(rc.type || "").toLowerCase()] || "bar";
		}
		return { tipo, x, y };
	}

	function tituloGrafica(cfg) {
		if (cfg && cfg.titulo) return cfg.titulo;
		if (!cfg) return "Gráfica";
		if (cfg.x === "__columnas__") return "Medidas";
		const medida = (cfg.y || []).map(tituloColumna).join(" y ");
		return medida ? `${medida} por ${tituloColumna(cfg.x)}` : "Gráfica";
	}

	// Acepta la forma nueva ({tipo, x, y, titulo}) y la vieja ({type,
	// labels, values}) que guardaron los reportes anteriores.
	function normalizarGrafico(cfg) {
		if (!cfg) return null;
		let tipo = String(cfg.tipo || cfg.type || "").toLowerCase();
		if (!TIPOS_GRAFICA.some((t) => t.valor === tipo)) {
			tipo = TIPO_GRAFICA_LEGADO[tipo] || "bar";
		}
		let y = cfg.y;
		if (typeof y === "string") y = [y];
		y = (y || []).filter(Boolean);
		const datasets = Array.isArray(cfg.datasets)
			? cfg.datasets
			: (Array.isArray(cfg.values) ? [{ name: "", values: cfg.values }] : null);
		return {
			tipo,
			x: cfg.x || "",
			y,
			titulo: cfg.titulo || cfg.title || "",
			labels: Array.isArray(cfg.labels) ? cfg.labels : null,
			datasets,
		};
	}

	function datosDeGrafico(tabla, cfg) {
		if (cfg.labels && cfg.datasets) return { labels: cfg.labels, datasets: cfg.datasets };
		const columnas = (tabla && tabla.columnas) || [];
		const filas = (tabla && tabla.filas) || [];
		if (!filas.length) return { labels: [], datasets: [] };
		if (cfg.x === "__columnas__") {
			const medidas = (cfg.y && cfg.y.length
				? cfg.y
				: columnas.filter((c, i) => columnaEsNumero(tabla, i))
			).filter((c) => columnas.includes(c));
			return {
				labels: medidas.map(tituloColumna),
				datasets: [{
					name: "",
					values: medidas.map((c) => numeroDe(filas[0][columnas.indexOf(c)]) || 0),
				}],
			};
		}
		const xi = columnas.indexOf(cfg.x);
		const y = (cfg.y || []).filter((c) => columnas.includes(c));
		if (xi < 0 || !y.length) return { labels: [], datasets: [] };
		return {
			labels: filas.map((f) => esc(f[xi])),
			datasets: y.map((c) => {
				const yi = columnas.indexOf(c);
				return { name: tituloColumna(c), values: filas.map((f) => numeroDe(f[yi]) || 0) };
			}),
		};
	}

	function pintarGrafico(i) {
		const m = mensajes[i];
		const cfg = normalizarGrafico(m && m.grafico);
		if (!cfg) return false;
		const datos = datosDeGrafico(m.tabla, cfg);
		if (!datos.labels.length || !datos.datasets.length) return false;
		let $cont = page.body.find("#chart-" + i);
		if (!$cont.length) $cont = $("<div>").attr("id", "chart-" + i).appendTo($msgs);
		$cont.addClass("ia-chart").empty();
		let datasets = datos.datasets;
		const tipo = cfg.tipo === "bar_stacked" ? "bar" : cfg.tipo;
		if ((tipo === "pie" || tipo === "donut") && datasets.length > 1) {
			datasets = datasets.slice(0, 1);
		}
		// El lienzo va en su propio div: así el botón de guardar queda debajo
		// del gráfico y no lo borra el constructor de frappe.Chart.
		const $lienzo = $("<div>").appendTo($cont);
		new frappe.Chart($lienzo.get(0), {
			data: { labels: datos.labels, datasets },
			type: tipo,
			title: tituloGrafica(cfg),
			height: 300,
			barOptions: { stacked: cfg.tipo === "bar_stacked" ? 1 : 0 },
		});
		// Si la gráfica no se guardó al generarla (o si se cambió), el usuario
		// puede guardarla aquí: mismo popup de título que las tablas.
		if (!m.grafico_guardado) {
			$("<div>").addClass("ia-actions ia-chart-save").appendTo($cont)
				.append(
					$("<button>").addClass("btn btn-default btn-xs").text("Guardar gráfica")
						.on("click", () => guardarReporte(i))
				);
		}
		return true;
	}

	function actualizarBotonGrafica(i) {
		const m = mensajes[i];
		if (!m || !m.grafico || !m.grafico_guardado) return;
		page.body.find("#chart-" + i).find(".ia-chart-save").remove();
	}

	function firmaGrafico(cfg) {
		if (!cfg) return "";
		return [cfg.tipo, cfg.x, (cfg.y || []).join(","), cfg.titulo].join("|");
	}

	function preguntarGrafica(i) {
		const m = mensajes[i];
		if (!m || !m.tabla) return;
		const sugerida = sugerirGrafica(m.tabla, m.spec);
		if (!sugerida) {
			frappe.msgprint("Esta respuesta no tiene columnas numéricas para graficar.");
			return;
		}
		const columnas = m.tabla.columnas;
		const numericas = columnas.filter((c, idx) => columnaEsNumero(m.tabla, idx));
		const opcionesX = columnas.map((c) => ({ label: tituloColumna(c), value: c }));
		if (numericas.length === columnas.length) {
			opcionesX.push({ label: "Cada columna (medidas)", value: "__columnas__" });
		}
		const opcionesY = numericas.map((c) => ({
			label: tituloColumna(c),
			value: c,
			checked: sugerida.y.includes(c),
		}));
		const d = new frappe.ui.Dialog({
			title: "Configurar gráfica",
			fields: [
				{
					fieldname: "tipo",
					fieldtype: "Select",
					label: "Tipo de gráfica",
					options: TIPOS_GRAFICA.map((t) => ({ label: t.etiqueta, value: t.valor })),
					default: sugerida.tipo,
					reqd: 1,
				},
				{
					fieldname: "x",
					fieldtype: "Select",
					label: "Eje X (categorías)",
					options: opcionesX,
					default: sugerida.x,
					reqd: 1,
				},
				{
					fieldname: "y",
					fieldtype: "MultiCheck",
					label: "Eje Y (valores)",
					options: opcionesY,
					columns: 2,
					sort_options: false,
					reqd: 1,
				},
				{
					fieldname: "titulo",
					fieldtype: "Data",
					label: "Título",
					default: tituloGrafica(sugerida),
				},
				{
					fieldname: "guardar",
					fieldtype: "Check",
					label: "Guardar también en Reportes",
					default: 0,
				},
				{
					fieldname: "ayuda",
					fieldtype: "HTML",
					options:
						'<p class="text-muted small">Barras apiladas suma las columnas del eje Y. Pastel y Anillo usan solo la primera.</p>',
				},
			],
			primary_action_label: "Graficar",
			primary_action(vals) {
				const y = Array.isArray(vals.y) ? vals.y : (vals.y ? [vals.y] : []);
				if (!y.length) {
					frappe.msgprint("Elige al menos una columna del eje Y.");
					return;
				}
				const cfg = normalizarGrafico({
					tipo: vals.tipo,
					x: vals.x,
					y,
					titulo: String(vals.titulo || "").trim() || tituloGrafica({ x: vals.x, y }),
				});
				// Una gráfica distinta a la que ya estaba es una nueva: si la
				// anterior se había guardado, esta vuelve a necesitar guardarse.
				if (firmaGrafico(cfg) !== firmaGrafico(m.grafico)) m.grafico_guardado = false;
				m.grafico = cfg;
				if (!pintarGrafico(i)) {
					m.grafico = null;
					frappe.msgprint("No se pudo dibujar la gráfica con esas columnas.");
					return;
				}
				d.hide();
				if (Number(vals.guardar)) guardarReporte(i, m.grafico.titulo);
			},
		});
		d.show();
	}

	function addMsg(rol, contenido) {
		const div = $("<div>").addClass("ia-msg " + (rol === "usuario" ? "ia-user" : "ia-bot"));
		const cuerpo = $("<div>").addClass("ia-pre");
		const html = rol === "usuario" ? null : mdAHtml(contenido);
		if (html) {
			cuerpo.addClass("ia-md").html(limpiarHtml(html));
		}
		else cuerpo.text(contenido);
		cuerpo.appendTo(div);
		div.appendTo($msgs);
		$msgs.scrollTop($msgs[0].scrollHeight);
		return div;
	}

	function normalizarTexto(s) {
		return String(s == null ? "" : s)
			.normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim().toLowerCase();
	}

	function definicionColumna(m, col) {
		const met = m && m.metodologia;
		const defs = met && met.definiciones;
		if (!defs) return null;
		if (defs[col]) return defs[col];
		const titulo = tituloColumna(col);
		if (defs[titulo]) return defs[titulo];
		const buscado = normalizarTexto(col);
		const buscadoTitulo = normalizarTexto(titulo);
		let hallado = null;
		Object.entries(defs).forEach(([clave, valor]) => {
			if (hallado) return;
			const k = normalizarTexto(clave);
			if (k === buscado || k === buscadoTitulo) hallado = valor;
		});
		return hallado;
	}

	function seccionMetodologia(contenedor, titulo, constructor) {
		const sec = $("<div>").addClass("ia-met-seccion").appendTo(contenedor);
		$("<h6>").text(titulo).appendTo(sec);
		constructor(sec);
		return sec;
	}

	function agregarListaMetodologia(sec, items) {
		const ul = $("<ul>").appendTo(sec);
		(items || []).forEach((item) => $("<li>").text(String(item)).appendTo(ul));
	}

	function exportarCSV(i) {
		const m = mensajes[i];
		if (!m || !m.tabla || !m.tabla.columnas) return;
		const escCSV = (v) => {
			const texto = v == null ? "" : String(v);
			return /[",\n\r]/.test(texto) ? '"' + texto.replace(/"/g, '""') + '"' : texto;
		};
		const lineas = [];
		lineas.push(m.tabla.columnas.map(escCSV).join(","));
		(m.tabla.filas || []).forEach((fila) => lineas.push((fila || []).map(escCSV).join(",")));
		if (m.tabla.fila_total && m.tabla.fila_total.length) {
			lineas.push((m.tabla.fila_total || []).map(escCSV).join(","));
		}
		const contenido = "\ufeff" + lineas.join("\r\n");
		const blob = new Blob([contenido], { type: "text/csv;charset=utf-8;" });
		const url = URL.createObjectURL(blob);
		const a = document.createElement("a");
		const met = m.metodologia;
		const base = (met && met.titulo ? met.titulo : "respuesta_asistente_ia")
			.replace(/[^\w\-]+/g, "_").slice(0, 60).toLowerCase();
		a.href = url;
		a.download = base + ".csv";
		document.body.appendChild(a);
		a.click();
		document.body.removeChild(a);
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}

	function tablaHtmlSimple(tabla) {
		const cont = $("<div>");
		if (!tabla || !tabla.columnas || !tabla.columnas.length) {
			$("<div>").addClass("text-muted").text("Sin tabla.").appendTo(cont);
			return cont;
		}
		const t = $("<table>").addClass("ia-traz-tabla").appendTo(cont);
		const trh = $("<tr>").appendTo($("<thead>").appendTo(t));
		tabla.columnas.forEach((c) => $("<th>").text(tituloColumna(c)).appendTo(trh));
		const tb = $("<tbody>").appendTo(t);
		(tabla.filas || []).forEach((fila) => {
			const tr = $("<tr>").appendTo(tb);
			(fila || []).forEach((v) => $("<td>").text(esc(v)).appendTo(tr));
		});
		if (tabla.fila_total && tabla.fila_total.length) {
			const tr = $("<tr>").addClass("ia-total-row").appendTo(tb);
			tabla.fila_total.forEach((v) => $("<td>").text(esc(v)).appendTo(tr));
		}
		return cont;
	}

	function verTrazabilidad(i) {
		const m = mensajes[i];
		if (!m || !m.mensaje_id || !state.conv) {
			frappe.msgprint("Esta respuesta no tiene trazabilidad guardada.");
			return;
		}
		frappe.call(API + ".trazabilidad_mensaje", {
			conversacion: state.conv,
			mensaje_id: m.mensaje_id,
		}).then((r) => {
			const d = (r && r.message) || {};
			if (!d.ok) {
				frappe.msgprint(d.mensaje || "No se pudo obtener la trazabilidad.");
				return;
			}
			const dialog = new frappe.ui.Dialog({
				title: "Trazabilidad de la respuesta",
				size: "large",
				fields: [{ fieldtype: "HTML", fieldname: "contenido" }],
			});
			const cont = dialog.fields_dict.contenido.$wrapper.empty();
			const met = d.metodologia || {};
			seccionMetodologia(cont, "Datos del turno", (sec) => {
				const items = [
					"Pregunta: " + (d.pregunta || ""),
					"Mensaje ID: " + (d.mensaje_id || ""),
					"Consulta ID: " + (d.consulta_id || "—"),
					"Fecha: " + (d.fecha_hora || ""),
					"Universo: " + (d.universo || ""),
					"Versión metodología: " + (d.version_metodologia || met.version || ""),
					"Modo: " + ((met.verificacion && met.verificacion.modo) || met.modo_respuesta || ""),
					"Verificación: " + ((met.verificacion && met.verificacion.estado) || ""),
				];
				agregarListaMetodologia(sec, items);
			});
			if (met.consulta) {
				seccionMetodologia(cont, "Consulta estructurada", (sec) => {
					$("<pre>").text(JSON.stringify(met.consulta, null, 2)).appendTo(sec);
				});
			}
			if ((d.logs || []).length) {
				seccionMetodologia(cont, "Bitácora del turno", (sec) => {
					const t = $("<table>").addClass("ia-traz-tabla").appendTo(sec);
					const cols = d.admin
						? ["operacion", "estado", "verificacion", "proveedor", "modelo", "tokens_entrada", "tokens_salida", "latencia_ms", "latencia_total_ms", "error"]
						: ["operacion", "estado", "verificacion", "latencia_ms"];
					const trh = $("<tr>").appendTo($("<thead>").appendTo(t));
					cols.forEach((c) => $("<th>").text(c).appendTo(trh));
					const tb = $("<tbody>").appendTo(t);
					d.logs.forEach((row) => {
						const tr = $("<tr>").appendTo(tb);
						cols.forEach((c) => {
							let val = row[c];
							if (typeof val === "boolean") val = val ? "Sí" : "No";
							$("<td>").text(val == null ? "" : String(val)).appendTo(tr);
						});
					});
				});
			}
			if (d.admin && d.sql_preview && d.sql_preview.length) {
				seccionMetodologia(cont, "SQL de auditoría (admin)", (sec) => {
					d.sql_preview.forEach((q) => {
						$("<div>").addClass("small").text(q.etiqueta || "Consulta").appendTo(sec);
						$("<pre>").text(q.sql || "").appendTo(sec);
						if (q.parametros && q.parametros.length) {
							$("<pre>").text("Parámetros: " + JSON.stringify(q.parametros)).appendTo(sec);
						}
					});
				});
			}
			dialog.show();
		});
	}

	function recalcularRespuesta(i) {
		const m = mensajes[i];
		if (!m || !m.mensaje_id || !state.conv) {
			frappe.msgprint("Esta respuesta no se puede recalcular.");
			return;
		}
		frappe.call(API + ".recalcular_mensaje", {
			conversacion: state.conv,
			mensaje_id: m.mensaje_id,
		}).then((r) => {
			const d = (r && r.message) || {};
			if (!d.ok) {
				frappe.msgprint(d.mensaje || "No se pudo recalcular la respuesta.");
				return;
			}
			const dialog = new frappe.ui.Dialog({
				title: "Recalcular respuesta",
				size: "large",
				fields: [{ fieldtype: "HTML", fieldname: "contenido" }],
			});
			const cont = dialog.fields_dict.contenido.$wrapper.empty();
			const etiqueta = d.coincide ? "Coincide con la respuesta original" : "Los datos cambiaron";
			$("<div>").addClass(d.coincide ? "alert alert-success" : "alert alert-warning")
				.text(d.mensaje || etiqueta).appendTo(cont);
			seccionMetodologia(cont, "Respuesta original (snapshot)", (sec) => {
				sec.append(tablaHtmlSimple(d.original));
			});
			seccionMetodologia(cont, "Re-ejecución actual", (sec) => {
				sec.append(tablaHtmlSimple(d.actual));
			});
			dialog.show();
		});
	}

	function addBloqueMetodologia(div, m) {
		// La misma ficha "Cómo se calculó" se muestra a todos los usuarios
		// (decisión del dueño, 2026-12-17): administrador y usuarios de
		// aseguradora ven la misma metodología.
		const met = m && m.metodologia;
		if (!met) return;
		const bloque = $("<div>").addClass("ia-metodologia").appendTo(div);
		// Los chips de trazabilidad (orden, filas, período, universo, frescura,
		// verificación y filtros) se retiraron de la app (dueño, 2026-12-17):
		// la información sigue disponible dentro de "Cómo se calculó".
		const details = $("<details>").appendTo(bloque);
		$("<summary>").text("Cómo se calculó").appendTo(details);
		const cuerpo = $("<div>").addClass("ia-met-cuerpo").appendTo(details);

		seccionMetodologia(cuerpo, "Pregunta e interpretación", (sec) => {
			agregarListaMetodologia(sec, [
				"Pregunta original: " + (met.pregunta_original || ""),
				(met.pregunta_interpretada ? "Pregunta interpretada: " + met.pregunta_interpretada : "Pregunta interpretada: igual a la original"),
				"Intención: " + (met.intencion || ""),
				"Modo de respuesta: " + (met.modo_respuesta || ""),
				"Presentación: " + (met.presentacion || ""),
			]);
		});
		seccionMetodologia(cuerpo, "Período, universo y frescura", (sec) => {
			const items = [
				"Período: " + ((met.periodo && met.periodo.texto) || "—"),
				"Universo: " + (met.universo || "—"),
			];
			if (met.periodo && (met.periodo.desde || met.periodo.hasta)) {
				items.push(`Rango exacto: ${met.periodo.desde || ""} a ${met.periodo.hasta || ""}`);
			}
			if (met.frescura) {
				if (met.frescura.desde_texto || met.frescura.hasta_texto) {
					items.push(`Información disponible: del ${met.frescura.desde_texto || ""} al ${met.frescura.hasta_texto || ""}`);
				}
				if (met.frescura.ultima_sincronizacion) {
					items.push("Última sincronización: " + met.frescura.ultima_sincronizacion);
				}
			}
			agregarListaMetodologia(sec, items);
		});
		const defs = met.definiciones || {};
		if (Object.keys(defs).length) {
			seccionMetodologia(cuerpo, "Definiciones de columnas", (sec) => {
				const t = $("<table>").appendTo(sec);
				const trh = $("<tr>").appendTo($("<thead>").appendTo(t));
				$("<th>").text("Columna").appendTo(trh);
				$("<th>").text("Definición").appendTo(trh);
				const tb = $("<tbody>").appendTo(t);
				Object.entries(defs).forEach(([col, info]) => {
					const tr = $("<tr>").appendTo(tb);
					$("<td>").text(col).appendTo(tr);
					$("<td>").text((info && info.definicion) || "").appendTo(tr);
				});
			});
		}
		if (met.filtros && met.filtros.length) {
			seccionMetodologia(cuerpo, "Filtros aplicados", (sec) => {
				agregarListaMetodologia(sec, met.filtros.map((f) => f.texto));
			});
		}
		if (met.orden && (met.orden.texto || met.limite)) {
			seccionMetodologia(cuerpo, "Orden y límite", (sec) => {
				agregarListaMetodologia(sec, [
					"Orden: " + ((met.orden && met.orden.texto) || "sin orden explícito"),
					"Límite: " + (met.limite == null ? "sin límite" : met.limite),
					"Filas mostradas: " + (met.mostradas == null ? "—" : met.mostradas)
						+ (met.total_filas && met.total_filas > met.mostradas ? " de " + met.total_filas : ""),
				]);
			});
		}
		if (met.supuestos && met.supuestos.length) {
			seccionMetodologia(cuerpo, "Supuestos y notas", (sec) => {
				agregarListaMetodologia(sec, met.supuestos);
			});
		}
		if (met.proyeccion) {
			seccionMetodologia(cuerpo, "Proyección de salida", (sec) => {
				const p = met.proyeccion || {};
				const items = [];
				if (p.canonica) items.push("Proyección canónica automática del resumen.");
				items.push("Columnas pedidas: " + ((p.pedida || []).join(", ") || "no explícitas"));
				items.push("Columnas expandidas: " + ((p.expandida || []).join(", ") || "—"));
				items.push("Columnas producidas: " + ((p.producida || []).join(", ") || "—"));
				if (p.validacion) {
					items.push("Validación de salida: " + (p.validacion.cumple ? "cumple" : "no cumple"));
				}
				agregarListaMetodologia(sec, items);
			});
		}
		if (met.cobertura && met.cobertura.texto) {
			seccionMetodologia(cuerpo, "Cobertura de datos", (sec) => {
				$("<div>").text(met.cobertura.texto).appendTo(sec);
			});
		}
		if (met.consulta) {
			seccionMetodologia(cuerpo, "Consulta estructurada", (sec) => {
				$("<pre>").text(JSON.stringify(met.consulta, null, 2)).appendTo(sec);
			});
		}
		const acciones = $("<div>").addClass("ia-met-actions").appendTo(cuerpo);
		if (m.mensaje_id && state.conv) {
			$("<button>").addClass("btn btn-default btn-xs").text("Ver trazabilidad")
				.on("click", () => verTrazabilidad(mensajes.indexOf(m))).appendTo(acciones);
			// Recalcular re-ejecuta la consulta guardada con el mismo usuario y
			// alcance; está disponible para el dueño de la conversación.
			$("<button>").addClass("btn btn-default btn-xs").text("Recalcular")
				.on("click", () => recalcularRespuesta(mensajes.indexOf(m))).appendTo(acciones);
		}
		if (met.version) {
			$("<span>").addClass("text-muted small").css("align-self", "center")
				.text("Metodología v" + met.version).appendTo(acciones);
		}
	}

	function addTabla(div, tabla, spec, coberturaTxt, idx, omitirTabla, htmlDespues, mensaje) {
		if (!tabla || !tabla.columnas) return false;
		if (!omitirTabla) {
			const specs = (mensaje && mensaje.spec) || spec || {};
			const dimFields = Array.isArray(specs.group_by) ? specs.group_by : [];
			const dimCols = {};
			tabla.columnas.forEach((c, i) => {
				const tcol = normalizarTexto(tituloColumna(c));
				dimFields.forEach((f) => {
					if (
						normalizarTexto(tituloColumna(f)) === tcol ||
						normalizarTexto(f) === tcol
					) {
						dimCols[i] = f;
					}
				});
			});
			const t = $("<table>").addClass("ia-tbl");
			const thead = $("<thead>").appendTo(t);
			const trh = $("<tr>").appendTo(thead);
			tabla.columnas.forEach((c) => {
				const th = $("<th>").text(tituloColumna(c));
				const def = definicionColumna(mensaje, c);
				if (def && def.definicion) th.addClass("ia-met-def").attr("title", def.definicion);
				th.appendTo(trh);
			});
			const tb = $("<tbody>").appendTo(t);
			// Sin fila de total calculada por el chat: el servidor manda
			// `fila_total` aparte (dueño, 2026-12-07) y aquí solo se pinta. Las
			// gráficas leen `filas`, así que el total no las contamina.
			const todas = tabla.filas || [];
			todas.slice(0, 50).forEach((f) => {
				const tr = $("<tr>").appendTo(tb);
				f.forEach((v, i) => {
					const td = $("<td>").text(esc(v)).appendTo(tr);
					const campo = dimCols[i];
					const valor = String(v == null ? "" : v).trim();
					// Drill-down: clic en una dimensión para filtrar por ese valor.
					// La acción conserva el período y el universo activos.
					if (
						campo && valor &&
						!/^(?:—|sin\s|n\/a|null|-)$/i.test(valor)
					) {
						td.addClass("ia-drill").attr(
							"title",
							"Clic para filtrar por " + tituloColumna(campo) + ": " + valor
						).on("click", () => {
							if (state.cargando) return;
							enviarPregunta(
								"Filtrar " + tituloColumna(campo) + ": " + valor,
								{},
								{ accion_contextual: { tipo: "filtrar", campo, valor } }
							);
						});
					}
				});
			});
			const total = tabla.fila_total;
			if (total && total.length) {
				const tf = $("<tfoot>").appendTo(t);
				const trf = $("<tr>").addClass("ia-total").appendTo(tf);
				total.forEach((v) => $("<td>").text(esc(v)).appendTo(trf));
			}
			t.appendTo(div);
			if (todas.length > 50) {
				$("<div>").addClass("ia-cob").text(`Mostrando 50 de ${todas.length} filas.`).appendTo(div);
			}
		}
		if (htmlDespues) {
			// Lectura analítica después de los datos (dueño, 2026-11-22).
			$(htmlDespues).appendTo(div);
		}
		if (mensaje) addBloqueMetodologia(div, mensaje);
		const acts = $("<div>").addClass("ia-actions").appendTo(div);
		// Toda tabla con datos se puede graficar: el tipo y los ejes se preguntan
		// en el diálogo (antes solo aparecía si el modelo pedía render_chart).
		if (!esCifraUnica(tabla)) {
			$("<button>").addClass("btn btn-default btn-xs").text("Graficar")
				.on("click", () => preguntarGrafica(idx)).appendTo(acts);
		}
		$("<button>").addClass("btn btn-default btn-xs").text("Exportar CSV")
			.on("click", () => exportarCSV(idx)).appendTo(acts);
		$("<button>").addClass("btn btn-default btn-xs").text("Copiar tabla")
			.on("click", () => {
				const lineas = [];
				lineas.push((tabla.columnas || []).map((c) => tituloColumna(c)).join("\t"));
				(tabla.filas || []).forEach((f) => lineas.push((f || []).map((v) => String(v == null ? "" : v)).join("\t")));
				if (tabla.fila_total && tabla.fila_total.length) {
					lineas.push((tabla.fila_total || []).map((v) => String(v == null ? "" : v)).join("\t"));
				}
				const texto = lineas.join("\n");
				if (navigator.clipboard && navigator.clipboard.writeText) {
					navigator.clipboard.writeText(texto).then(
						() => frappe.show_alert({ message: "Tabla copiada.", indicator: "green" }),
						() => frappe.msgprint("No se pudo copiar al portapapeles.")
					);
				} else {
					frappe.msgprint("El navegador no permite copiar automáticamente.");
				}
			}).appendTo(acts);
		$("<button>").addClass("btn btn-default btn-xs").text("Guardar reporte")
			.on("click", () => guardarReporte(idx)).appendTo(acts);
		$("<div>").attr("id", "chart-" + idx).appendTo(div);
		return true;
	}

	function guardarContextoDesde(m) {
		const met = m && m.metodologia;
		if (!met) return;
		const pasos = Array.isArray(m && m.drilldown)
			? m.drilldown
			: (Array.isArray(met.drilldown) ? met.drilldown : []);
		const consulta = met.consulta || {};
		const grupo = Array.isArray(consulta.group_by)
			? consulta.group_by
			: ((m && m.spec && m.spec.group_by) || []);
		state.contexto_actual = {
			periodo: (met.periodo && met.periodo.texto) || "",
			universo: met.universo || (state.universo_nombre || ""),
			filtros: Array.isArray(met.filtros) ? met.filtros : [],
			drilldown: pasos,
			group_by: grupo,
		};
		pintarContexto();
	}

	function pintarDrilldown(ctx) {
		const $bar = page.body.find("#ia-drill-bar");
		$bar.empty();
		if (state.vista !== "chat" || !ctx || !Array.isArray(ctx.drilldown) || !ctx.drilldown.length) {
			$bar.hide();
			return;
		}
		const pasos = ctx.drilldown;
		const actuales = Array.isArray(ctx.group_by) ? ctx.group_by : [];
		const accionNivel = (nivel, texto) => {
			if (state.cargando) return;
			enviarPregunta(texto, {}, {
				accion_contextual: { tipo: "navegar", nivel: nivel },
			});
		};
		const $inicio = $("<button>").attr({
			type: "button",
			title: "Volver al nivel inicial del drill-down",
		}).addClass("ia-drill-chip").text("Inicio")
			.on("click", () => accionNivel(0, "Inicio del drill-down"))
			.appendTo($bar);
		pasos.forEach((paso, i) => {
			const etiqueta = paso.etiqueta || tituloColumna(paso.campo);
			const valor = paso.valor == null ? "" : String(paso.valor);
			const esUltimo = i === pasos.length - 1;
			$("<span>").addClass("ia-drill-sep").text("›").appendTo($bar);
			const $chip = $("<button>").attr("type", "button")
				.addClass("ia-drill-chip")
				.text(`${etiqueta}: ${valor}`)
				.attr(
					"title",
					esUltimo
						? `Nivel actual: ${etiqueta}: ${valor}`
						: `Volver a ${etiqueta}: ${valor}`
				)
				.appendTo($bar);
			if (esUltimo) {
				$chip.addClass("ia-drill-current").prop("disabled", true);
			} else {
				$chip.on("click", () => accionNivel(
					i + 1, `Volver a ${etiqueta}: ${valor}`
				));
			}
		});
		if (actuales.length) {
			$("<span>").addClass("ia-drill-sep").text("›").appendTo($bar);
			$("<span>").addClass("ia-drill-current")
				.text("Por " + actuales.map((c) => tituloColumna(c)).join(" / "))
				.appendTo($bar);
		}
		$bar.show();
	}

	function pintarContexto() {
		// Los chips de filtros/contexto de la parte superior se retiraron de la
		// interfaz (2026-12-20). Se conserva solo la barra de drill-down.
		const ctx = state.vista === "chat" ? state.contexto_actual : null;
		pintarDrilldown(ctx);
	}

	function pintarSupuestosYAlternativas(div, m) {
		if (!m) return;
		const contenido = String(m.contenido || "");
		const supuestos = Array.isArray(m.supuestos)
			? m.supuestos.map((x) => String(x || "").trim()).filter(Boolean)
			: [];
		if (supuestos.length && !/\*\*Supuestos\*\*/i.test(contenido)) {
			const $sup = $("<div>").addClass("ia-supuestos").appendTo(div);
			$("<div>").addClass("ia-supuestos-titulo").text("Supuestos").appendTo($sup);
			const $ul = $("<ul>").appendTo($sup);
			supuestos.forEach((texto) => $("<li>").text(texto).appendTo($ul));
		}
		const alternativas = Array.isArray(m.alternativas)
			? m.alternativas.filter((a) => a && (a.pregunta || a.etiqueta))
			: [];
		if (!alternativas.length) return;
		const yaSugeridas = new Set(
			(Array.isArray(m.sugeridas) ? m.sugeridas : []).map(normalizarTexto)
		);
		const pendientes = alternativas.filter((a) => {
			const texto = String(a.pregunta || a.etiqueta || "").trim();
			return texto && !yaSugeridas.has(normalizarTexto(texto));
		});
		if (!pendientes.length) return;
		const $alt = $("<div>").addClass("ia-alternativas").appendTo(div);
		$("<span>").addClass("ia-alternativas-titulo").text("Otras lecturas:").appendTo($alt);
		pendientes.forEach((a) => {
			const pregunta = String(a.pregunta || a.etiqueta || "").trim();
			$("<button>").attr("type", "button").addClass("ia-chip")
				.text(a.etiqueta || pregunta)
				.attr("title", a.motivo || pregunta)
				.on("click", () => {
					if (state.cargando) return;
					enviarPregunta(pregunta);
				})
				.appendTo($alt);
		});
	}

	function pintarParcial(div, m) {
		if (!m || !m.parcial) return;
		$("<div>").addClass("ia-parcial")
			.text("Respuesta parcial: no se completó todo el turno dentro del presupuesto; puedes acotar la pregunta e intentar de nuevo.")
			.appendTo(div);
	}

	function pintarSiguientesPasos(div, m) {
		const acciones = (Array.isArray(m && m.acciones_contextuales)
			? m.acciones_contextuales
			: []
		).filter((a) => a && (a.etiqueta || a.pregunta));
		const sugeridas = (Array.isArray(m && m.sugeridas) ? m.sugeridas : [])
			.map((texto, idx) => ({ texto, idx }))
			.filter((x) => x.texto);
		const textosAcciones = new Set(acciones.map(
			(a) => normalizarTexto(a.pregunta || a.etiqueta || "")
		));
		if (m && m.sugerencia_analisis && m.sugerencia_analisis.pregunta) {
			textosAcciones.add(normalizarTexto(m.sugerencia_analisis.pregunta));
		}
		const sugeridasVisibles = sugeridas.filter(
			(x) => !textosAcciones.has(normalizarTexto(x.texto))
		);
		const primarias = acciones;
		if (!primarias.length && !sugeridasVisibles.length) return;
		const $bloque = $("<div>").addClass("ia-siguientes-pasos").appendTo(div);
		const ejecutarAccion = (a) => {
			if (state.cargando) return;
			if (a.accion) {
				enviarPregunta(
					a.pregunta || a.etiqueta, {},
					{ accion_contextual: a.accion }
				);
			} else {
				enviarPregunta(a.pregunta || a.etiqueta);
			}
		};
		const grupos = [];
		primarias.forEach((a) => {
			const nombre = a.grupo || "Siguientes pasos";
			let g = grupos.find((x) => x.nombre === nombre);
			if (!g) {
				g = { nombre, items: [] };
				grupos.push(g);
			}
			g.items.push(a);
		});
		grupos.forEach((g) => {
			const $g = $("<div>").addClass("ia-accion-grupo").appendTo($bloque);
			$("<span>").addClass("ia-accion-grupo-titulo").text(g.nombre).appendTo($g);
			g.items.forEach((a) => {
				$("<button>").attr("type", "button")
					.addClass("btn btn-default btn-xs ia-accion-chip")
					.text(a.etiqueta || a.pregunta || "")
					.on("click", () => ejecutarAccion(a))
					.appendTo($g);
			});
		});
		if (sugeridasVisibles.length) {
			const esAclaracion = normalizarTexto(m && m.sugerencias_modo) === "aclaracion";
			if (esAclaracion) {
				$("<div>").addClass("ia-aclaracion-intro")
					.text("Elige una opción para continuar:")
					.appendTo($bloque);
			} else if (m.texto_sugerencias) {
				$("<div>").addClass("ia-sugerencias-intro").text(m.texto_sugerencias).appendTo($bloque);
			}
			const $sug = $("<div>").addClass("ia-sugeridas-msg").appendTo($bloque);
			sugeridasVisibles.forEach(({ texto, idx }) => {
				const $btn = $("<button>")
					.addClass("btn btn-default btn-xs")
					.text(texto)
					.on("click", () => enviarPregunta(texto, {
						sugerencia_id: m.sugerencias_id,
						sugerencia_indice: idx + 1,
						sugerencia_modo: m.sugerencias_modo,
					}))
					.appendTo($sug);
				if (esAclaracion) $btn.addClass("ia-chip-aclaracion");
			});
			$("<span>").addClass("ia-sugeridas-ocultar").text("Ocultar sugerencias")
				.on("click", () => $bloque.hide()).appendTo($bloque);
		}
	}

	function pintarBienvenida() {
		const $b = page.body.find("#ia-bienvenida");
		const mostrar = esChatNuevo() && state.bienvenida;
		$b.empty();
		if (!mostrar) {
			$b.hide();
			return;
		}
		const d = state.bienvenida;
		$("<h5>").text(d.titulo || "Asistente IA").appendTo($b);
		$("<p>").text(d.texto || "").appendTo($b);
		const $e = $("<div>").addClass("ia-bienvenida-ejemplos").appendTo($b);
		(d.ejemplos || []).forEach((t) => {
			$("<button>").attr("type", "button").addClass("ia-chip").text(t)
				.on("click", () => {
					if (state.cargando) return;
					enviarPregunta(t);
				})
				.appendTo($e);
		});
		$b.show();
	}

	function cargarBienvenida() {
		frappe.call(API + ".ayuda_inicio").then((r) => {
			state.bienvenida = r && r.message;
			pintarBienvenida();
		}).catch(() => {});
	}

	const mensajes = []; // {rol, contenido, tabla, spec, coberturaTxt, grafico}

	// La lectura analítica ("Lo que veo", "Seguimiento", "Ojo con esto",
	// "En palabras simples", "Qué te sugiero") va después de la tabla (dueño,
	// 2026-11-22): el texto se parte en el primer título y la segunda mitad se
	// pinta debajo de los datos.
	const RE_TITULO_ANALISIS =
		/(?:^|\n)\s*(?:\*\*|#{1,3}\s*)?(Lo que veo|Seguimiento|Ojo con esto|En palabras simples|Qu[ée] te sugiero|Lectura|Alertas|Sugerencias)(?:\*\*)?\s*(?=\n|$)/i;

	function separarAnalisis(texto) {
		const t = String(texto || "");
		const m = RE_TITULO_ANALISIS.exec(t);
		if (!m || m.index <= 0) return { antes: t, despues: "" };
		return {
			antes: t.slice(0, m.index).trim(),
			despues: t.slice(m.index).trim(),
		};
	}

	// Si la app pinta la tabla del servidor, cualquier tabla Markdown del texto
	// (completa o recortada por el modelo) sobra: se quita para no duplicarla.
	function quitarTablasMarkdown(texto) {
		return String(texto || "")
			.split("\n")
			.filter((linea) => !/^\s*\|/.test(linea))
			.join("\n")
			.replace(/\n{3,}/g, "\n\n")
			.trim();
	}

	function pintarSugerenciaAnalisis(div, m) {
		const s = m && m.sugerencia_analisis;
		if (!s || !s.mensaje) return;
		const $bloque = $("<div>").addClass("ia-sugerencia-analisis").appendTo(div);
		$("<span>").text(s.mensaje).appendTo($bloque);
		if (!s.pregunta) return;
		$("<button>")
			.attr("type", "button")
			.attr("title", "Preguntar esto")
			.addClass("ia-chip")
			.text(s.pregunta)
			.on("click", () => {
				if (state.cargando) return;
				enviarPregunta(s.pregunta);
			})
			.appendTo($bloque);
	}

	function htmlMarkdown(texto) {
		const html = mdAHtml(texto);
		if (html) return limpiarHtml(html);
		// Sin renderer: texto escapado (nunca HTML crudo del modelo).
		return $("<div>").text(texto || "").html();
	}

	// Calificación de la respuesta: Bien/Mal con comentario. El pie va alineado
	// a la derecha, después de la tabla y de la lectura analítica.
	function abrirCalificacion(m, repintar) {
		let elegida = m.calificacion || "";
		const d = new frappe.ui.Dialog({
			title: "Calificar respuesta",
			fields: [
				{ fieldtype: "HTML", fieldname: "opciones" },
				{
					fieldtype: "Small Text",
					fieldname: "comentario",
					label: "Comentarios",
					default: m.comentario || "",
					description: "Para calificar Mal es obligatorio explicar qué estuvo mal.",
				},
			],
			primary_action_label: "Guardar calificación",
			primary_action(valores) {
				const comentario = String((valores || {}).comentario || "").trim();
				if (!elegida) {
					frappe.msgprint("Elige Bien o Mal.");
					return;
				}
				if (elegida === "Mal" && !comentario) {
					frappe.msgprint("Para calificar Mal escribe un comentario.");
					return;
				}
				d.get_primary_btn().prop("disabled", true);
				frappe.call({
					method: API + ".calificar_respuesta",
					args: {
						conversacion: state.conv,
						mensaje_id: m.mensaje_id,
						calificacion: elegida,
						comentario: comentario,
					},
					freeze: true,
				}).then((r) => {
					const res = r.message || {};
					if (!res.ok) {
						frappe.msgprint(res.mensaje || "No se pudo guardar la calificación.");
						return;
					}
					m.calificacion = res.calificacion || elegida;
					m.comentario = res.comentario || "";
					d.hide();
					if (repintar) repintar();
				}).always(() => d.get_primary_btn().prop("disabled", false));
			},
		});
		const $opciones = d.fields_dict.opciones.$wrapper;
		const opciones = [
			{ valor: "Bien", texto: "👍 Bien", clase: "btn-success" },
			{ valor: "Mal", texto: "👎 Mal", clase: "btn-danger" },
		];
		const pintarOpciones = () => {
			$opciones.empty();
			const $fila = $("<div>").addClass("ia-calificar-opciones").appendTo($opciones);
			opciones.forEach((o) => {
				$("<button>")
					.attr("type", "button")
					.addClass("btn btn-sm " + (elegida === o.valor ? o.clase : "btn-default"))
					.text(o.texto)
					.on("click", () => {
						elegida = o.valor;
						pintarOpciones();
					})
					.appendTo($fila);
			});
			if (elegida === "Mal") {
				$("<div>").addClass("text-muted small")
					.text("Cuéntanos qué estuvo mal (obligatorio).")
					.appendTo($opciones);
			}
		};
		pintarOpciones();
		d.show();
	}

	function addCalificar(div, m) {
		if (!m || !m.mensaje_id) return;
		const $pie = $("<div>").addClass("ia-calificar").appendTo(div);
		const pintar = () => {
			$pie.empty();
			if (m.calificacion) {
				$("<span>")
					.addClass(m.calificacion === "Bien" ? "ia-cal-bien" : "ia-cal-mal")
					.text("Calificado: " + m.calificacion)
					.appendTo($pie);
				$("<a>").text("Editar").on("click", () => abrirCalificacion(m, pintar)).appendTo($pie);
			} else {
				$("<a>").text("Calificar").on("click", () => abrirCalificacion(m, pintar)).appendTo($pie);
			}
		};
		pintar();
	}

	function renderAsistenteCompuesto(m) {
		const div = addMsg("asistente", m.contenido);
		(m.bloques || []).forEach((bloque) => {
			if (!bloque) return;
			const cont = $("<div>").addClass("ia-bloque-compuesto").appendTo(div);
			if (bloque.titulo) {
				$("<div>").addClass("ia-bloque-titulo").text(bloque.titulo).appendTo(cont);
			}
			if (bloque.texto) {
				$("<div>").addClass("ia-pre ia-md")
					.html(htmlMarkdown(bloque.texto))
					.appendTo(cont);
			}
			if (bloque.columnas && bloque.filas) {
				cont.append(tablaHtmlSimple({
					columnas: bloque.columnas,
					filas: bloque.filas,
					fila_total: bloque.fila_total || null,
				}));
			}
		});
		addBloqueMetodologia(div, m);
		if (state.vista === "chat" && m.metodologia) guardarContextoDesde(m);
		pintarSupuestosYAlternativas(div, m);
		pintarParcial(div, m);
		pintarSugerenciaAnalisis(div, m);
		pintarSiguientesPasos(div, m);
		addCalificar(div, m);
	}

	function renderAsistente(m) {
		if (Array.isArray(m.bloques) && m.bloques.length) {
			renderAsistenteCompuesto(m);
			return;
		}
		// Con más de una fila, la tabla del servidor se pinta siempre: si el
		// modelo escribió una tabla más corta o con menos columnas, se completa
		// con la del resultado.
		const filasServidor = ((m.tabla && m.tabla.filas) || []).length;
		const columnasServidor = ((m.tabla && m.tabla.columnas) || []).length;
		const tablaTextoCompleta =
			traeTabla(m.contenido) &&
			filasServidor <= Math.max(1, filasDeTablaTexto(m.contenido)) &&
			columnasServidor <= columnasDeTablaTexto(m.contenido);
		// Un reporte guardado como gráfica se abre solo con su gráfica; uno
		// guardado como tabla, solo con su tabla.
		const omitirTabla = m.soloGrafico || esCifraUnica(m.tabla) || tablaTextoCompleta;
		const pintaTabla = !omitirTabla && !!(m.tabla && m.tabla.columnas);
		const partes = pintaTabla
			? separarAnalisis(m.contenido)
			: { antes: m.contenido, despues: "" };
		const contenidoAntes = pintaTabla
			? quitarTablasMarkdown(partes.antes)
			: partes.antes;
		const div = addMsg("asistente", contenidoAntes);
		// El chip "Seguimiento de «…» · Hereda… · Cambia…" se quitó de la
		// interfaz (dueño, 2026-12-17). El seguimiento sigue funcionando y se
		// guarda en el contexto/metodología; solo no se pinta encima.
		const yaExplicada = /cobertura/i.test(partes.antes || "");
		if (m.coberturaTxt && !yaExplicada) {
			$("<div>").addClass("ia-cob").text(m.coberturaTxt).appendTo(div);
		}
		const tablaPasada = (m.tabla && m.tabla.columnas)
			? addTabla(
				div,
				m.tabla,
				m.spec,
				m.coberturaTxt,
				mensajes.length - 1,
				omitirTabla,
				partes.despues ? "<div class=\"ia-pre ia-md\">" + htmlMarkdown(partes.despues) + "</div>" : "",
				m
			)
			: false;
		if (!tablaPasada) addBloqueMetodologia(div, m);
		if (state.vista === "chat" && m.metodologia) guardarContextoDesde(m);
		pintarSupuestosYAlternativas(div, m);
		pintarParcial(div, m);
		pintarSugerenciaAnalisis(div, m);
		pintarSiguientesPasos(div, m);
		addCalificar(div, m);
	}

	function setUniverso(u, nombre) {
		state.universo = u || null;
		state.universo_nombre = nombre || u || null;
		if (u) state.universo_pedido = false;
		// Sin universo elegido un administrador todavía no puede consultar: el
		// chat pide la aseguradora antes de arrancar la consulta.
		state.requiere_universo = !!state.admin && !state.universo;
		// El botón "Cambiar" es solo del administrador (dueño, 2026-12-07): un
		// usuario de aseguradora no puede cambiar el universo y no debe verlo,
		// ni siquiera después de la primera pregunta.
		if (u && state.admin) {
			page.body.find("#ia-universo-bar").show();
			page.body.find("#ia-universo-txt").text("Universo: " + (nombre || u));
		} else {
			page.body.find("#ia-universo-bar").hide();
		}
		// La barra del período la decide el servidor: con un universo elegido o
		// con un usuario de aseguradora muestra el rango; un admin sin universo
		// devuelve mostrar=false y se queda oculta.
		cargarPeriodo();
	}

	// Rango de información del alcance (creación más antigua y última
	// actualización de las piezas). Va en la parte superior del chat.
	function pintarPeriodo(p) {
		// El servidor dice si es administrador: con un admin sin universo el chat
		// pide la aseguradora antes de consultar (dueño, 2026-11-27).
		if (p && p.admin !== undefined) state.admin = !!p.admin;
		state.requiere_universo = !!state.admin && !state.universo;
		// El botón "Cambiar" nunca se muestra a un usuario de aseguradora: aquí
		// se corrige también si el primer turno lo pintó antes de saber el rol.
		if (!state.admin) {
			page.body.find("#ia-universo-bar").hide();
		} else if (state.universo) {
			page.body.find("#ia-universo-bar").show();
			page.body.find("#ia-universo-txt").text(
				"Universo: " + (state.universo_nombre || (p && p.universo) || state.universo)
			);
		} else {
			page.body.find("#ia-universo-bar").hide();
		}
		state.periodo = p && p.mostrar ? p : null;
		const $bar = page.body.find("#ia-periodo-bar");
		if (!state.periodo || state.vista !== "chat") {
			$bar.hide();
			return;
		}
		const quien = state.periodo.universo ? "Información de " + state.periodo.universo : "Información disponible";
		page.body.find("#ia-periodo-txt")
			.text(`${quien}: del ${state.periodo.desde_texto} al ${state.periodo.hasta_texto}`);
		$bar.show();
	}

	function cargarPeriodo() {
		frappe.call(API + ".periodo_datos", { universo: state.universo }).then(
			(r) => pintarPeriodo(r && r.message),
			() => pintarPeriodo(null)
		);
	}

	// Selector del período de consulta: las opciones y sus fechas las manda el
	// servidor (una sola copia de la regla). La elegida se guarda en el
	// navegador y se manda en cada pregunta, también en un chat nuevo.
	function fechaCorta(iso) {
		if (!iso) return "";
		const d = new Date(String(iso).slice(0, 10) + "T00:00:00");
		if (isNaN(d.getTime())) return String(iso);
		return d.toLocaleDateString("es-MX", { day: "numeric", month: "long", year: "numeric" });
	}

	function pintarRangoPeriodo() {
		const $rango = page.body.find("#ia-periodo-rango");
		if (state.periodo_consulta === "personalizado") {
			const desde = fechaCorta(state.periodo_desde);
			const hasta = fechaCorta(state.periodo_hasta);
			$rango.text(desde && hasta ? `Del ${desde} al ${hasta}` : "Elige las fechas");
			return;
		}
		const p = (state.periodos || []).find((x) => x.clave === state.periodo_consulta);
		$rango.text(p ? p.rango_texto : "");
	}

	function guardarPeriodo() {
		try {
			localStorage.setItem(CLAVE_PERIODO, JSON.stringify({
				clave: state.periodo_consulta,
				desde: state.periodo_desde || "",
				hasta: state.periodo_hasta || "",
			}));
		} catch (e) { /* modo privado */ }
	}

	function actualizarControlesPeriodo() {
		const esPersonalizado = state.periodo_consulta === "personalizado";
		page.body.find("#ia-periodo").val(state.periodo_consulta);
		page.body.find("#ia-periodo-fechas").css("display", esPersonalizado ? "inline-flex" : "none");
		page.body.find("#ia-periodo-desde").val(state.periodo_desde || "");
		page.body.find("#ia-periodo-hasta").val(state.periodo_hasta || "");
		pintarRangoPeriodo();
		guardarPeriodo();
	}

	function cargarPeriodos() {
		frappe.call(API + ".periodos").then((r) => {
			const d = r.message || {};
			state.periodos = d.periodos || [];
			const claves = state.periodos.map((p) => p.clave);
			if (!claves.includes(state.periodo_consulta)) {
				state.periodo_consulta = d.defecto || "este_mes";
			}
			// "Personalizado" sin fechas guardadas no se puede consultar: se cae
			// al default.
			if (state.periodo_consulta === "personalizado" && !(state.periodo_desde && state.periodo_hasta)) {
				state.periodo_consulta = d.defecto || "este_mes";
			}
			const $sel = page.body.find("#ia-periodo").empty();
			state.periodos.forEach((p) => $("<option>").val(p.clave).text(p.etiqueta).appendTo($sel));
			actualizarControlesPeriodo();
			page.body.find("#ia-periodo-row").toggle(state.vista === "chat");
		});
	}

	// Si la pregunta trae una fecha explícita, el chat acomoda el selector a lo
	// que se consultó: el preset si el rango coincide exacto, si no,
	// "Personalizado" con esas fechas. Así el período visible nunca miente.
	function sincronizarPeriodo(m) {
		if (!m || !m.periodo_del_texto || !m.rango) return;
		const desde = String(m.rango.desde || "").slice(0, 10);
		const hasta = String(m.rango.hasta || "").slice(0, 10);
		if (!desde || !hasta) return;
		const preset = (state.periodos || []).find(
			(p) =>
				String(p.desde || "").slice(0, 10) === desde &&
				String(p.hasta || "").slice(0, 10) === hasta
		);
		if (preset) {
			state.periodo_consulta = preset.clave;
			state.periodo_desde = "";
			state.periodo_hasta = "";
		} else {
			state.periodo_consulta = "personalizado";
			state.periodo_desde = desde;
			state.periodo_hasta = hasta;
		}
		actualizarControlesPeriodo();
	}

	function pedirUniverso(aseguradoras, pendiente, yaMostrada) {
		state.pendiente = pendiente || null;
		// Hay un selector en pantalla: una pregunta nueva lo reutiliza.
		state.universo_pedido = true;
		// La pregunta ya está en el chat: al elegir universo no se repite.
		state.pendiente_mostrada = !!yaMostrada;
		const div = addMsg("asistente", "¿Sobre qué aseguradora quieres consultar?");
		const acts = $("<div>").addClass("ia-actions").appendTo(div);
		$("<button>").addClass("btn btn-primary btn-xs").text("Todas")
			.on("click", () => elegirUniverso("TODAS")).appendTo(acts);
		(aseguradoras || []).forEach((a) => {
			$("<button>").addClass("btn btn-default btn-xs").text(a.nombre || a.name)
				.on("click", () => elegirUniverso(a.name, a.nombre)).appendTo(acts);
		});
		$msgs.scrollTop($msgs[0].scrollHeight);
	}

	function elegirUniverso(valor, nombre) {
		setUniverso(valor, valor === "TODAS" ? "Todas las aseguradoras" : nombre);
		addMsg("sistema", "Universo: " + (valor === "TODAS" ? "Todas las aseguradoras" : (nombre || valor)));
		if (state.pendiente) {
			const q = state.pendiente;
			const yaMostrada = state.pendiente_mostrada;
			state.pendiente = null;
			state.pendiente_mostrada = false;
			enviarPregunta(q, null, { ya_mostrada: yaMostrada });
		}
	}

	function setVista(v) {
		state.vista = v;
		page.body.find("#ia-tab-chat").toggleClass("btn-primary", v === "chat").toggleClass("btn-default", v !== "chat");
		page.body.find("#ia-tab-rep").toggleClass("btn-primary", v === "reportes").toggleClass("btn-default", v !== "reportes");
		page.body.find("#ia-input-row").toggle(v === "chat");
		page.body.find("#ia-periodo-row").toggle(v === "chat" && state.periodos.length > 0);
		pintarPeriodo(state.periodo);
		pintarContexto();
		actualizarSugerencias();
		if (v === "chat") cargarHistorial();
		else cargarReportes();
	}

	// Las sugerencias solo se ven en un chat nuevo (sin conversación y sin mensajes).
	function esChatNuevo() {
		return state.vista === "chat" && !state.conv && !state.pendiente && mensajes.length === 0;
	}

	function actualizarSugerencias() {
		pintarBienvenida();
		page.body.find("#ia-sugerencias").toggle(esChatNuevo());
	}

	// Preguntas sugeridas: vienen de Molduplastic IA Settings > Sugerencias
	// (activas, en orden). Un clic lanza la pregunta, no la copia al input.
	function cargarSugerencias() {
		frappe.call(API + ".sugerencias").then((r) => {
			const $cont = page.body.find("#ia-sugerencias").empty();
			(r.message || []).forEach((texto) => {
				$("<button>").attr("type", "button").addClass("ia-chip").text(texto)
					.on("click", () => {
						if (state.cargando) return;
						$input.val("");
						enviarPregunta(texto);
					})
					.appendTo($cont);
			});
			actualizarSugerencias();
		});
	}

	function cargarHistorial() {
		frappe.call(API + ".historial").then((r) => {
			// Una respuesta lenta no debe pintar conversaciones encima de la
			// lista de reportes (ni al revés): manda la vista actual.
			if (state.vista !== "chat") return;
			$lista.empty();
			(r.message || []).forEach((c) => {
				const d = $("<div>").addClass("ia-conv" + (c.name === state.conv ? " active" : ""));
				d.css({ display: "flex", "align-items": "center", gap: "6px" });
				const cuerpo = $("<div>").css({ flex: 1, "min-width": 0 }).appendTo(d);
				$("<div>").html("<strong></strong>").find("strong").text(c.titulo).end().appendTo(cuerpo);
				$("<div>").addClass("text-muted small").text(c.ultima_actividad || "").appendTo(cuerpo);
				cuerpo.on("click", () => abrir(c.name));
				$("<button>").addClass("btn btn-default btn-xs").text("×").attr("title", "Eliminar conversación")
					.on("click", (e) => { e.stopPropagation(); eliminarConversacion(c.name, c.titulo); }).appendTo(d);
				d.appendTo($lista);
			});
		});
	}

	function eliminarConversacion(name, titulo) {
		frappe.confirm(`¿Eliminar la conversación "${titulo}"?`, () => {
			frappe.call(API + ".eliminar_conversacion", { nombre: name }).then(() => {
				if (state.conv === name) {
					state.conv = null;
					setUniverso(null);
					$msgs.empty();
					mensajes.length = 0;
					actualizarSugerencias();
				}
				cargarHistorial();
			});
		});
	}

	function abrir(name) {
		frappe.call(API + ".obtener_conversacion", { nombre: name }).then((r) => {
			const d = r.message;
			state.conv = d.name;
			setUniverso(d.universo || null, d.universo_nombre || (d.universo === "TODAS" ? "Todas las aseguradoras" : null));
			state.vista = "chat";
			state.contexto_actual = null;
			pintarContexto();
			$msgs.empty();
			mensajes.length = 0;
			(d.mensajes || []).forEach((m) => {
				if (m.rol === "usuario") {
					mensajes.push({ rol: "usuario" });
					addMsg("usuario", m.contenido);
				} else {
					const msg = {
						rol: "asistente",
						contenido: m.contenido,
						mensaje_id: m.name || "",
						calificacion: m.calificacion || "",
						comentario: m.comentario || "",
						sugerencias_id: m.sugerencias_id || "",
						sugerencias_modo: m.sugerencias_modo || "",
						consulta_id: m.consulta_id || "",
						// Alcance con el que se consultó el turno (lo usa el reporte).
						alcance_turno: m.alcance_id !== undefined ? m.alcance_id : null,
					};
					try {
						if (m.datos_json) {
							const _cob = m.cobertura_json ? JSON.parse(m.cobertura_json) : null;
							const _datos = JSON.parse(m.datos_json);
							if (_datos && _datos.columnas) {
								msg.tabla = {
									columnas: _datos.columnas,
									filas: _datos.filas,
									fila_total: _datos.fila_total || null,
								};
							}
							if (_datos && Array.isArray(_datos.bloques) && _datos.bloques.length) {
								msg.bloques = _datos.bloques;
							}
							if (_datos && Array.isArray(_datos.supuestos)) {
								msg.supuestos = _datos.supuestos;
							}
							if (_datos && Array.isArray(_datos.alternativas)) {
								msg.alternativas = _datos.alternativas;
							}
							if (_datos && _datos.interpretacion) {
								if (!msg.supuestos && Array.isArray(_datos.interpretacion.supuestos)) {
									msg.supuestos = _datos.interpretacion.supuestos;
								}
								if (!msg.alternativas && Array.isArray(_datos.interpretacion.alternativas)) {
									msg.alternativas = _datos.interpretacion.alternativas.map((a) => ({
										etiqueta: a.etiqueta || "",
										motivo: a.motivo || "",
										pregunta: a.pregunta_interpretada || "",
									}));
								}
							}
							if (_datos && _datos.contexto) {
								if (!msg.supuestos && Array.isArray(_datos.contexto.supuestos)) {
									msg.supuestos = _datos.contexto.supuestos;
								}
								if (!msg.alternativas && Array.isArray(_datos.contexto.alternativas)) {
									msg.alternativas = _datos.contexto.alternativas;
								}
							}
							if (_datos && _datos.metodologia) {
								msg.metodologia = _datos.metodologia;
								msg.seguimiento = _datos.metodologia.seguimiento || null;
							}
							if (_datos && _datos.sugerencia_analisis) {
								msg.sugerencia_analisis = _datos.sugerencia_analisis;
							}
							if (_datos && !msg.seguimiento && _datos.contexto && _datos.contexto.seguimiento) {
								msg.seguimiento = _datos.contexto.seguimiento;
							}
							if (_datos && _datos.contexto && Array.isArray(_datos.contexto.acciones_contextuales)) {
								msg.acciones_contextuales = _datos.contexto.acciones_contextuales;
							}
							msg.spec = m.spec_json ? JSON.parse(m.spec_json) : null;
							msg.cobertura = _cob;
							msg.coberturaTxt = _cob ? textoCobertura(_cob) : "";
						}
					} catch (e) { /* solo texto */ }
					// Chips del turno guardado: se reabren con su id y modo para
					// que el clic siga siendo trazable.
					try {
						if (m.sugerencias_json) {
							const lista = JSON.parse(m.sugerencias_json);
							if (Array.isArray(lista) && lista.length) msg.sugeridas = lista;
						}
					} catch (e) { /* sin sugerencias */ }
					mensajes.push(msg);
					renderAsistente(msg);
				}
			});
			setVista("chat");
			const ultimo = [...mensajes].reverse().find((x) => x.metodologia);
			if (ultimo) guardarContextoDesde(ultimo);
			else {
				state.contexto_actual = null;
				pintarContexto();
			}
		});
	}

	function preguntar() {
		const q = $input.val().trim();
		if (!q || state.cargando) return;
		$input.val("");
		enviarPregunta(q);
	}

	function enviarPregunta(q, meta, opciones) {
		q = String(q || "").trim();
		if (!q || state.cargando) return;
		const sugerencia = meta || {};
		const opts = opciones || {};
		// Personalizado necesita las dos fechas: sin ellas el servidor caería al
		// default y la pregunta se contestaría sobre otro período.
		if (state.periodos.length && state.periodo_consulta === "personalizado") {
			if (!state.periodo_desde || !state.periodo_hasta) {
				frappe.msgprint("Elige las dos fechas del período personalizado.");
				return;
			}
			if (state.periodo_desde > state.periodo_hasta) {
				frappe.msgprint("La fecha inicial no puede ser posterior a la final.");
				return;
			}
		}
		if (!opts.ya_mostrada) {
			mensajes.push({ rol: "usuario" });
			addMsg("usuario", q);
		}
		actualizarSugerencias();
		// Un administrador sin universo elegido todavía no puede consultar:
		// primero se pregunta la aseguradora. Antes arrancaba el loader con
		// "Analizando la pregunta…" sin nada que analizar (dueño, 2026-11-27).
		if (state.requiere_universo && !state.universo) {
			if (state.universo_pedido) {
				// El selector ya está en pantalla: manda la pregunta más reciente.
				state.pendiente = q;
				state.pendiente_mostrada = true;
				return;
			}
			frappe.call(API + ".universos").then((r) =>
				pedirUniverso(r.message, q, true)
			);
			return;
		}
		// Etapa en la que va la pregunta. El servidor la guarda en caché y este
		// bloque la consulta cada segundo: es informativa, si falla no pasa nada.
		const progreso = $("<div>").addClass("ia-progreso").text("Analizando la pregunta…");
		const loader = $("<div>").addClass("ia-msg ia-bot ia-loader")
			.html("<span></span><span></span><span></span>")
			.append(progreso)
			.appendTo($msgs);
		$msgs.scrollTop($msgs[0].scrollHeight);
		state.cargando = true;
		page.body.find("#ia-enviar").text("...").prop("disabled", true);
		const progresoId = "p" + Math.random().toString(36).slice(2, 12);
		const timer = setInterval(() => {
			frappe.call(API + ".progreso", { consulta_id: progresoId }).then((r) => {
				const texto = r.message && r.message.texto;
				if (texto) progreso.text(texto);
			});
		}, 1200);
		frappe.call(API + ".ask", {
			pregunta: q,
			conversacion: state.conv,
			universo: state.universo,
			periodo: state.periodo_consulta,
			desde: state.periodo_desde || null,
			hasta: state.periodo_hasta || null,
			progreso_id: progresoId,
			// Trazabilidad: solo los chips la mandan.
			sugerencia_id: sugerencia.sugerencia_id || null,
			sugerencia_indice: sugerencia.sugerencia_indice || null,
			sugerencia_modo: sugerencia.sugerencia_modo || null,
			// Drill-down: el servidor aplica la acción sobre el turno anterior
			// sin tocar el período ni el universo del selector.
			accion_contextual: opts.accion_contextual || null,
		}).then((r) => {
			clearInterval(timer);
			loader.remove();
			state.cargando = false;
			page.body.find("#ia-enviar").text("Enviar").prop("disabled", false);
			const m = r.message;
			cargarTokens();
			if (!m.ok) {
				const msg = { rol: "asistente", contenido: "Error: " + m.mensaje };
				mensajes.push(msg);
				renderAsistente(msg);
				return;
			}
			if (m.pregunta_universo) {
				state.conv = m.conversacion || state.conv;
				// La pregunta ya se pintó en este envío: no se repite al elegir.
				pedirUniverso(m.aseguradoras, m.pregunta_pendiente, true);
				return;
			}
			state.conv = m.conversacion;
			setUniverso(m.universo, m.universo_nombre);
			sincronizarPeriodo(m);
			const msg = {
				rol: "asistente",
				contenido: m.mensaje || m.respuesta,
				mensaje_id: m.mensaje_id || "",
				consulta_id: m.consulta_id || "",
				metodologia: m.metodologia || null,
				seguimiento: m.seguimiento || (m.metodologia && m.metodologia.seguimiento) || null,
				sugeridas: m.preguntas_sugeridas || [],
				bloques: Array.isArray(m.bloques) ? m.bloques : [],
				supuestos: Array.isArray(m.supuestos) ? m.supuestos : [],
				alternativas: Array.isArray(m.alternativas) ? m.alternativas : [],
				parcial: !!m.parcial,
				canal: m.canal || "",
				acciones_contextuales: m.acciones_contextuales || [],
				texto_sugerencias: m.texto_sugerencias || "",
				sugerencia_analisis: m.sugerencia_analisis || null,
				// Trazabilidad del set ofrecido: el chip lo devuelve al preguntar.
				sugerencias_id: m.sugerencias_id || "",
				sugerencias_modo: m.sugerencias_modo || "",
				// Alcance real de los datos del turno: con un administrador puede
				// ser otra aseguradora que la del selector (que no cambia).
				alcance_turno: m.alcance_turno !== undefined ? m.alcance_turno : null,
			};
			if (m.columnas) {
				msg.tabla = {
					columnas: m.columnas,
					filas: m.filas,
					fila_total: m.fila_total || null,
				};
				msg.spec = m.spec;
				msg.cobertura = m.cobertura || null;
				msg.coberturaTxt = textoCobertura(m.cobertura);
				state.ultimo = m;
			}
			mensajes.push(msg);
			renderAsistente(msg);
			cargarHistorial();
		}).fail((xhr) => {
			clearInterval(timer);
			loader.remove();
			state.cargando = false;
			page.body.find("#ia-enviar").text("Enviar").prop("disabled", false);
			cargarTokens();
			const codigo = xhr && xhr.status;
			let texto;
			if (codigo === 502 || codigo === 503 || codigo === 504) {
				texto =
					"El servidor se está reiniciando o la consulta tardó demasiado. " +
					"Intenta de nuevo en unos segundos.";
			} else if (codigo === 401 || codigo === 403) {
				texto = "Tu sesión expiró. Recarga la página e intenta de nuevo.";
			} else if (!codigo) {
				texto =
					"No se pudo conectar con el servidor (revisa tu red) o la consulta " +
					"tardó demasiado. Intenta de nuevo.";
			} else {
				texto = "El servidor respondió con un error (HTTP " + codigo + "). Intenta de nuevo.";
			}
			const msg = { rol: "asistente", contenido: texto };
			mensajes.push(msg);
			renderAsistente(msg);
			// Reintento con la misma pregunta, sin volver a escribirla.
			const div = $msgs.children().last();
			const acciones = $("<div>").addClass("ia-actions").appendTo(div);
			$("<button>")
				.addClass("btn btn-default btn-xs")
				.text("Reintentar")
				.on("click", () => {
					div.remove();
					mensajes.pop();
					enviarPregunta(q);
				})
				.appendTo(acciones);
		});
	}

	function guardarReporte(i, titulo) {
		const m = mensajes[i];
		if (!m || !m.tabla) return;
		if (titulo) {
			enviarReporte(i, titulo);
			return;
		}
		frappe.prompt(
			{
				fieldname: "titulo",
				fieldtype: "Data",
				label: "Título del reporte",
				reqd: 1,
				default: m.grafico ? tituloGrafica(normalizarGrafico(m.grafico)) : "",
			},
			(vals) => enviarReporte(i, vals.titulo),
			"Guardar reporte",
			"Guardar"
		);
	}

	function enviarReporte(i, titulo) {
		const m = mensajes[i];
		if (!m || !m.tabla) return;
		if (!m.spec) {
			frappe.msgprint("No puedo guardar este reporte: falta la consulta original.");
			return;
		}
		const grafico = normalizarGrafico(m.grafico);
		let carga = null;
		if (grafico) {
			carga = { tipo: grafico.tipo, x: grafico.x, y: grafico.y, titulo: grafico.titulo };
			// Serie de un reporte viejo (sin ejes): se manda tal cual para no
			// perder la gráfica al volver a guardarlo.
			if (!grafico.y.length && grafico.datasets && grafico.datasets.length) {
				carga.labels = grafico.labels || [];
				carga.values = grafico.datasets[0].values || [];
			}
		}
		frappe.call(API + ".guardar_reporte", {
			titulo: titulo,
			spec: m.spec,
			snapshot: {
				columnas: m.tabla.columnas,
				filas: m.tabla.filas,
				fila_total: m.tabla.fila_total || null,
				metodologia: m.metodologia || null,
			},
			grafico: carga,
			cobertura: m.cobertura || null,
			universo: (m.cobertura && m.cobertura.universo) || 0,
			// El alcance del turno manda: un admin puede haber preguntado por
			// otra aseguradora sin mover el selector del chat.
			alcance: m.alcance_turno !== null && m.alcance_turno !== undefined
				? m.alcance_turno
				: (state.universo || ""),
			conversacion: state.conv,
			tipo: grafico ? "Gráfico" : "Tabla",
		}).then((r) => {
			// Con la gráfica ya guardada, el botón de debajo sobra: se quita.
			if (grafico) {
				m.grafico_guardado = true;
				m.reporte = (r && r.message && r.message.reporte) || m.reporte;
				actualizarBotonGrafica(i);
			}
			frappe.msgprint("Reporte guardado.");
		});
	}

	function cargarReportes() {
		frappe.call(API + ".listar_reportes").then((r) => {
			if (state.vista !== "reportes") return;
			$lista.empty();
			(r.message || []).forEach((x) => {
				const d = $("<div>").addClass("ia-conv");
				d.css({ display: "flex", "align-items": "center", gap: "6px" });
				const cuerpo = $("<div>").css({ flex: 1, "min-width": 0 }).appendTo(d);
				$("<div>").html("<strong></strong> ").find("strong").text(x.titulo).end()
					.append($("<span>").addClass("label label-info").text(x.tipo)).appendTo(cuerpo);
				$("<div>").addClass("text-muted small").text(x.fecha || "").appendTo(cuerpo);
				cuerpo.on("click", () => abrirReporte(x.name));
				$("<button>").addClass("btn btn-default btn-xs").text("×").attr("title", "Eliminar reporte")
					.on("click", (e) => { e.stopPropagation(); eliminarReporte(x.name, x.titulo); }).appendTo(d);
				d.appendTo($lista);
			});
		});
	}

	function eliminarReporte(name, titulo) {
		frappe.confirm(`¿Eliminar el reporte "${titulo}"?`, () => {
			frappe.call(API + ".eliminar_reporte", { nombre: name }).then(() => cargarReportes());
		});
	}

	function abrirReporte(name) {
		frappe.call(API + ".reabrir_reporte", { nombre: name }).then((r) => {
			const d = r.message;
			// El reporte se muestra en el área grande SIN salir de la pestaña
			// Reportes: antes se cambiaba a Chat y se recargaba la lista de
			// conversaciones, así que el clic siguiente (o un doble clic) caía
			// sobre una conversación y el reporte desaparecía.
			setVista("reportes");
			$msgs.empty();
			mensajes.length = 0;
			const msg = {
				rol: "asistente",
				contenido: `Reporte: ${d.titulo} (${d.en_vivo ? "datos en vivo" : "snapshot"})`,
			};
			if (d.columnas) {
				msg.tabla = {
					columnas: d.columnas,
					filas: d.filas,
					fila_total: d.fila_total || null,
				};
				msg.cobertura = (d.cobertura && typeof d.cobertura === "object") ? d.cobertura : null;
				msg.coberturaTxt = typeof d.cobertura === "string" ? d.cobertura : textoCobertura(d.cobertura);
			}
			if (d.spec) msg.spec = d.spec;
			if (d.metodologia) {
				msg.metodologia = d.metodologia;
				msg.seguimiento = d.metodologia.seguimiento || null;
			}
			if (d.grafico) {
				msg.grafico = d.grafico;
				// Viene de un reporte guardado: no hace falta volver a guardarlo.
				msg.grafico_guardado = true;
				// Un reporte de gráfica se muestra solo con la gráfica: la tabla
				// es la fuente de los datos, no parte del reporte. Si la config
				// guardada no se puede dibujar (ejes que ya no existen), se cae a
				// la tabla para no dejar la respuesta en blanco.
				const cfg = normalizarGrafico(d.grafico);
				const datos = cfg ? datosDeGrafico(msg.tabla, cfg) : null;
				msg.soloGrafico = !!(datos && datos.labels.length && datos.datasets.length);
			}
			mensajes.push(msg);
			renderAsistente(msg);
			if (msg.soloGrafico) pintarGrafico(mensajes.length - 1);
		});
	}

	page.body.find("#ia-nueva").on("click", () => {
		state.conv = null;
		setUniverso(null);
		state.pendiente = null;
		state.pendiente_mostrada = false;
		state.universo_pedido = false;
		state.contexto_actual = null;
		$msgs.empty();
		mensajes.length = 0;
		pintarContexto();
		setVista("chat");
	});
	page.body.find("#ia-universo-cambiar").on("click", () => {
		// Solo un administrador puede cambiar el universo; el botón no se le
		// muestra a un usuario de aseguradora (dueño, 2026-12-07).
		if (!state.admin) return;
		setUniverso(null);
		frappe.call(API + ".universos").then((r) => pedirUniverso(r.message, null));
	});
	page.body.find("#ia-tab-chat").on("click", () => setVista("chat"));
	page.body.find("#ia-tab-rep").on("click", () => setVista("reportes"));
	page.body.find("#ia-enviar").on("click", preguntar);
	$input.on("keyup", (e) => { if (e.key === "Enter") preguntar(); });
	page.body.find("#ia-periodo").on("change", function () {
		const anterior = state.periodo_consulta;
		state.periodo_consulta = this.value;
		// Al pasar a "Personalizado" se arranca con las fechas de lo que estaba
		// elegido (o el mes en curso), para no dejar los campos vacíos.
		if (this.value === "personalizado" && !(state.periodo_desde && state.periodo_hasta)) {
			const base =
				(state.periodos || []).find((x) => x.clave === anterior && x.desde && x.hasta) ||
				(state.periodos || []).find((x) => x.clave === "este_mes");
			if (base && base.desde && base.hasta) {
				state.periodo_desde = String(base.desde).slice(0, 10);
				state.periodo_hasta = String(base.hasta).slice(0, 10);
			}
		}
		actualizarControlesPeriodo();
	});
	page.body.find("#ia-periodo-desde, #ia-periodo-hasta").on("change", function () {
		state.periodo_desde = page.body.find("#ia-periodo-desde").val() || "";
		state.periodo_hasta = page.body.find("#ia-periodo-hasta").val() || "";
		pintarRangoPeriodo();
		guardarPeriodo();
	});

	setVista("chat");
	cargarSugerencias();
	cargarBienvenida();
	cargarPeriodo();
	cargarPeriodos();
	cargarTokens();
};
