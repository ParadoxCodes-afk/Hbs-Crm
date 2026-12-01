// Copyright (c) 2026, Hbs and contributors
// For license information, please see license.txt

frappe.ui.form.on("Hbs Cloud IP", {
	refresh(frm) {
		if (!frm.is_new() && frm.fields_dict.change_log_html) {
			frappe.call({
				method: "hbs_crm.hbs_crm.doctype.hbs_cloud_ip.hbs_cloud_ip.get_cloud_ip_change_log_html",
				args: { name: frm.doc.name },
				callback(r) {
					if (r && r.message) {
						frm.fields_dict.change_log_html.$wrapper.html(r.message);
					}
				}
			});
		}
	}
});
