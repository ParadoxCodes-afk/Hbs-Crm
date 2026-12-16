frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		if (!frm.is_new() && frm.doc.hbs_has_commission) {
			frappe.call({
				method: "hbs_crm.hbs_crm.billing_api.can_edit_commission",
				callback(r) {
					const allowed = Boolean(r && r.message);
					frm.set_df_property("hbs_has_commission", "read_only", allowed ? 0 : 1);
					frm.set_df_property("hbs_commission_amount", "read_only", allowed ? 0 : 1);
				},
			});
		} else {
			frm.set_df_property("hbs_has_commission", "read_only", 0);
			frm.set_df_property("hbs_commission_amount", "read_only", 0);
		}
	},
});
