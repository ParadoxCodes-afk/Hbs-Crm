frappe.listview_settings["Hbs Cloud IP"] = {
	onload(listview) {
		listview.page.add_inner_button(__("📥 Import Excel"), () => {
			let d = new frappe.ui.Dialog({
				title: __("Import Cloud IP Client Excel"),
				fields: [
					{
						label: __("Excel / CSV File"),
						fieldname: "file_url",
						fieldtype: "Attach",
						reqd: 1,
						description: __("Columns: IP, VENDOR, SERVER NAME, COMPANY NAME, NO OF USERS, TOTAL RAM, EXTRA RAM, ACRONIS, NAME, NUMBER, MAIL ID")
					}
				],
				primary_action_label: __("Import"),
				primary_action(values) {
					frappe.call({
						method: "hbs_crm.hbs_crm.doctype.hbs_cloud_ip.hbs_cloud_ip.import_cloud_ip_excel",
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
		listview.page.add_inner_button(__("📊 Open Excel Sheet View"), () => {
			frappe.set_route("cloud-ip-sheet");
		});
	}
};
