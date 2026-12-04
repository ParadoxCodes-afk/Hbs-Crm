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

		const isTerminated =
			String(frm.doc.status || "").trim().toLowerCase() === "terminated" ||
			String(frm.doc.no_of_users || "").trim().toLowerCase() === "terminated";

		if (!frm.is_new() && !isTerminated) {
			frm.add_custom_button(__("Connect (RDP)"), () => {
				frappe.call({
					method: "hbs_crm.hbs_crm.cloud_ip_sheet_api.get_rdp_url",
					type: "GET",
					args: { name: frm.doc.name },
					callback(r) {
						if (r && r.message) {
							window.location.href = r.message;
						}
					}
				});
			}, __("Actions"));

			frm.add_custom_button(__("Download .rdp file"), () => {
				window.open(
					`/api/method/hbs_crm.hbs_crm.cloud_ip_sheet_api.download_rdp_file?name=${encodeURIComponent(frm.doc.name)}`,
					"_blank"
				);
			}, __("Actions"));
		}
	}
});
