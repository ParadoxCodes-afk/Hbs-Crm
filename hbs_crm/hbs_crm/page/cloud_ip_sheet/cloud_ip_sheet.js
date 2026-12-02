frappe.pages["cloud-ip-sheet"].on_page_load = function (wrapper) {
	new HbsCloudIPSheet(wrapper);
};

frappe.pages["cloud-ip-sheet"].on_page_show = function () {
	if (frappe.app && frappe.app.sidebar && frappe.app.sidebar.setup) {
		setTimeout(() => {
			if (!$(".body-sidebar .sidebar-item-container").length) {
				frappe.app.sidebar.setup("HBS CRM");
			}
		}, 100);
	}
};

const STATUS_OPTIONS = ["", "Dedicated server", "Terminated", "User disable", "Trial", "Invoice Pending"];

const FIELD_LABELS = {
	ip: "IP",
	port: "Port",
	company_name: "Party Name",
	no_of_users: "Users",
	extra_ram: "Extra RAM",
	status: "Status",
	remarks: "Remarks",
	contact_name: "Name",
	number: "Number",
	mail_id: "Mail ID",
};

class HbsCloudIPSheet {
	constructor(wrapper) {
		this.wrapper = wrapper;
		this.page = frappe.ui.make_app_page({
			parent: wrapper,
			title: __("Cloud IP Sheet"),
			single_column: true,
		});
		this.state = {
			search: "",
			ip_filter: "",
			vendor_filter: "",
			rows: [],
			masters: [],
			vendors: [],
		};
		this.page.set_primary_action(__("+ Add Client Row"), () => this.openAddDialog(), "add");
		this.page.add_inner_button(__("📥 Import Client Excel"), () => this.openImportDialog(false));
		this.page.add_inner_button(__("📥 Import IP Master Excel"), () => this.openImportDialog(true));
		this.page.add_inner_button(__("IP Master List"), () => frappe.set_route("List", "Hbs Cloud IP Master"));

		this.renderShell();
		this.fetchData();
	}

	formatNum(val) {
		const num = parseFloat(val);
		if (isNaN(num)) return "0";
		return `${Number.isInteger(num) ? num : Number(num.toFixed(2))}`;
	}

	renderShell() {
		this.$wrap = $(`
			<div class="cis-wrap">
				<div class="cis-stats" id="cis-stats"></div>
				<div class="cis-toolbar">
					<input type="text" id="cis-search" class="form-control" style="flex:1;min-width:220px;" placeholder="${__("Search IP, Vendor, Server, Company, Name, Number, Mail ID...")}" />
					<select id="cis-ip-filter" class="form-control" style="width:180px;"><option value="">All IPs</option></select>
					<select id="cis-vendor-filter" class="form-control" style="width:170px;"><option value="">All Vendors</option></select>
					<button class="btn btn-xs btn-default" id="cis-refresh">${__("Refresh")}</button>
				</div>
				<div class="cis-grid-wrap">
					<table class="cis-grid">
						<thead>
							<tr>
								<th style="width:52px;text-align:center;" title="${__("Click row number to open Form")}">${__("# / Open")}</th>
								<th>${__("IP")}</th>
								<th style="text-align:right;">${__("RAM")}</th>
								<th>${__("Party Name")}</th>
								<th style="width:95px;text-align:center;">${__("Users")}</th>
								<th style="text-align:right;">${__("Extra RAM")}</th>
								<th style="min-width:140px;">${__("Status")}</th>
								<th style="min-width:150px;">${__("Remarks")}</th>
								<th style="text-align:right;">${__("Pending RAM")}</th>
								<th style="text-align:center;">${__("Acronis")}</th>
								<th>${__("Name")}</th>
								<th>${__("Number")}</th>
								<th>${__("Mail ID")}</th>
								<th style="width:62px;text-align:center;">${__("Log")}</th>
							</tr>
						</thead>
						<tbody id="cis-tbody">
							<tr><td colspan="14" class="text-center text-muted py-4">${__("Loading...")}</td></tr>
						</tbody>
					</table>
				</div>
				<datalist id="cis-users-options"><option value="Terminated"></datalist>
			</div>
		`).appendTo(this.page.main);

		let timer = null;
		this.$wrap.find("#cis-search").on("input", (e) => {
			clearTimeout(timer);
			timer = setTimeout(() => {
				this.state.search = $(e.target).val() || "";
				this.fetchData();
			}, 250);
		});
		this.$wrap.find("#cis-ip-filter").on("change", (e) => {
			this.state.ip_filter = $(e.target).val() || "";
			this.fetchData();
		});
		this.$wrap.find("#cis-vendor-filter").on("change", (e) => {
			this.state.vendor_filter = $(e.target).val() || "";
			this.fetchData();
		});
		this.$wrap.find("#cis-refresh").on("click", () => this.fetchData());
	}

	fetchData() {
		frappe.call({
			method: "hbs_crm.hbs_crm.cloud_ip_sheet_api.get_cloud_ip_sheet_data",
			args: {
				search: this.state.search,
				ip_filter: this.state.ip_filter,
				vendor_filter: this.state.vendor_filter,
			},
			callback: (r) => {
				if (!r || !r.message) return;
				const d = r.message;
				this.state.rows = d.rows || [];
				this.state.masters = d.masters || [];
				this.state.vendors = d.vendors || [];
				this.renderStats(d.summary || {});
				this.renderFilterOptions();
				this.renderGrid();
			},
		});
	}

	renderStats(s) {
		this.$wrap.find("#cis-stats").html(`
			<div class="cis-stat-pill">Unique IPs: <b>${s.unique_ips || 0}</b></div>
			<div class="cis-stat-pill">Total Clients: <b>${s.total_clients || 0}</b></div>
			<div class="cis-stat-pill">Total Users: <b>${s.total_users || 0}</b></div>
			<div class="cis-stat-pill">Total RAM Allocated: <b>${this.formatNum(s.total_ram_allocated || 0)}</b></div>
		`);
	}

	renderFilterOptions() {
		const $ip = this.$wrap.find("#cis-ip-filter");
		const curIp = this.state.ip_filter;
		$ip.html(
			`<option value="">All IPs</option>` +
				this.state.masters
					.map((m) => `<option value="${frappe.utils.escape_html(m.ip)}" ${curIp === m.ip ? "selected" : ""}>${frappe.utils.escape_html(m.ip)}</option>`)
					.join("")
		);

		const $ven = this.$wrap.find("#cis-vendor-filter");
		const curVen = this.state.vendor_filter;
		$ven.html(
			`<option value="">All Vendors</option>` +
				this.state.vendors
					.map((v) => `<option value="${frappe.utils.escape_html(v)}" ${curVen === v ? "selected" : ""}>${frappe.utils.escape_html(v)}</option>`)
					.join("")
		);
	}

	renderGrid() {
		const $tbody = this.$wrap.find("#cis-tbody");
		if (!this.state.rows.length) {
			$tbody.html(`<tr><td colspan="14" class="text-center text-muted py-5">${__("No Cloud IP records found. Click '+ Add Client Row' or 'Import Client Excel' to start.")}</td></tr>`);
			return;
		}

		const ipOptionsHtml = (selectedIp) =>
			this.state.masters
				.map((m) => `<option value="${frappe.utils.escape_html(m.ip)}" ${m.ip === selectedIp ? "selected" : ""}>${frappe.utils.escape_html(m.ip)}</option>`)
				.join("");

		const cellInput = (row, field, type = "text", minW = "110px", extraCls = "") => {
			const val = frappe.utils.escape_html(row[field] ?? "");
			return `<td><input type="${type}" class="cis-cell-input ${extraCls}" style="min-width:${minW};" data-name="${frappe.utils.escape_html(row.name)}" data-field="${field}" data-prev="${val}" value="${val}" /></td>`;
		};

		const statusOptionsHtml = (selectedStatus) =>
			STATUS_OPTIONS.map((st) => `<option value="${frappe.utils.escape_html(st)}" ${st === (selectedStatus || "") ? "selected" : ""}>${frappe.utils.escape_html(st || "—")}</option>`).join("");

		let prevIp = null;
		let ipGroupIdx = -1;

		const html = this.state.rows
			.map((r, idx) => {
				const isFirstInIp = r.ip !== prevIp;
				if (isFirstInIp) {
					ipGroupIdx++;
					prevIp = r.ip;
				}
				const negCls = isFirstInIp && parseFloat(r.pending_ram) < 0 ? "cis-ram-neg" : "";
				const isStatusTerminated = String(r.status ?? "").trim().toLowerCase() === "terminated";
				const isUsersTerminated = String(r.no_of_users ?? "").trim().toLowerCase() === "terminated";
				const groupCls = `cis-ip-${ipGroupIdx % 6}`;
				const rowCls = `${groupCls}${isFirstInIp && idx > 0 ? " cis-ip-group-start" : ""}`;
				const usersCls = isUsersTerminated ? "cis-users-terminated" : "cis-cell-num";
				const usersVal = frappe.utils.escape_html(r.no_of_users ?? "");
				const formUrl = `/app/hbs-cloud-ip/${encodeURIComponent(r.name)}`;
				const serverRamText = isFirstInIp ? this.formatNum(r.server_ram) : "";
				const pendingRamText = isFirstInIp ? this.formatNum(r.pending_ram) : "";
				return `
					<tr class="${rowCls}" data-name="${frappe.utils.escape_html(r.name)}">
						<td style="text-align:center;">
							<a href="${formUrl}" class="cis-row-link" title="${__("Open Form #{0}", [r.name])}">
								${idx + 1} <i class="fa fa-external-link" style="font-size:10px;"></i>
							</a>
						</td>
						<td>
							<select class="cis-cell-select" style="min-width:130px;" data-name="${frappe.utils.escape_html(r.name)}" data-field="ip" data-prev="${frappe.utils.escape_html(r.ip || "")}">
								${ipOptionsHtml(r.ip)}
							</select>
						</td>
						<td class="cis-cell-ro cis-cell-num" data-ro="server_ram">${serverRamText}</td>
						${cellInput(r, "company_name", "text", "170px")}
						<td class="${isUsersTerminated ? "cis-cell-terminated" : ""}"><input type="text" list="cis-users-options" class="cis-cell-input ${usersCls}" style="min-width:85px;" data-name="${frappe.utils.escape_html(r.name)}" data-field="no_of_users" data-prev="${usersVal}" value="${usersVal}" /></td>
						${cellInput(r, "extra_ram", "text", "85px", "cis-cell-num")}
						<td class="${isStatusTerminated ? "cis-cell-terminated" : ""}">
							<select class="cis-cell-select ${isStatusTerminated ? "cis-select-terminated" : ""}" style="min-width:135px;" data-name="${frappe.utils.escape_html(r.name)}" data-field="status" data-prev="${frappe.utils.escape_html(r.status || "")}">
								${statusOptionsHtml(r.status)}
							</select>
						</td>
						${cellInput(r, "remarks", "text", "150px")}
						<td class="cis-cell-ro cis-cell-num ${negCls}" data-ro="pending_ram">${pendingRamText}</td>
						<td class="cis-cell-ro cis-cell-center" data-ro="acronis">${frappe.utils.escape_html(r.acronis || "—")}</td>
						${cellInput(r, "contact_name", "text", "120px")}
						${cellInput(r, "number", "text", "110px")}
						${cellInput(r, "mail_id", "text", "160px")}
						<td style="text-align:center;padding:2px 6px;">
							<button class="btn btn-xs btn-default cis-btn-log" data-name="${frappe.utils.escape_html(r.name)}" title="${__("View Change Log")}">🕒</button>
						</td>
					</tr>
				`;
			})
			.join("");

		$tbody.html(html);

		const confirmAndSaveCell = ($el) => {
			const name = $el.attr("data-name");
			const fieldname = $el.attr("data-field");
			const prevVal = $el.attr("data-prev") ?? "";
			const newVal = $el.val() ?? "";
			if (String(prevVal) === String(newVal)) return;

			const rowObj = this.state.rows.find((x) => String(x.name) === String(name));
			const companyLabel = rowObj ? rowObj.company_name : `#${name}`;
			const fieldLabel = FIELD_LABELS[fieldname] || fieldname;

			frappe.confirm(
				__("Confirm change for <b>{0}</b>?<br><br><b>{1}:</b> <code>{2}</code> &rarr; <code>{3}</code>", [
					frappe.utils.escape_html(companyLabel),
					frappe.utils.escape_html(fieldLabel),
					frappe.utils.escape_html(prevVal || "—"),
					frappe.utils.escape_html(newVal || "—"),
				]),
				() => {
					frappe.call({
						method: "hbs_crm.hbs_crm.cloud_ip_sheet_api.save_cloud_ip_cell",
						args: { name, fieldname, value: newVal },
						callback: (r) => {
							if (r && !r.exc && r.message && r.message.status === "updated") {
								frappe.show_alert({ message: __("Saved & logged"), indicator: "green" });
								this.fetchData();
							} else {
								$el.val(prevVal);
							}
						},
						error: () => {
							$el.val(prevVal);
						},
					});
				},
				() => {
					$el.val(prevVal);
				}
			);
		};

		$tbody.find(".cis-cell-input").on("change", (e) => confirmAndSaveCell($(e.currentTarget)));
		$tbody.find(".cis-cell-select").on("change", (e) => confirmAndSaveCell($(e.currentTarget)));
		$tbody.find(".cis-cell-input").on("keydown", (e) => {
			if (e.key === "Enter") {
				$(e.currentTarget).blur();
			}
		});
		$tbody.find(".cis-btn-log").on("click", (e) => {
			const name = $(e.currentTarget).attr("data-name");
			this.openHistoryDialog(name);
		});
	}

	openHistoryDialog(name) {
		frappe.call({
			method: "hbs_crm.hbs_crm.doctype.hbs_cloud_ip.hbs_cloud_ip.get_cloud_ip_change_log_html",
			args: { name },
			callback: (r) => {
				frappe.msgprint({
					title: __("Change Log — Record #{0}", [name]),
					indicator: "blue",
					message: `<div style="max-height:380px;overflow-y:auto;">${r.message || "No logs."}</div>`,
				});
			},
		});
	}

	openAddDialog() {
		let selectedMaster = null;
		const parseRam = (v) => {
			const m = String(v ?? "").match(/[-+]?\d*\.?\d+/);
			return m ? parseFloat(m[0]) : 0;
		};
		const fmtRam = (n) => `${Number(n || 0).toFixed(2).replace(/\.00$/, "")} GB`;

		const renderIpDetails = (d) => {
			const wrapper = d.get_field("ip_details_html").$wrapper;
			const ip = (d.get_value("ip") || "").trim();
			if (!ip || !selectedMaster) {
				wrapper.html("");
				return;
			}
			const total = parseRam(selectedMaster.total_ram);
			const used = parseRam(selectedMaster.used_ram);
			const remaining = parseRam(selectedMaster.pending_ram);
			const isTerminated = String(d.get_value("status") || "").trim().toLowerCase() === "terminated";
			const rawUsers = String(d.get_value("no_of_users") ?? "").trim();
			const usersNum = /^-?\d+(\.\d+)?$/.test(rawUsers) ? parseFloat(rawUsers) : 0;
			const rowRam = isTerminated ? 0 : (usersNum + parseRam(d.get_value("extra_ram")));
			const afterRemaining = Math.round((remaining - rowRam) * 100) / 100;
			const clientCount = (this.state.rows || []).filter((r) => r.ip === ip).length;
			const remColor = (rowRam > 0 ? afterRemaining : remaining) >= 0 ? "#15803d" : "#dc2626";
			const remBg = (rowRam > 0 ? afterRemaining : remaining) >= 0 ? "#f0fdf4" : "#fef2f2";

			wrapper.html(`
				<div style="margin: 4px 0 10px; padding: 10px 12px; border: 1px solid #e2e8f0; border-radius: 8px; background: #f8fafc; font-size: 12px;">
					<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
						<span style="font-weight:600; color:#0f172a;">${frappe.utils.escape_html(ip)}</span>
						<span style="color:#64748b;">${__("Clients")}: <b>${clientCount}</b></span>
					</div>
					<div style="display:grid; grid-template-columns: repeat(3, 1fr); gap: 6px; text-align:center;">
						<div style="background:#fff; border:1px solid #e2e8f0; border-radius:6px; padding:6px;">
							<div style="color:#64748b; font-size:10px; text-transform:uppercase;">${__("Total RAM")}</div>
							<div style="font-weight:700; color:#0f172a;">${fmtRam(total)}</div>
						</div>
						<div style="background:#fff; border:1px solid #e2e8f0; border-radius:6px; padding:6px;">
							<div style="color:#64748b; font-size:10px; text-transform:uppercase;">${__("Used RAM")}</div>
							<div style="font-weight:700; color:#0f172a;">${fmtRam(used)}</div>
						</div>
						<div style="background:${remBg}; border:1px solid ${remColor}33; border-radius:6px; padding:6px;">
							<div style="color:${remColor}; font-size:10px; text-transform:uppercase;">${__("Remaining RAM")}</div>
							<div style="font-weight:700; color:${remColor};">${fmtRam(remaining)}${rowRam > 0 ? ` → ${fmtRam(afterRemaining)}` : ""}</div>
						</div>
					</div>
				</div>
			`);
		};

		const d = new frappe.ui.Dialog({
			title: __("Add Client Server Row"),
			fields: [
				{
					label: __("IP"),
					fieldname: "ip",
					fieldtype: "Link",
					options: "Hbs Cloud IP Master",
					reqd: 1,
					onchange: () => {
						const ip = (d.get_value("ip") || "").trim();
						if (!ip) {
							selectedMaster = null;
							d.set_value("vendor", "");
							d.set_value("acronis", "");
							renderIpDetails(d);
							return;
						}
						frappe.db.get_value(
							"Hbs Cloud IP Master",
							ip,
							["vendor", "acronis", "total_ram", "used_ram", "pending_ram"],
							(r) => {
								selectedMaster = r || {};
								d.set_value("vendor", r?.vendor || "");
								d.set_value("acronis", r?.acronis || "");
								renderIpDetails(d);
							}
						);
					},
				},
				{ fieldname: "ip_details_html", fieldtype: "HTML" },
				{ label: __("Vendor"), fieldname: "vendor", fieldtype: "Data", read_only: 1 },
				{ label: __("Acronis"), fieldname: "acronis", fieldtype: "Data", read_only: 1 },
				{ label: __("Party Name"), fieldname: "company_name", fieldtype: "Data", reqd: 1 },
				{ label: __("Port"), fieldname: "port", fieldtype: "Data" },
				{ label: __("Users"), fieldname: "no_of_users", fieldtype: "Data", description: __("1 user = 1 GB RAM"), onchange: () => renderIpDetails(d) },
				{ fieldtype: "Column Break" },
				{ label: __("Extra RAM"), fieldname: "extra_ram", fieldtype: "Data", onchange: () => renderIpDetails(d) },
				{ label: __("Status"), fieldname: "status", fieldtype: "Select", options: STATUS_OPTIONS.join("\n"), onchange: () => renderIpDetails(d) },
				{ label: __("Remarks"), fieldname: "remarks", fieldtype: "Data" },
				{ label: __("Name"), fieldname: "contact_name", fieldtype: "Data" },
				{ label: __("Number"), fieldname: "number", fieldtype: "Data" },
				{ label: __("Mail ID"), fieldname: "mail_id", fieldtype: "Data" },
			],
			primary_action_label: __("Add Row"),
			primary_action: (values) => {
				frappe.call({
					method: "hbs_crm.hbs_crm.cloud_ip_sheet_api.create_cloud_ip_row",
					args: { data: JSON.stringify(values) },
					freeze: true,
					callback: (r) => {
						if (r && !r.exc) {
							d.hide();
							frappe.show_alert({ message: __("Row added!"), indicator: "green" });
							this.fetchData();
						}
					},
				});
			},
		});
		d.show();
	}

	openImportDialog(isMaster) {
		const method = isMaster
			? "hbs_crm.hbs_crm.doctype.hbs_cloud_ip_master.hbs_cloud_ip_master.import_cloud_ip_master_excel"
			: "hbs_crm.hbs_crm.doctype.hbs_cloud_ip.hbs_cloud_ip.import_cloud_ip_excel";
		const d = new frappe.ui.Dialog({
			title: isMaster ? __("Import IP Master Excel") : __("Import Cloud IP Client Excel"),
			fields: [
				{
					label: __("Excel / CSV File"),
					fieldname: "file_url",
					fieldtype: "Attach",
					reqd: 1,
					description: isMaster
						? __("Columns: IP, VENDOR, ACRONIS, TOTAL RAM")
						: __("Columns: IP, PORT, COMPANY NAME, NO OF USERS, EXTRA RAM, STATUS, REMARKS, ACRONIS, NAME, NUMBER, MAIL ID"),
				},
			],
			primary_action_label: __("Import"),
			primary_action: (values) => {
				frappe.call({
					method,
					args: { file_url: values.file_url },
					freeze: true,
					callback: (r) => {
						if (r && r.message) {
							d.hide();
							frappe.msgprint(r.message.message);
							this.fetchData();
						}
					},
				});
			},
		});
		d.show();
	}
}
