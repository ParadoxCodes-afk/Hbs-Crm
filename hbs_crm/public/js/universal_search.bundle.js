(() => {
	const esc = (v) => frappe.utils.escape_html(String(v == null || v === "" ? "-" : v));
	const fmtDate = (v) => (v && window.moment ? moment(v).format("DD-MM-YYYY") : esc(v));
	const fmtINR = (v) => `₹ ${Number(v || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

	const getCurrentFY = () => {
		const now = new Date();
		const y = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
		return { from: `${y}-04-01`, to: frappe.datetime.get_today() };
	};

	const injectStyles = () => {
		if (document.getElementById("hbs-us-styles")) return;
		$("head").append(`
			<style id="hbs-us-styles">
				@keyframes hbsUsPopIn {
					from { opacity: 0; transform: translateY(-12px) scale(0.98); }
					to { opacity: 1; transform: translateY(0) scale(1); }
				}
				.hbs-us-modal .modal-dialog { max-width: 920px; width: 94%; margin-top: 4.5vh; animation: hbsUsPopIn 0.18s cubic-bezier(0.16, 1, 0.3, 1); }
				.hbs-us-modal .modal-header { display: none !important; }
				.hbs-us-modal .modal-content {
					background: rgba(255, 255, 255, 0.88);
					backdrop-filter: blur(22px) saturate(160%);
					-webkit-backdrop-filter: blur(22px) saturate(160%);
					border: 1px solid rgba(255, 255, 255, 0.65);
					border-radius: 18px;
					box-shadow: 0 28px 70px rgba(15, 23, 42, 0.25), 0 0 0 1px rgba(15, 23, 42, 0.06);
					overflow: hidden;
				}
				.hbs-us-modal .modal-body { padding: 16px 18px; }
				.hbs-us-bar {
					display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
					padding: 8px 12px; border-radius: 12px;
					background: rgba(255, 255, 255, 0.9);
					border: 1px solid rgba(148, 163, 184, 0.28);
					box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
				}
				#hbs-us-input {
					flex: 1; min-width: 210px; border: none; background: transparent;
					font-size: 14px; font-weight: 500; color: #0f172a; padding: 4px 6px; outline: none; box-shadow: none;
				}
				.hbs-us-date {
					border: 1px solid rgba(148, 163, 184, 0.3); border-radius: 8px;
					background: rgba(248, 250, 252, 0.9); font-size: 11px; padding: 4px 8px; color: #334155;
				}
				.hbs-us-kpis {
					display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; margin: 12px 0;
				}
				@media (max-width: 720px) { .hbs-us-kpis { grid-template-columns: repeat(2, 1fr); } }
				.hbs-us-kpi {
					padding: 9px 11px; border-radius: 11px; background: rgba(255, 255, 255, 0.72);
					border: 1px solid rgba(148, 163, 184, 0.22); cursor: pointer;
					transition: transform 0.14s ease, background 0.14s ease, border-color 0.14s ease;
				}
				.hbs-us-kpi:hover { transform: translateY(-1px); background: #fff; border-color: rgba(59, 130, 246, 0.35); }
				.hbs-us-kpi.active { background: #fff; border-color: #3b82f6; box-shadow: 0 4px 12px rgba(59, 130, 246, 0.12); }
				.hbs-us-kpi-lbl { font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: #64748b; }
				.hbs-us-kpi-val { font-size: 15px; font-weight: 800; color: #0f172a; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
				.hbs-us-section-title {
					font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em;
					color: #64748b; margin: 12px 2px 6px; display: flex; justify-content: space-between; align-items: center;
				}
				.hbs-us-list {
					background: rgba(255, 255, 255, 0.78); border: 1px solid rgba(148, 163, 184, 0.22);
					border-radius: 12px; overflow: hidden;
				}
				.hbs-us-item {
					display: flex; justify-content: space-between; align-items: center; gap: 12px;
					padding: 9px 13px; border-bottom: 1px solid rgba(148, 163, 184, 0.15);
					text-decoration: none !important; color: inherit;
					transition: background 0.14s ease, padding-left 0.14s ease;
				}
				.hbs-us-item:last-child { border-bottom: none; }
				.hbs-us-item:hover { background: rgba(59, 130, 246, 0.07); padding-left: 17px; }
				.hbs-us-main { min-width: 0; flex: 1; }
				.hbs-us-title { font-size: 13px; font-weight: 600; color: #0f172a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
				.hbs-us-sub { font-size: 11px; color: #64748b; margin-top: 1px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
				.hbs-us-right { text-align: right; flex-shrink: 0; display: flex; align-items: center; gap: 8px; }
				.hbs-us-chip { font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: #f1f5f9; color: #334155; }
				.hbs-us-serial { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; background: #eef2ff; color: #3730a3; padding: 1px 6px; border-radius: 5px; }
			</style>
		`);
	};

	const renderListSection = (key, label, color, itemsHtml, extraRight = "") => {
		if (!itemsHtml) return "";
		return `
			<div class="hbs-us-sec" data-sec="${key}">
				<div class="hbs-us-section-title">
					<span style="color:${color};">${label}</span>
					${extraRight ? `<span>${extraRight}</span>` : ""}
				</div>
				<div class="hbs-us-list">${itemsHtml}</div>
			</div>`;
	};

	const renderResults = (data, activeFilter = "all") => {
		const leads = data.leads || [];
		const renewals = data.renewals || [];
		const tickets = data.tickets || [];
		const outstanding = data.outstanding || [];
		const billing = data.billing || {};
		const vouchers = billing.vouchers || [];
		const totalPending = outstanding.reduce((s, r) => s + Number(r.pending_amt || 0), 0);

		const kpis = [
			{ key: "leads", lbl: __("Leads"), val: String(leads.length), color: "#2563eb" },
			{ key: "renewals", lbl: __("Renewals"), val: String(renewals.length), color: "#7c3aed" },
			{ key: "tickets", lbl: __("Tickets"), val: String(tickets.length), color: "#0891b2" },
			{ key: "outstanding", lbl: __("Pending"), val: fmtINR(totalPending), color: "#dc2626" },
			{ key: "billing", lbl: __("Billing"), val: fmtINR(billing.total_amount), color: "#15803d" },
		];

		const kpisHtml = `<div class="hbs-us-kpis">${kpis.map((k) => `
			<div class="hbs-us-kpi ${activeFilter === k.key ? "active" : ""}" data-filter="${k.key}">
				<div class="hbs-us-kpi-lbl" style="color:${k.color};">${k.lbl}</div>
				<div class="hbs-us-kpi-val">${k.val}</div>
			</div>`).join("")}</div>`;

		const show = (k) => activeFilter === "all" || activeFilter === k;

		const leadItems = leads.map((r) => `
			<a class="hbs-us-item" href="/desk/hbs-crm-lead/${encodeURIComponent(r.name)}" target="_blank">
				<div class="hbs-us-main">
					<div class="hbs-us-title">${esc(r.company_name)} <span class="hbs-us-serial">${esc(r.tally_serial)}</span></div>
					<div class="hbs-us-sub">#${esc(r.name)} · ${esc(r.contact_name)} · ${esc(r.contact_phone)} · Exec: ${esc(r.executive_1)}</div>
				</div>
				<div class="hbs-us-right"><span class="hbs-us-chip">${esc(r.status)}</span><span>→</span></div>
			</a>`).join("");

		const renItems = renewals.map((r) => `
			<a class="hbs-us-item" href="/desk/hbs-tally-renewal/${encodeURIComponent(r.name)}" target="_blank">
				<div class="hbs-us-main">
					<div class="hbs-us-title">${esc(r.cc_acc_name || r.portal_acc_name)} <span class="hbs-us-serial">${esc(r.tally_serial)}</span></div>
					<div class="hbs-us-sub">#${esc(r.name)} · ${esc(r.cc_mobile)} · Exp: ${fmtDate(r.acc_expiry_date)} · Exec: ${esc(r.crm_ex_1)}</div>
				</div>
				<div class="hbs-us-right"><span class="hbs-us-chip">${esc(r.crm_ref)} / ${esc(r.crm_status)}</span><span>→</span></div>
			</a>`).join("");

		const ticketItems = tickets.map((r) => `
			<a class="hbs-us-item" href="/desk/support_ticket/${encodeURIComponent(r.name)}" target="_blank">
				<div class="hbs-us-main">
					<div class="hbs-us-title">${esc(r.party_name)} <span class="hbs-us-serial">${esc(r.serial_no)}</span></div>
					<div class="hbs-us-sub">${esc(r.name)} · ${esc(r.call_source)} / ${esc(r.call_type)} · ${esc(r.contact_phone)} · Exec: ${esc(r.executive)}</div>
				</div>
				<div class="hbs-us-right"><span class="hbs-us-chip">${esc(r.status)}</span><span>→</span></div>
			</a>`).join("");

		const outItems = outstanding.map((r) => `
			<a class="hbs-us-item" href="/desk/hbs-outstanding/${encodeURIComponent(r.name)}" target="_blank">
				<div class="hbs-us-main">
					<div class="hbs-us-title">${esc(r.party_name || r.company_name)} <span class="hbs-us-chip">${esc(r.bill_no || r.name)}</span></div>
					<div class="hbs-us-sub">Bill: ${fmtDate(r.bill_date)} · Overdue: ${esc(r.overdue_days)}d · Exec: ${esc(r.executive_1)}</div>
				</div>
				<div class="hbs-us-right"><span style="color:#b91c1c; font-weight:700; font-size:13px;">${fmtINR(r.pending_amt)}</span><span>→</span></div>
			</a>`).join("");

		const billItems = vouchers.map((r) => `
			<div class="hbs-us-item">
				<div class="hbs-us-main">
					<div class="hbs-us-title">${esc(r.party_name || r.company_name)} <span class="hbs-us-serial">${esc(r.serial_no)}</span></div>
					<div class="hbs-us-sub">${esc(r.vch_no || r.name)} · ${fmtDate(r.voucher_date)} · ${esc(r.item_name)} · Exec: ${esc(r.executive)}</div>
				</div>
				<div class="hbs-us-right"><span style="color:#15803d; font-weight:700; font-size:13px;">${fmtINR(r.amount)}</span></div>
			</div>`).join("");

		const sections = [
			show("leads") ? renderListSection("leads", `${__("Leads")} (${leads.length})`, "#2563eb", leadItems) : "",
			show("renewals") ? renderListSection("renewals", `${__("Renewals")} (${renewals.length})`, "#7c3aed", renItems) : "",
			show("tickets") ? renderListSection("tickets", `${__("Support Tickets")} (${tickets.length})`, "#0891b2", ticketItems) : "",
			show("outstanding") ? renderListSection("outstanding", `${__("Pending Outstanding")} (${outstanding.length})`, "#dc2626", outItems, `Total: ${fmtINR(totalPending)}`) : "",
			show("billing") ? renderListSection("billing", `${__("Billing / Incentive")} (${billing.bill_count || 0})`, "#15803d", billItems, `Gross: ${fmtINR(billing.total_amount)} · Net: ${fmtINR(billing.total_actual_amt)}`) : "",
		].filter(Boolean).join("");

		return kpisHtml + (sections || `<div class="text-muted text-center" style="padding:26px; font-size:13px;">${__("No matching records found.")}</div>`);
	};

	const openUniversalSearch = () => {
		const $existing = $("#hbs-us-input:visible");
		if ($existing.length) {
			$existing.focus();
			return;
		}
		injectStyles();
		const fy = getCurrentFY();
		let activeXhr = null;
		let debounceTimer = null;
		let lastData = null;
		let activeFilter = "all";

	const SEARCH_SVG = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0;"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>`;

	const bodyHtml = `
			<div class="hbs-us-bar">
				<span style="color:#64748b; display:flex; align-items:center;">${SEARCH_SVG}</span>
				<input type="text" id="hbs-us-input" placeholder="${__("Search Party, Serial No, Mobile, Email, Bill No, Lead or Ticket...")}">
				<select id="hbs-us-preset" class="hbs-us-date">
					<option value="fy">${__("Current FY")}</option>
					<option value="12m">${__("Last 12M")}</option>
					<option value="all">${__("All Time")}</option>
					<option value="custom">${__("Custom")}</option>
				</select>
				<input type="date" id="hbs-us-from" class="hbs-us-date" value="${fy.from}">
				<input type="date" id="hbs-us-to" class="hbs-us-date" value="${fy.to}">
				<button type="button" id="hbs-us-close" class="btn btn-xs btn-default" style="border-radius:8px; padding:4px 8px;" title="${__("Close (Esc)")}">✕</button>
			</div>
			<div id="hbs-us-results" style="max-height:66vh; overflow-y:auto; padding-right:2px;">
				<div class="text-muted text-center" style="padding:32px 16px; font-size:13px;">${__("Type at least 2 characters to search across Leads, Renewals, Tickets, Pending Outstanding, and Billing.")}</div>
			</div>`;

		const d = new frappe.ui.Dialog({
			title: "",
			size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "search_ui", options: bodyHtml }],
		});
		d.$wrapper.addClass("hbs-us-modal");
		d.show();
		$(".modal-backdrop").last().css({ "backdrop-filter": "blur(8px)", "background-color": "rgba(15, 23, 42, 0.42)" });

		const $w = d.$wrapper;
		const $q = $w.find("#hbs-us-input");
		const $preset = $w.find("#hbs-us-preset");
		const $from = $w.find("#hbs-us-from");
		const $to = $w.find("#hbs-us-to");
		const $res = $w.find("#hbs-us-results");

		$w.find("#hbs-us-close").on("click", () => d.hide());
		$res.on("click", ".hbs-us-kpi", function () {
			const clicked = $(this).attr("data-filter");
			activeFilter = activeFilter === clicked ? "all" : clicked;
			if (lastData) $res.html(renderResults(lastData, activeFilter));
		});

		const runSearch = () => {
			const query = ($q.val() || "").trim();
			if (activeXhr && activeXhr.readyState !== 4) {
				activeXhr.abort();
			}
			if (query.length < 2) {
				$res.html(`<div class="text-muted text-center" style="padding:28px; font-size:13px;">${__("Type at least 2 characters to search...")}</div>`);
				return;
			}
			$res.html(`<div class="text-muted text-center" style="padding:24px;"><i class="fa fa-spinner fa-spin"></i> ${__("Searching...")}</div>`);
			activeXhr = frappe.call({
				method: "hbs_crm.hbs_crm.universal_search_api.universal_search",
				type: "GET",
				args: { query, from_date: $from.val() || "", to_date: $to.val() || "" },
				callback(r) {
					if (r && r.message) {
						lastData = r.message;
						$res.html(renderResults(lastData, activeFilter));
					}
				},
			});
		};

		const scheduleSearch = () => {
			clearTimeout(debounceTimer);
			debounceTimer = setTimeout(runSearch, 350);
		};

		$q.on("input", scheduleSearch);
		$preset.on("change", () => {
			const p = $preset.val();
			if (p === "fy") {
				$from.val(fy.from);
				$to.val(fy.to);
			} else if (p === "12m") {
				$from.val(frappe.datetime.add_months(frappe.datetime.get_today(), -12));
				$to.val(frappe.datetime.get_today());
			} else if (p === "all") {
				$from.val("");
				$to.val("");
			}
			runSearch();
		});
		$from.add($to).on("change", () => {
			$preset.val("custom");
			runSearch();
		});
		setTimeout(() => $q.focus(), 120);
	};

	const SEARCH_TRIGGER_SVG = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="opacity:0.65; flex-shrink:0;"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>`;

	const makeTriggerHtml = () => `
		<button type="button" id="hbs-universal-search-btn" class="btn btn-default btn-sm" title="${__("Universal Search (Ctrl+Shift+F)")}" style="display:inline-flex; align-items:center; gap:6px; height:28px; padding:0 10px; font-size:12px; font-weight:500; margin-right:6px;">
			${SEARCH_TRIGGER_SVG}
			<span>${__("Search")}</span>
		</button>`;

	let mountTimer = null;
	const mountButton = (attempt = 0) => {
		if (!window.frappe || !frappe.session || !frappe.session.user || frappe.session.user === "Guest") return;
		clearTimeout(mountTimer);
		const $navRight = $(".navbar-right:visible").first();
		if ($navRight.length) {
			if ($navRight.find("#hbs-universal-search-btn").length) return;
			$("#hbs-universal-search-btn").closest("li.nav-item").remove();
			$("#hbs-universal-search-btn").remove();
			const $li = $(`<li class="nav-item" style="display:flex; align-items:center;">${makeTriggerHtml()}</li>`);
			$li.find("#hbs-universal-search-btn").on("click", (e) => { e.preventDefault(); openUniversalSearch(); });
			$navRight.prepend($li);
			return;
		}
		const $actions = $(".page-head .page-actions:visible").first();
		if ($actions.length) {
			if ($actions.find("#hbs-universal-search-btn").length) return;
			$("#hbs-universal-search-btn").remove();
			const $btn = $(makeTriggerHtml());
			$btn.on("click", openUniversalSearch);
			$actions.prepend($btn);
			return;
		}
		if (attempt < 10) {
			mountTimer = setTimeout(() => mountButton(attempt + 1), 150);
			return;
		}
		if (!$("#hbs-universal-search-btn").length) {
			const $btn = $(makeTriggerHtml()).css({ position: "fixed", bottom: "18px", right: "64px", "z-index": 1040, "box-shadow": "0 4px 12px rgba(15,23,42,0.12)" });
			$btn.on("click", openUniversalSearch);
			$("body").append($btn);
		}
	};

	let booted = false;
	const boot = () => {
		if (!window.frappe || !frappe.session || !frappe.session.user || frappe.session.user === "Guest") return;
		if (!booted) {
			booted = true;
			$(document).on("keydown.hbs_universal_search", (e) => {
				if (e.ctrlKey && e.shiftKey && String(e.key || "").toLowerCase() === "f") {
					e.preventDefault();
					openUniversalSearch();
				}
			});
			$(document).on("page-change", mountButton);
		}
		mountButton();
	};

	$(document).on("startup", boot);
	if (window.frappe && frappe.session && frappe.session.user) boot();
})();
