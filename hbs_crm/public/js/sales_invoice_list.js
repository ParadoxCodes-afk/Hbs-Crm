const existing = frappe.listview_settings["Sales Invoice"] || {};
const orig_onload = existing.onload;

frappe.listview_settings["Sales Invoice"] = Object.assign(existing, {
	onload(listview) {
		if (orig_onload) orig_onload.call(this, listview);
		const cur = listview.filter_area && listview.filter_area.get ? listview.filter_area.get() : [];
		const has_posting_date = (cur || []).some((f) => f[1] === "posting_date");
		if (!has_posting_date && listview.filter_area) {
			listview.filter_area.add([["Sales Invoice", "posting_date", "=", frappe.datetime.get_today()]]);
		}
	},
});
