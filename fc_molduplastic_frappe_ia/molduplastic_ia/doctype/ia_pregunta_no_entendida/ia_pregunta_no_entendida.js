/* IA Pregunta No Entendida: cola de revisión del vocabulario.
   El botón "Agregar sinónimo" crea (o actualiza) una fila de IA Vocabulario y
   deja la pregunta en Revisada. Solo aparece mientras está Pendiente. */

frappe.ui.form.on("IA Pregunta No Entendida", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.estado !== "Pendiente") return;
		if (frm.doc.motivo !== "Resultado vacío") {
			frm.add_custom_button(__("Agregar sinónimo"), () => agregarSinonimo(frm));
		}
		if (frm.doc.contexto) {
			frm.add_custom_button(__("Ver contexto"), () => verContexto(frm), __("Acciones"));
		}
		frm.add_custom_button(__("Descartar"), () => descartar(frm), __("Acciones"));
	},
});

function verContexto(frm) {
	frappe.msgprint({
		title: __("Contexto de la consulta"),
		message:
			'<pre style="white-space:pre-wrap;max-height:320px;overflow:auto">' +
			frappe.utils.escape_html(frm.doc.contexto || "Sin contexto") +
			"</pre>",
		wide: true,
	});
}

function primerTermino(frm) {
	return String(frm.doc.terminos || "").split(",")[0].trim();
}

function agregarSinonimo(frm) {
	frappe.call({
		method: "fc_molduplastic_frappe_ia.molduplastic_ia.api.canonicos_vocabulario",
	}).then((r) => {
		const canonicos = r.message || [];
		if (!canonicos.length) {
			frappe.msgprint(__("No hay términos canónicos disponibles."));
			return;
		}
		const dialogo = new frappe.ui.Dialog({
			title: __("Agregar sinónimo"),
			fields: [
				{
					fieldtype: "Data",
					fieldname: "termino",
					label: __("Término que escribe la persona"),
					default: primerTermino(frm),
					reqd: 1,
					description: __(
						"En minúsculas y sin acentos. Evita palabras comunes que ya tengan otro significado."
					),
				},
				{
					fieldtype: "Select",
					fieldname: "canonico",
					label: __("Término que ya entiende el asistente"),
					options: canonicos.join("\n"),
					reqd: 1,
				},
				{
					fieldtype: "Small Text",
					fieldname: "notas",
					label: __("Notas"),
				},
			],
			primary_action_label: __("Guardar"),
			primary_action(valores) {
				frappe.call({
					method: "fc_molduplastic_frappe_ia.molduplastic_ia.api.agregar_sinonimo",
					args: { nombre: frm.doc.name, ...valores },
					freeze: true,
					freeze_message: __("Guardando el sinónimo..."),
				}).then((respuesta) => {
					if (!respuesta.message || !respuesta.message.ok) return;
					dialogo.hide();
					frappe.show_alert({ message: __("Sinónimo agregado"), indicator: "green" });
					frm.reload_doc();
				});
			},
		});
		dialogo.show();
	});
}

function descartar(frm) {
	frappe.prompt(
		[{ fieldtype: "Small Text", fieldname: "motivo", label: __("Motivo (opcional)") }],
		(valores) => {
			frappe.call({
				method: "fc_molduplastic_frappe_ia.molduplastic_ia.api.descartar_pregunta",
				args: { nombre: frm.doc.name, motivo: valores.motivo },
				freeze: true,
			}).then(() => {
				frappe.show_alert({ message: __("Pregunta descartada"), indicator: "gray" });
				frm.reload_doc();
			});
		},
		__("Descartar pregunta"),
		__("Descartar")
	);
}
