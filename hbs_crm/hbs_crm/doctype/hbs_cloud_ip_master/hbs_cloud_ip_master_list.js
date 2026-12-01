frappe.listview_settings["Hbs Cloud IP Master"] = {
	onload(listview) {
		listview.page.add_inner_button(__("📥 Import IP Master Excel"), () => {
			let d = new frappe.ui.Dialog({
				title: __("Import IP Master Excel"),
				fields: [
					{
						label: __("Excel / CSV File"),
						fieldname: "file_url",
						fieldtype: "Attach",
						reqd: 1,
						description: __("Columns: IP, VENDOR, ACRONIS")
					}
				],
				primary_action_label: __("Import"),
				primary_action(values) {
					frappe.call({
						method: "hbs_crm.hbs_crm.doctype.hbs_cloud_ip_master.hbs_cloud_ip_master.import_cloud_ip_master_excel",
						args: { file_url: values.file_url },
						freeze: true,
						callback(r) {
							if (r && r.message) {
								d.hide();
								frappe.msgprint(r.message.message);
								listview.refresh();
							}
						}
					});
				}
			});
			d.show();
		});
	}
};
