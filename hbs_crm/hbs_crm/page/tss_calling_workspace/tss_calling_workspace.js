frappe.pages["tss-calling-workspace"].on_page_load = function (wrapper) {
	new TssCallingWorkspace(wrapper);
};

frappe.pages["tss-calling-workspace"].on_page_show = function () {
	if (frappe.app && frappe.app.sidebar && frappe.app.sidebar.setup) {
		setTimeout(() => {
			if (!$(".body-sidebar .sidebar-item-container").length) {
				frappe.app.sidebar.setup("HBS CRM");
			}
		}, 100);
	}
};

class TssCallingWorkspace {
	constructor(wrapper) {
		this.wrapper = wrapper;
		this.page = frappe.ui.make_app_page({
			parent: wrapper,
			title: __("TSS Calling Workspace"),
			single_column: true,
		});

		this.state = {
			calling_executive: "",
			crm_status: "",
			search: "",
			include_expired: 0,
			page: 1,
			limit: 100,
			is_manager: false,
			executive_summary: [],
			rows: [],
			total_count: 0,
		};

		this.page.set_primary_action(__("Refresh"), () => this.fetchData(), "refresh");
		this.renderShell();
		this.fetchData();
	}

	formatDate(val) {
		if (!val || val === "-" || val === "None" || val === "null") return "—";
		const s = String(val).trim();
		const m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
		if (m) {
			return `${m[3].padStart(2, "0")}-${m[2].padStart(2, "0")}-${m[1]}`;
		}
		return s;
	}

	renderShell() {
		this.$container = $(`
			<div class="cw-container">
				<div id="cw-summary-area" style="display:none;"></div>
				<div class="cw-toolbar">
					<input type="text" id="cw-search" class="form-control" style="flex: 1; min-width: 220px;" placeholder="${__("Search Party, Serial No, or Mobile...")}" />
					<select id="cw-status-filter" class="form-control" style="width: 170px;">
						<option value="">${__("All Statuses")}</option>
						<option value="__PENDING__">${__("Pending / Open")}</option>
						<option value="Sold">${__("Sold")}</option>
						<option value="Lost">${__("Lost")}</option>
					</select>
					<select id="cw-exec-filter" class="form-control" style="width: 210px; display:none;">
						<option value="">${__("All Calling Executives")}</option>
					</select>
					<label id="cw-expired-wrap" style="display:none; align-items:center; gap:6px; margin:0; font-size:12px; cursor:pointer;">
						<input type="checkbox" id="cw-include-expired" />
						<span>${__("Include Expired")}</span>
					</label>
				</div>
				<div class="cw-table-wrap">
					<table class="cw-table">
						<thead>
							<tr>
								<th>${__("Party & Serial")}</th>
								<th>${__("Contact")}</th>
								<th>${__("Expiry Date")}</th>
								<th>${__("Visible Till")}</th>
								<th class="cw-mgr-col" style="display:none;">${__("Calling Exec")}</th>
								<th>${__("CRM Status")}</th>
								<th>${__("Follow-up Date")}</th>
								<th>${__("Last Remark")}</th>
								<th>${__("Actions")}</th>
							</tr>
						</thead>
						<tbody id="cw-tbody">
							<tr><td colspan="9" class="text-center text-muted py-4">${__("Loading...")}</td></tr>
						</tbody>
					</table>
				</div>
				<div class="cw-pagination" id="cw-pagination"></div>
			</div>
		`).appendTo(this.page.main);

		let searchTimer = null;
		this.$container.find("#cw-search").on("input", (e) => {
			clearTimeout(searchTimer);
			searchTimer = setTimeout(() => {
				this.state.search = $(e.target).val() || "";
				this.state.page = 1;
				this.fetchData();
			}, 300);
		});

		this.$container.find("#cw-status-filter").on("change", (e) => {
			this.state.crm_status = $(e.target).val() || "";
			this.state.page = 1;
			this.fetchData();
		});

		this.$container.find("#cw-exec-filter").on("change", (e) => {
			this.state.calling_executive = $(e.target).val() || "";
			this.state.page = 1;
			this.fetchData();
		});

		this.$container.find("#cw-include-expired").on("change", (e) => {
			this.state.include_expired = $(e.target).is(":checked") ? 1 : 0;
			this.state.page = 1;
			this.fetchData();
		});
	}

	fetchData() {
		frappe.call({
			method: "hbs_crm.hbs_crm.calling_workspace_api.get_calling_workspace_data",
			args: {
				calling_executive: this.state.calling_executive,
				crm_status: this.state.crm_status,
				search: this.state.search,
				include_expired: this.state.include_expired,
				page: this.state.page,
				limit: this.state.limit,
			},
			callback: (r) => {
				if (!r || !r.message) return;
				const data = r.message;
				this.state.is_manager = !!data.is_manager;
				this.state.executive_summary = data.executive_summary || [];
				this.state.rows = data.rows || [];
				this.state.total_count = data.total_count || 0;
				this.renderManagerControls();
				this.renderSummaryCards();
				this.renderTable();
				this.renderPagination();
			},
		});
	}

	renderManagerControls() {
		if (!this.state.is_manager) return;
		this.$container.find("#cw-exec-filter, #cw-expired-wrap, .cw-mgr-col").show();
		this.$container.find("#cw-expired-wrap").css("display", "inline-flex");

		const $sel = this.$container.find("#cw-exec-filter");
		const cur = this.state.calling_executive;
		let opts = `<option value="">${__("All Calling Executives")}</option>`;
		this.state.executive_summary.forEach((ex) => {
			const selected = cur === ex.executive ? "selected" : "";
			opts += `<option value="${frappe.utils.escape_html(ex.executive)}" ${selected}>${frappe.utils.escape_html(ex.full_name)} (${ex.active_count})</option>`;
		});
		$sel.html(opts);
	}

	renderSummaryCards() {
		const $area = this.$container.find("#cw-summary-area");
		if (!this.state.is_manager || !this.state.executive_summary.length) {
			$area.hide().empty();
			return;
		}
		$area.show();
		let html = `<div class="cw-summary-grid">`;
		this.state.executive_summary.forEach((ex) => {
			const isActive = this.state.calling_executive === ex.executive ? "active" : "";
			html += `
				<div class="cw-exec-card ${isActive}" data-exec="${frappe.utils.escape_html(ex.executive)}">
					<div class="cw-exec-name" title="${frappe.utils.escape_html(ex.executive)}">${frappe.utils.escape_html(ex.full_name)}</div>
					<div class="cw-exec-stats">
						<span>Assigned: <b>${ex.active_count || 0}</b></span>
						<span style="color:#d97706;">Pending: <b>${ex.pending_count || 0}</b></span>
						<span style="color:#16a34a;">Sold: <b>${ex.sold_count || 0}</b></span>
						<span style="color:#dc2626;">Lost: <b>${ex.lost_count || 0}</b></span>
					</div>
				</div>
			`;
		});
		html += `</div>`;
		$area.html(html);

		$area.find(".cw-exec-card").on("click", (e) => {
			const exec = $(e.currentTarget).attr("data-exec");
			this.state.calling_executive = this.state.calling_executive === exec ? "" : exec;
			this.state.page = 1;
			this.fetchData();
		});
	}

	renderTable() {
		const $tbody = this.$container.find("#cw-tbody");
		const colSpan = this.state.is_manager ? 9 : 8;
		if (!this.state.rows.length) {
			$tbody.html(`<tr><td colspan="${colSpan}" class="text-center text-muted py-5">${__("No active calling records found.")}</td></tr>`);
			return;
		}

		let html = "";
		this.state.rows.forEach((r) => {
			const contactParts = [];
			if (r.contact_person && r.contact_person !== "-") {
				contactParts.push(`<div style="font-weight:600;font-size:12px;color:#0f172a;">${frappe.utils.escape_html(r.contact_person)}</div>`);
			}
			if (r.mobile) {
				const escM = frappe.utils.escape_html(r.mobile);
				contactParts.push(`<a href="tel:${escM}" style="color:#2563eb;font-weight:600;">${escM}</a>`);
			}
			if (r.phone && r.phone !== r.mobile) {
				const escP = frappe.utils.escape_html(r.phone);
				contactParts.push(`<a href="tel:${escP}" style="color:#475569;">${escP}</a>`);
			}
			if (r.email_id) {
				const escE = frappe.utils.escape_html(r.email_id);
				contactParts.push(`<div style="font-size:11px;color:#64748b;">${escE}</div>`);
			}
			const contactHtml = contactParts.length ? contactParts.join("") : "—";

			const visBadge = r.is_expired
				? `<span class="cw-badge-exp cw-badge-closed">${this.formatDate(r.calling_visible_date)} (Closed)</span>`
				: `<span class="cw-badge-exp cw-badge-active">${this.formatDate(r.calling_visible_date)}</span>`;

			const statusLower = String(r.crm_status || "PENDING").toLowerCase();
			const isSold = ["sold", "won", "renewed", "closed - won"].includes(statusLower);
			const isLost = ["lost", "not interested", "closed - lost"].includes(statusLower);

			const mgrCell = this.state.is_manager
				? `<td>${frappe.utils.escape_html(r.calling_executive_name || r.calling_executive || "—")}</td>`
				: "";

			const escRemark = frappe.utils.escape_html(r.last_remark || "—");
			const metaParts = [];
			if (r.license && r.license !== "-") metaParts.push(frappe.utils.escape_html(r.license));
			if (r.tally_version && r.tally_version !== "-") metaParts.push(`v${frappe.utils.escape_html(r.tally_version)}`);
			if (r.crm_stage) metaParts.push(frappe.utils.escape_html(r.crm_stage));
			if (r.crm_priority) metaParts.push(`Prio: ${frappe.utils.escape_html(r.crm_priority)}`);

			html += `
				<tr data-name="${frappe.utils.escape_html(r.name)}">
					<td>
						<div>
							<a href="#" class="cw-party-link" data-name="${frappe.utils.escape_html(r.name)}" style="font-weight:700;color:#1d4ed8;text-decoration:none;">
								${frappe.utils.escape_html(r.party_name)}
							</a>
						</div>
						<div style="font-size:11px;color:#475569;">Serial: <b>${frappe.utils.escape_html(r.serial_no)}</b></div>
						${metaParts.length ? `<div style="font-size:11px;color:#64748b;margin-top:2px;">${metaParts.join(" &bull; ")}</div>` : ""}
					</td>
					<td>${contactHtml}</td>
					<td style="white-space:nowrap;">${this.formatDate(r.expiry_date)}</td>
					<td style="white-space:nowrap;">${visBadge}</td>
					${mgrCell}
					<td>
						<select class="form-control cw-status-select" data-name="${frappe.utils.escape_html(r.name)}">
							<option value="PENDING" ${!isSold && !isLost ? "selected" : ""}>PENDING</option>
							<option value="Sold" ${isSold ? "selected" : ""}>Sold</option>
							<option value="Lost" ${isLost ? "selected" : ""}>Lost</option>
						</select>
					</td>
					<td>
						<input type="date" class="form-control cw-fup-input" data-name="${frappe.utils.escape_html(r.name)}" value="${frappe.utils.escape_html(r.follow_up_date || "")}" />
					</td>
					<td>
						<div class="cw-remark-preview" title="${escRemark}">${escRemark}</div>
						${r.last_remarks_date ? `<div style="font-size:11px;color:#94a3b8;">${this.formatDate(r.last_remarks_date)}</div>` : ""}
					</td>
					<td style="white-space:nowrap;">
						<button class="btn btn-xs btn-default cw-btn-details" data-name="${frappe.utils.escape_html(r.name)}" style="margin-right:4px;">
							${__("Details")}
						</button>
						<button class="btn btn-xs btn-primary cw-btn-remark" data-name="${frappe.utils.escape_html(r.name)}">
							${__("Remark / History")}
						</button>
					</td>
				</tr>
			`;
		});

		$tbody.html(html);

		$tbody.find(".cw-party-link, .cw-btn-details").on("click", (e) => {
			e.preventDefault();
			const name = $(e.currentTarget).attr("data-name");
			this.openPersonDetailDialog(name);
		});

		$tbody.find(".cw-status-select").on("change", (e) => {
			const $el = $(e.currentTarget);
			const name = $el.attr("data-name");
			const val = $el.val();
			this.saveQuickUpdate(name, { crm_status: val });
		});

		$tbody.find(".cw-fup-input").on("change", (e) => {
			const $el = $(e.currentTarget);
			const name = $el.attr("data-name");
			const val = $el.val();
			if (val) {
				this.saveQuickUpdate(name, { follow_up_date: val });
			}
		});

		$tbody.find(".cw-btn-remark").on("click", (e) => {
			const name = $(e.currentTarget).attr("data-name");
			this.openRemarkHistoryDialog(name);
		});
	}

	openPersonDetailDialog(name) {
		const r = this.state.rows.find((x) => String(x.name) === String(name));
		if (!r) return;
		const val = (v) => frappe.utils.escape_html(v && v !== "-" ? String(v) : "—");
		const dVal = (v) => (v ? this.formatDate(v) : "—");

		const html = `
			<div class="cw-detail-grid">
				<div class="cw-detail-card" style="border-top-color:#8b5cf6;">
					<div class="cw-detail-card-title" style="background:#f3e8ff;color:#6d28d9;">Serial &amp; License Details</div>
					<div class="cw-detail-item"><label>TSS Tally Serial</label><div class="cw-detail-val">${val(r.serial_no)}</div></div>
					<div class="cw-detail-item"><label>License</label><div class="cw-detail-val">${val(r.license)}</div></div>
					<div class="cw-detail-item"><label>Tally Version</label><div class="cw-detail-val">${val(r.tally_version)}</div></div>
					<div class="cw-detail-item"><label>TSS Expiry Date</label><div class="cw-detail-val">${dVal(r.acc_expiry_date)}</div></div>
					<div class="cw-detail-item"><label>Portal Expiry Date</label><div class="cw-detail-val" style="color:#dc2626;background:#fef2f2;border-color:#fecaca;">${dVal(r.portal_expiry_date)}</div></div>
				</div>
				<div class="cw-detail-card" style="border-top-color:#0ea5e9;">
					<div class="cw-detail-card-title" style="background:#e0f2fe;color:#0369a1;">Party Details</div>
					<div class="cw-detail-item"><label>Account / Company Name</label><div class="cw-detail-val">${val(r.party_name)}</div></div>
					<div class="cw-detail-item"><label>Contact Person</label><div class="cw-detail-val">${val(r.contact_person)}</div></div>
					<div class="cw-detail-item"><label>Mobile Number</label><div class="cw-detail-val">${val(r.mobile)}</div></div>
					<div class="cw-detail-item"><label>Phone Number</label><div class="cw-detail-val">${val(r.phone)}</div></div>
					<div class="cw-detail-item"><label>Email ID</label><div class="cw-detail-val">${val(r.email_id)}</div></div>
				</div>
				<div class="cw-detail-card" style="border-top-color:#f59e0b;">
					<div class="cw-detail-card-title" style="background:#fef3c7;color:#b45309;">Usage &amp; Priority</div>
					<div class="cw-detail-item"><label>Monthly Active Users (MAU)</label><div class="cw-detail-val">${val(r.mau)}</div></div>
					<div class="cw-detail-item"><label>Quarterly Active Users (QAU)</label><div class="cw-detail-val">${val(r.qau)}</div></div>
					<div class="cw-detail-item"><label>CRM Priority</label><div class="cw-detail-val">${val(r.crm_priority)}</div></div>
					<div class="cw-detail-item"><label>RFM Segment</label><div class="cw-detail-val">${val(r.rfm_segment)}</div></div>
					<div class="cw-detail-item"><label>Reference Status</label><div class="cw-detail-val">${val(r.crm_ref)}</div></div>
				</div>
				<div class="cw-detail-card" style="border-top-color:#10b981;">
					<div class="cw-detail-card-title" style="background:#d1fae5;color:#047857;">Executive Details</div>
					<div class="cw-detail-item"><label>Executive 1</label><div class="cw-detail-val">${val(r.crm_ex_1)}</div></div>
					<div class="cw-detail-item"><label>CRM Status</label><div class="cw-detail-val">${val(r.crm_status)}</div></div>
					<div class="cw-detail-item"><label>CRM Stage</label><div class="cw-detail-val">${val(r.crm_stage)}</div></div>
					<div class="cw-detail-item"><label>Follow-up Date</label><div class="cw-detail-val">${dVal(r.follow_up_date)}</div></div>
				</div>
			</div>
		`;

		const d = new frappe.ui.Dialog({
			title: __("Person Detail — {0}", [r.party_name || r.serial_no]),
			size: "extra-large",
			fields: [{ fieldname: "detail_html", fieldtype: "HTML", options: html }],
			primary_action_label: __("Log Remark / Update"),
			primary_action: () => {
				d.hide();
				this.openRemarkHistoryDialog(name);
			},
		});
		d.show();
	}

	saveQuickUpdate(name, payload) {
		frappe.call({
			method: "hbs_crm.hbs_crm.calling_workspace_api.update_calling_record",
			args: Object.assign({ name }, payload),
			callback: (r) => {
				if (r && !r.exc && r.message) {
					frappe.show_alert({ message: __("Updated"), indicator: "green" });
					this.fetchData();
				}
			},
		});
	}

	openRemarkHistoryDialog(name) {
		const row = this.state.rows.find((x) => String(x.name) === String(name));
		const d = new frappe.ui.Dialog({
			title: __("Log Remark & History — {0}", [row ? row.party_name : name]),
			size: "large",
			fields: [
				{
					label: __("CRM Status"),
					fieldname: "crm_status",
					fieldtype: "Select",
					options: "PENDING\nSold\nLost",
					default: row ? row.crm_status : "PENDING",
				},
				{
					fieldname: "col_1",
					fieldtype: "Column Break",
				},
				{
					label: __("Follow-up Date"),
					fieldname: "follow_up_date",
					fieldtype: "Date",
					default: row ? row.follow_up_date : undefined,
				},
				{
					fieldname: "sec_rem",
					fieldtype: "Section Break",
				},
				{
					label: __("New Calling Remark"),
					fieldname: "remark",
					fieldtype: "Small Text",
					reqd: 1,
					description: __("This remark is also logged directly into Hbs Tally Renewal's activity timeline."),
				},
				{
					fieldname: "history_html",
					fieldtype: "HTML",
					options: `<div id="cw-history-box" style="margin-top:10px; max-height:260px; overflow-y:auto; border:1px solid #e2e8f0; border-radius:6px; padding:10px; background:#f8fafc;">
						<span class="text-muted">${__("Loading remarks history...")}</span>
					</div>`,
				},
			],
			primary_action_label: __("Save Remark"),
			primary_action: (values) => {
				frappe.call({
					method: "hbs_crm.hbs_crm.calling_workspace_api.update_calling_record",
					args: {
						name: name,
						crm_status: values.crm_status,
						follow_up_date: values.follow_up_date,
						remark: values.remark,
					},
					freeze: true,
					callback: (r) => {
						if (r && !r.exc && r.message) {
							d.hide();
							frappe.show_alert({ message: __("Remark logged & synced!"), indicator: "green" });
							this.fetchData();
						}
					},
				});
			},
		});

		frappe.call({
			method: "hbs_crm.hbs_crm.calling_workspace_api.get_calling_record_history",
			args: { name },
			callback: (r) => {
				const $box = d.$wrapper.find("#cw-history-box");
				if (!r || !r.message) return;
				const acts = r.message.activities || [];
				if (!acts.length) {
					$box.html(`<span class="text-muted">${__("No remarks logged yet.")}</span>`);
					return;
				}
				let histHtml = `<div style="font-weight:600;font-size:12px;margin-bottom:8px;color:#334155;">${__("Remarks History ({0})", [acts.length])}</div>`;
				acts.forEach((a) => {
					histHtml += `
						<div style="background:#fff;border:1px solid #e2e8f0;border-radius:6px;padding:8px 10px;margin-bottom:8px;">
							<div style="font-size:11px;color:#64748b;margin-bottom:3px;">
								<b>${frappe.utils.escape_html(a.user)}</b> &bull; ${frappe.utils.escape_html(a.date_time ? frappe.datetime.str_to_user(a.date_time) : "")}
							</div>
							<div style="font-size:13px;color:#0f172a;white-space:pre-wrap;">${frappe.utils.escape_html(a.remark)}</div>
						</div>
					`;
				});
				$box.html(histHtml);
			},
		});

		d.show();
	}

	renderPagination() {
		const $pag = this.$container.find("#cw-pagination");
		const total = this.state.total_count;
		if (!total) {
			$pag.empty();
			return;
		}
		const totalPages = Math.max(1, Math.ceil(total / this.state.limit));
		const start = (this.state.page - 1) * this.state.limit + 1;
		const end = Math.min(total, this.state.page * this.state.limit);

		$pag.html(`
			<div>${__("Showing {0}–{1} of {2} records", [start, end, total])}</div>
			<div style="display:flex;gap:6px;">
				<button class="btn btn-xs btn-default" id="cw-prev" ${this.state.page <= 1 ? "disabled" : ""}>${__("Previous")}</button>
				<span style="padding:2px 6px;">${__("Page {0} of {1}", [this.state.page, totalPages])}</span>
				<button class="btn btn-xs btn-default" id="cw-next" ${this.state.page >= totalPages ? "disabled" : ""}>${__("Next")}</button>
			</div>
		`);

		$pag.find("#cw-prev").on("click", () => {
			if (this.state.page > 1) {
				this.state.page--;
				this.fetchData();
			}
		});
		$pag.find("#cw-next").on("click", () => {
			if (this.state.page < totalPages) {
				this.state.page++;
				this.fetchData();
			}
		});
	}
}
