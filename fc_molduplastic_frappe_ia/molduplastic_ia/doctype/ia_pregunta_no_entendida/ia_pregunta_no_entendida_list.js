frappe.listview_settings["IA Pregunta No Entendida"] = {
	add_fields: ["estado", "veces", "motivo"],
	get_indicator(doc) {
		if (doc.estado === "Revisada") {
			return [__("Revisada"), "green", "estado,=,Revisada"];
		}
		if (doc.estado === "Descartada") {
			return [__("Descartada"), "gray", "estado,=,Descartada"];
		}
		return [__("Pendiente"), "orange", "estado,=,Pendiente"];
	},
};
