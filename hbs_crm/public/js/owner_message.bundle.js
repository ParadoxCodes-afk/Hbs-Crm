(() => {
	const shownIds = new Set();
	let popupOpen = false;
	const queue = [];

	const nextPopup = () => {
		if (popupOpen || !queue.length) return;
		const msg = queue.shift();
		if (!msg || !msg.name) return nextPopup();
		popupOpen = true;

		const refSlug = msg.reference_doctype ? frappe.router.slug(msg.reference_doctype) : "";
		const hasRef = Boolean(refSlug && msg.reference_name);
		const refUrl = hasRef ? `/desk/${refSlug}/${encodeURIComponent(msg.reference_name)}` : "";
		const esc = frappe.utils.escape_html;

		const sentAt = msg.creation
			? (window.moment ? moment(msg.creation).format("DD-MM-YYYY hh:mm A") : frappe.datetime.str_to_user(msg.creation))
			: "";

		const html = `
			<div style="font-size:13px; line-height:1.5;">
				<div style="margin-bottom:8px; color:var(--text-muted); display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap;">
					<span><b>${__("From:")}</b> ${esc(msg.sender_name || msg.sender || "Owner")}</span>
					${sentAt ? `<span><b>${__("Sent:")}</b> ${esc(sentAt)}</span>` : ""}
				</div>
				${hasRef ? `<div style="margin-bottom:8px;"><b>${__("Regarding:")}</b> <a href="${refUrl}"><b>${esc(msg.reference_doctype)}: ${esc(msg.reference_name)}</b></a></div>` : ""}
				${msg.subject ? `<div style="margin-bottom:8px;"><b>${__("Subject:")}</b> ${esc(msg.subject)}</div>` : ""}
				<div style="background:var(--subtle-fg); border:1px solid var(--border-color); border-radius:6px; padding:10px 12px; white-space:pre-wrap;">${esc(msg.message || "")}</div>
			</div>`;

		const d = new frappe.ui.Dialog({
			title: __("Instruction from Owner"),
			fields: [{ fieldtype: "HTML", options: html }],
			primary_action_label: __("Mark as Read"),
			primary_action() {
				frappe.call({
					method: "hbs_crm.hbs_crm.owner_message_api.mark_owner_message_read",
					type: "POST",
					args: { name: msg.name },
					callback() {
						d.hide();
					},
				});
			},
			onhide() {
				popupOpen = false;
				setTimeout(nextPopup, 150);
			},
		});
		if (hasRef) {
			d.set_secondary_action_label(__("Open Record"));
			d.set_secondary_action(() => {
				d.hide();
				frappe.set_route("Form", msg.reference_doctype, msg.reference_name);
			});
		}
		d.show();
	};

	const enqueuePopup = (msg) => {
		if (!msg || !msg.name || shownIds.has(msg.name)) return;
		shownIds.add(msg.name);
		queue.push(msg);
		nextPopup();
	};

	const checkUnread = () => {
		if (!frappe.session || frappe.session.user === "Guest") return;
		frappe.call({
			method: "hbs_crm.hbs_crm.owner_message_api.get_unread_owner_messages",
			type: "GET",
			callback(r) {
				(r && r.message || []).forEach(enqueuePopup);
			},
		});
	};

	const SUPPORTED_DOCTYPES = new Set(["Hbs Crm Lead", "Hbs Tally Renewal", "support_ticket", "Hbs Outstanding"]);

	const showSendDialog = (opts = {}) => {
		const refDt = opts.refDt || opts.reference_doctype || "";
		const refDn = opts.refDn || opts.reference_name || "";
		const displayLabel = opts.displayLabel || opts.display_label || refDn;
		const recipients = opts.recipients || [];
		const recList = (Array.isArray(recipients) ? recipients : [recipients]).filter(Boolean);
		const labelText = displayLabel || refDn;

		const d = new frappe.ui.Dialog({
			title: __("Send Instruction to Executive"),
			fields: [
				...(refDt && refDn ? [{
					fieldtype: "HTML",
					options: `<div class="alert alert-info" style="margin-bottom:10px; font-size:12px;">${__("Regarding:")} <b>${frappe.utils.escape_html(refDt)} - ${frappe.utils.escape_html(labelText)}</b></div>`,
				}] : []),
				{
					fieldtype: "Check",
					fieldname: "send_to_all",
					label: __("Send to All Executives"),
					default: 0,
					onchange: () => {
						const all = Boolean(d.get_value("send_to_all"));
						d.set_df_property("recipients", "hidden", all ? 1 : 0);
						d.set_df_property("recipients", "reqd", all ? 0 : 1);
					},
				},
				{
					fieldtype: "MultiSelectPills",
					fieldname: "recipients",
					label: __("Executive(s)"),
					reqd: 1,
					get_data: (txt) => frappe.xcall("hbs_crm.hbs_crm.owner_message_api.get_active_executives", { txt: txt || "" }),
				},
				{ fieldtype: "Small Text", fieldname: "message", label: __("Message / Instruction"), reqd: 1 },
			],
			primary_action_label: __("Send"),
			primary_action(values) {
				const selected = d.get_value("recipients") || values.recipients || [];
				if (!values.send_to_all && (!Array.isArray(selected) || !selected.length)) {
					frappe.msgprint(__("Please select at least one Executive."));
					return;
				}
				frappe.call({
					method: "hbs_crm.hbs_crm.owner_message_api.send_owner_message",
					type: "POST",
					args: {
						message: values.message,
						recipients: JSON.stringify(selected),
						send_to_all: values.send_to_all ? 1 : 0,
						reference_doctype: refDt,
						reference_name: refDn,
					},
					freeze: true,
					callback(r) {
						if (r && r.message) {
							d.hide();
							frappe.show_alert({
								message: __("Instruction sent to {0} executive(s).", [r.message.count || 1]),
								indicator: "green",
							});
						}
					},
				});
			},
		});
		d.show();
		if (recList.length) {
			d.set_value("recipients", recList);
		}
	};

	const openSendDialog = (opts) => {
		if (opts && typeof opts === "object" && !opts.originalEvent && !opts.currentTarget) {
			showSendDialog(opts);
			return;
		}
		const route = frappe.get_route ? frappe.get_route() : [];
		const viewType = String(route[0] || "").toLowerCase();
		if (viewType === "form" && window.cur_frm && !cur_frm.is_new() && SUPPORTED_DOCTYPES.has(cur_frm.doctype)) {
			const refDt = cur_frm.doctype;
			const refDn = String(cur_frm.doc.name || "");
			const displayLabel = refDt === "Hbs Tally Renewal" ? String(cur_frm.doc.tally_serial || refDn) : refDn;
			const exec = cur_frm.doc.executive_1 || cur_frm.doc.crm_ex_1 || cur_frm.doc.calling_executive || cur_frm.doc.executive || "";
			showSendDialog({ refDt, refDn, displayLabel, recipients: exec ? [exec] : [] });
			return;
		}
		const listView = window.cur_list || (window.cur_page && cur_page.page && cur_page.page.list_view);
		if (viewType === "list" && listView && SUPPORTED_DOCTYPES.has(listView.doctype)) {
			let docnames = listView.get_checked_items ? listView.get_checked_items(true) : [];
			if (!docnames.length && listView.$result) {
				docnames = listView.$result.find(".list-row-checkbox:checked").map((_, el) => $(el).attr("data-name")).get().filter(Boolean);
			}
			if (docnames.length > 1) {
				frappe.msgprint(__("Please select only 1 record to send an instruction."));
				return;
			}
			if (docnames.length === 1) {
				const refDt = listView.doctype;
				const refDn = String(docnames[0]);
				const row = (listView.data || []).find((d) => String(d.name) === refDn) || {};
				let displayLabel = refDt === "Hbs Tally Renewal" ? String(row.tally_serial || "") : refDn;
				let exec = row.executive_1 || row.crm_ex_1 || row.calling_executive || row.executive || "";
				if (!exec || (refDt === "Hbs Tally Renewal" && !displayLabel)) {
					const fields = refDt === "Hbs Tally Renewal" ? ["tally_serial", "crm_ex_1", "calling_executive"] : refDt === "Hbs Crm Lead" ? ["executive_1"] : ["executive"];
					frappe.db.get_value(refDt, refDn, fields, (val) => {
						if (val) {
							if (refDt === "Hbs Tally Renewal") displayLabel = String(val.tally_serial || refDn);
							exec = exec || val.executive_1 || val.crm_ex_1 || val.calling_executive || val.executive || "";
						}
						showSendDialog({ refDt, refDn, displayLabel: displayLabel || refDn, recipients: exec ? [exec] : [] });
					});
					return;
				}
				showSendDialog({ refDt, refDn, displayLabel: displayLabel || refDn, recipients: exec ? [exec] : [] });
				return;
			}
		}
		showSendDialog({});
	};

	frappe.provide("frappe.hbs_owner_message");
	frappe.hbs_owner_message.open = openSendDialog;

	let canSend = null;
	let mountTimer = null;
	const mountButton = (attempt = 0) => {
		if (!canSend) return;
		clearTimeout(mountTimer);
		const $navRight = $(".navbar-right:visible").first();
		if ($navRight.length) {
			if ($navRight.find("#hbs-owner-msg-btn").length) return;
			$("#hbs-owner-msg-btn").closest("li.nav-item").remove();
			$("#hbs-owner-msg-btn").remove();
			const $li = $(`<li class="nav-item" id="hbs-owner-msg-btn"><a class="nav-link" href="#" title="${__("Send Instruction to Executive")}" style="font-size:15px;">📢</a></li>`);
			$li.on("click", (e) => { e.preventDefault(); openSendDialog(); });
			$navRight.prepend($li);
			return;
		}
		const $actions = $(".page-head .page-actions:visible").first();
		if ($actions.length) {
			if ($actions.find("#hbs-owner-msg-btn").length) return;
			$("#hbs-owner-msg-btn").remove();
			const $btn = $(`<button type="button" id="hbs-owner-msg-btn" class="btn btn-default btn-sm icon-btn" title="${__("Send Instruction to Executive")}" style="margin-right:6px;">📢</button>`);
			$btn.on("click", openSendDialog);
			$actions.prepend($btn);
			return;
		}
		if (attempt < 10) {
			mountTimer = setTimeout(() => mountButton(attempt + 1), 150);
			return;
		}
		if (!$("#hbs-owner-msg-btn").length) {
			const $btn = $(`<button type="button" id="hbs-owner-msg-btn" class="btn btn-default btn-sm icon-btn" title="${__("Send Instruction to Executive")}" style="position:fixed; bottom:18px; right:18px; z-index:1040; box-shadow:0 4px 12px rgba(15,23,42,0.12);">📢</button>`);
			$btn.on("click", openSendDialog);
			$("body").append($btn);
		}
	};

	const initNavbarButton = () => {
		if (!frappe.session || frappe.session.user === "Guest") return;
		if (canSend !== null) {
			mountButton();
			return;
		}
		if (frappe.session.user === "Administrator" || (frappe.user && frappe.user.has_role && frappe.user.has_role("System Manager"))) {
			canSend = true;
			mountButton();
			return;
		}
		frappe.call({
			method: "hbs_crm.hbs_crm.owner_message_api.can_send_owner_message",
			type: "GET",
			callback(r) {
				canSend = Boolean(r && r.message);
				mountButton();
			},
		});
	};

	let booted = false;
	const boot = () => {
		if (!window.frappe || !frappe.session || !frappe.session.user || frappe.session.user === "Guest") return;
		if (!booted) {
			booted = true;
			initNavbarButton();
			checkUnread();
			if (frappe.realtime && frappe.realtime.on) {
				frappe.realtime.on("hbs_owner_message", enqueuePopup);
			}
			$(document).on("page-change", () => {
				mountButton();
				checkUnread();
			});
		} else {
			mountButton();
		}
	};

	$(document).on("startup", boot);
	if (window.frappe && frappe.session && frappe.session.user) {
		boot();
	}
})();
