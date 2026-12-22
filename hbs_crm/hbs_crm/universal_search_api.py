"""Universal 360-degree search across Leads, Renewals, Tickets, Pending Outstanding, and Incentive Billing."""

import frappe
from frappe import _
from frappe.utils import cint, cstr, getdate
from hbs_crm.hbs_crm.services.access_policy import is_owner_or_admin


@frappe.whitelist(methods=["GET"])
def universal_search(query="", from_date=None, to_date=None, limit=15):
	"""Return layered search results with role-based scoping and low memory overhead."""
	user = frappe.session.user
	if not user or user == "Guest":
		frappe.throw(_("Authentication required."), frappe.PermissionError)

	q = cstr(query or "").strip()
	if len(q) < 2:
		return {
			"query": q,
			"leads": [],
			"renewals": [],
			"tickets": [],
			"outstanding": [],
			"billing": {"bill_count": 0, "total_amount": 0, "total_actual_amt": 0, "vouchers": []},
		}

	like_q = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
	like = f"%{like_q}%"
	lim = min(max(cint(limit) or 15, 1), 30)
	privileged = is_owner_or_admin(user)

	# 1. Leads (executive scoped unless Owner/Admin)
	lead_exec_sql = "" if privileged else "AND %s IN (COALESCE(executive_1, ''), COALESCE(executive_2, ''), COALESCE(executive_3, ''))"
	lead_params = [like, like, like, like, like, like] + ([] if privileged else [user]) + [lim]
	leads = frappe.db.sql(
		f"""
		SELECT name, company_name, contact_name, contact_phone, tally_serial, status, lead_type, executive_1, follow_up_date
		FROM `tabHbs Crm Lead`
		WHERE (name LIKE %s OR company_name LIKE %s OR contact_name LIKE %s OR contact_phone LIKE %s OR contact_email LIKE %s OR tally_serial LIKE %s)
		{lead_exec_sql}
		ORDER BY modified DESC
		LIMIT %s
		""",
		lead_params,
		as_dict=True,
	)

	# 2. Renewals (executive scoped unless Owner/Admin)
	ren_exec_sql = "" if privileged else "AND %s IN (COALESCE(crm_ex_1, ''), COALESCE(calling_executive, ''))"
	ren_params = [like, like, like, like, like, like, like, like] + ([] if privileged else [user]) + [lim]
	renewals = frappe.db.sql(
		f"""
		SELECT name, tally_serial, cc_acc_name, portal_acc_name, cc_mobile, crm_ref, crm_status, acc_expiry_date, crm_ex_1
		FROM `tabHbs Tally Renewal`
		WHERE COALESCE(isdeleted, 0) = 0
		  AND (name LIKE %s OR tally_serial LIKE %s OR tss_tally_serial LIKE %s OR cc_acc_name LIKE %s OR portal_acc_name LIKE %s OR cc_mobile LIKE %s OR cc_phone LIKE %s OR cc_email LIKE %s)
		{ren_exec_sql}
		ORDER BY modified DESC
		LIMIT %s
		""",
		ren_params,
		as_dict=True,
	)

	# 3. Support Tickets (visible to all desk users regardless of executive)
	tickets = []
	if frappe.db.table_exists("support_ticket"):
		tickets = frappe.db.sql(
			"""
			SELECT name, serial_no, party_name, contact_name, contact_phone, call_source, call_type, status, executive, creation
			FROM `tabsupport_ticket`
			WHERE (name LIKE %s OR serial_no LIKE %s OR party_name LIKE %s OR contact_name LIKE %s OR contact_phone LIKE %s OR email LIKE %s)
			ORDER BY creation DESC
			LIMIT %s
			""",
			[like, like, like, like, like, like, lim],
			as_dict=True,
		)

	# 4. Pending Outstanding (executive scoped unless Owner/Admin)
	out_exec_sql = "" if privileged else "AND %s IN (COALESCE(executive_1, ''), COALESCE(executive_2, ''))"
	out_params = [like, like, like, like, like, like] + ([] if privileged else [user]) + [lim]
	outstanding = frappe.db.sql(
		f"""
		SELECT name, bill_no, bill_date, party_name, company_name, pending_amt, bill_amt, due_date, overdue_days, status, executive_1
		FROM `tabHbs Outstanding`
		WHERE COALESCE(pending_amt, 0) > 0
		  AND LOWER(COALESCE(status, '')) != 'paid'
		  AND (name LIKE %s OR bill_no LIKE %s OR party_name LIKE %s OR company_name LIKE %s OR contact_person LIKE %s OR contact_number LIKE %s)
		{out_exec_sql}
		ORDER BY bill_date DESC
		LIMIT %s
		""",
		out_params,
		as_dict=True,
	)

	# 5. Billing from Incentive Sheet (visible to everyone, aggregated over period)
	date_conds = []
	date_params = []
	parsed_from = getdate(from_date) if from_date else None
	parsed_to = getdate(to_date) if to_date else None
	if parsed_from and parsed_to and parsed_from > parsed_to:
		frappe.throw(_("From Date cannot be after To Date."), frappe.ValidationError)
	if parsed_from:
		date_conds.append("voucher_date >= %s")
		date_params.append(parsed_from)
	if parsed_to:
		date_conds.append("voucher_date <= %s")
		date_params.append(parsed_to)
	date_sql = ("AND " + " AND ".join(date_conds)) if date_conds else ""

	bill_where = f"""
		WHERE (party_name LIKE %s OR company_name LIKE %s OR serial_no LIKE %s OR mobile_no LIKE %s OR email LIKE %s OR vch_no LIKE %s)
		{date_sql}
	"""
	bill_params = [like, like, like, like, like, like] + date_params

	agg = frappe.db.sql(
		f"""
		SELECT COUNT(*) AS bill_count,
		       COALESCE(SUM(amount), 0) AS total_amount,
		       COALESCE(SUM(actual_amt), 0) AS total_actual_amt
		FROM `tabHbs Incentive Sheet`
		{bill_where}
		""",
		bill_params,
		as_dict=True,
	)[0]

	vouchers = frappe.db.sql(
		f"""
		SELECT name, vch_no, voucher_date, party_name, company_name, serial_no, item_name, amount, executive
		FROM `tabHbs Incentive Sheet`
		{bill_where}
		ORDER BY voucher_date DESC
		LIMIT 10
		""",
		bill_params,
		as_dict=True,
	)

	return {
		"query": q,
		"is_privileged": privileged,
		"leads": leads,
		"renewals": renewals,
		"tickets": tickets,
		"outstanding": outstanding,
		"billing": {
			"bill_count": cint(agg.get("bill_count")),
			"total_amount": float(agg.get("total_amount") or 0),
			"total_actual_amt": float(agg.get("total_actual_amt") or 0),
			"vouchers": vouchers,
		},
	}
