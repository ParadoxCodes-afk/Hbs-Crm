# Copyright (c) 2026, HBS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, cint, getdate, nowdate, add_months, format_date, get_last_day
import math

def is_admin_or_manager(user=None):
	"""Check if user has full administrative privileges over the dashboard."""
	user = user or frappe.session.user
	if user in ("Administrator", "admin"):
		return True
	roles = frappe.get_roles(user)
	return bool(set(roles) & {"System Manager", "Sales Manager"})


def can_view_incentive(user=None):
	"""Incentive figures are strictly restricted to Administrator and Owners (System Manager / HBS Admin)."""
	user = user or frappe.session.user
	if user in ("Administrator", "admin"):
		return True
	roles = frappe.get_roles(user)
	return bool(set(roles) & {"System Manager", "HBS Admin"})


def can_view_activity_log(user=None):
	"""Check if user can view Daily Activity Log (Admin, System Manager, Sales Manager, or Team Supervisor)."""
	user = user or frappe.session.user
	if user in ("Administrator", "admin"):
		return True
	roles = frappe.get_roles(user)
	if set(roles) & {"System Manager", "Sales Manager", "HBS Admin"}:
		return True
	subs = get_user_hierarchy_subordinates(user)
	return len(subs) > 1


def get_user_hierarchy_subordinates(user=None):
	"""Return list of executive user emails that report to the given supervisor."""
	user = user or frappe.session.user
	# Check Hbs Lead Team Hierarchy
	execs = set()
	team_parents = frappe.db.sql("""
		SELECT DISTINCT parent FROM `tabHbs Team Supervisor`
		WHERE user = %s AND parenttype = 'Hbs Lead Team Hierarchy'
	""", (user,))
	if team_parents:
		p_names = [p[0] for p in team_parents]
		res = frappe.db.sql("""
			SELECT DISTINCT user FROM `tabHbs Team Executive`
			WHERE parent IN %s AND parenttype = 'Hbs Lead Team Hierarchy' AND user IS NOT NULL
		""", [tuple(p_names)])
		for r in res:
			if r[0]:
				execs.add(r[0])

	# Also check Support Team Hierarchy
	try:
		sup_parents = frappe.db.sql("""
			SELECT DISTINCT parent FROM `tabsupport_team_supervisor`
			WHERE user = %s AND parenttype = 'support_team_hierarchy'
		""", (user,))
		if sup_parents:
			sp_names = [p[0] for p in sup_parents]
			s_res = frappe.db.sql("""
				SELECT DISTINCT user FROM `tabsupport_team_executive`
				WHERE parent IN %s AND parenttype = 'support_team_hierarchy' AND user IS NOT NULL
			""", [tuple(sp_names)])
			for r in s_res:
				if r[0]:
					execs.add(r[0])
	except Exception:
		pass

	# Also include self
	execs.add(user)
	return list(execs)


@frappe.whitelist()
def get_dashboard_meta():
	"""Fetch dashboard metadata: allowed executives list, session user privileges, and default dates."""
	user = frappe.session.user
	is_admin = is_admin_or_manager(user)

	today = getdate(nowdate())
	first_of_month = today.replace(day=1)
	last_of_month = get_last_day(today)

	# Fetch all active system users who have sales / CRM presence
	all_users_res = frappe.db.sql("""
		SELECT DISTINCT u.name, u.full_name, u.email
		FROM `tabUser` u
		WHERE u.enabled = 1 AND u.user_type = 'System User' AND u.name NOT IN ('Administrator', 'Guest')
		ORDER BY u.full_name ASC
	""", as_dict=True)

	user_lookup = {u["name"]: u for u in all_users_res}
	if user in ("Administrator", "admin") and user not in user_lookup:
		user_lookup[user] = {"name": user, "full_name": "Administrator", "email": user}

	if is_admin:
		# Admin sees Company Total + all active users
		allowed_execs = [
			{"id": "ALL", "name": "Company Total", "email": ""}
		]
		for u in all_users_res:
			allowed_execs.append({
				"id": u["name"],
				"name": u["full_name"] or u["name"],
				"email": u["email"] or u["name"]
			})
	else:
		subordinate_ids = get_user_hierarchy_subordinates(user)
		allowed_execs = []
		if len(subordinate_ids) > 1:
			# Supervisor can see "My Team"
			allowed_execs.append({"id": "ALL", "name": "Team Total", "email": ""})

		for sub_id in subordinate_ids:
			u_info = user_lookup.get(sub_id) or {"name": sub_id, "full_name": sub_id, "email": sub_id}
			allowed_execs.append({
				"id": u_info["name"],
				"name": u_info["full_name"] or u_info["name"],
				"email": u_info["email"] or u_info["name"]
			})

	return {
		"user": user,
		"user_full_name": frappe.utils.get_fullname(user),
		"is_admin": is_admin,
		"can_view_incentive": can_view_incentive(user),
		"can_view_activity_log": can_view_activity_log(user),
		"default_from_date": str(first_of_month),
		"default_to_date": str(last_of_month),
		"allowed_executives": allowed_execs
	}


def _resolve_scope_conditions(executive, user):
	"""Return allowed executive list and SQL condition snippet."""
	is_admin = is_admin_or_manager(user)
	allowed_subordinates = None
	if not is_admin:
		allowed_subordinates = get_user_hierarchy_subordinates(user)

	if executive in (None, "", "ALL"):
		if is_admin:
			target_execs = None  # None means all records
		else:
			target_execs = allowed_subordinates
	else:
		if is_admin or (allowed_subordinates and executive in allowed_subordinates):
			target_execs = [executive]
		else:
			target_execs = [user]

	return target_execs


def _get_exec_aliases(exec_ids):
	"""Resolve full name, first name, email, and user id for the given executive identifiers."""
	if not exec_ids:
		return []
	aliases = set(exec_ids)
	users = frappe.db.sql("""
		SELECT name, full_name, first_name, username, email
		FROM `tabUser`
		WHERE name IN %s OR email IN %s
	""", (tuple(exec_ids), tuple(exec_ids)), as_dict=True)
	for u in users:
		for k in ("name", "full_name", "first_name", "username", "email"):
			val = u.get(k)
			if val:
				aliases.add(val.strip())
	return list(aliases)


def _get_all_exec_aliases_map():
	"""Preload and map all active users to their respective alias tuples in a single query."""
	users = frappe.db.sql("""
		SELECT name, full_name, first_name, username, email
		FROM `tabUser`
		WHERE enabled = 1 AND user_type = 'System User' AND name NOT IN ('Administrator', 'Guest')
	""", as_dict=True)
	alias_map = {}
	for u in users:
		aliases = set()
		for k in ("name", "full_name", "first_name", "username", "email"):
			val = u.get(k)
			if val:
				aliases.add(val.strip())
		alias_map[u["name"]] = aliases
	return alias_map


@frappe.whitelist()
def get_dashboard_data(executive=None, from_date=None, to_date=None):
	"""Aggregate all 4 core business verticals for the specified executive & date window."""
	user = frappe.session.user
	target_execs = _resolve_scope_conditions(executive, user)
	exec_aliases = _get_exec_aliases(target_execs) if target_execs else None

	today = getdate(nowdate())
	from_dt = getdate(from_date) if from_date else today.replace(day=1)
	to_dt = getdate(to_date) if to_date else get_last_day(today)

	# -------------------------------------------------------------
	# 1. LEADS SUMMARY
	# -------------------------------------------------------------
	lead_conds = ["docstatus < 2"]
	lead_params = {"from_date": from_dt, "to_date": to_dt}

	if target_execs:
		lead_conds.append("(executive_1 IN %(aliases)s OR executive_2 IN %(aliases)s OR executive_3 IN %(aliases)s)")
		lead_params["aliases"] = tuple(exec_aliases)

	lead_where = " AND ".join(lead_conds)
	lead_res = frappe.db.sql(f"""
		SELECT
			COUNT(CASE WHEN LOWER(status) IN ('open', 'pending', 'in progress', 'follow up', 'contacted', 'draft', 'new') THEN 1 END) as pending,
			COUNT(CASE WHEN DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE() AND LOWER(status) NOT IN ('won', 'lost', 'cancelled', 'closed') THEN 1 END) as overdue,
			COUNT(CASE WHEN DATE(creation) BETWEEN %(from_date)s AND %(to_date)s THEN 1 END) as generated,
			COUNT(CASE WHEN LOWER(status) = 'won' AND DATE(COALESCE(modified, creation)) BETWEEN %(from_date)s AND %(to_date)s THEN 1 END) as won,
			COUNT(CASE WHEN LOWER(status) = 'lost' AND DATE(COALESCE(modified, creation)) BETWEEN %(from_date)s AND %(to_date)s THEN 1 END) as lost,
			0 as completed_visits
		FROM `tabHbs Crm Lead`
		WHERE {lead_where}
	""", lead_params, as_dict=True)
	leads_data = lead_res[0] if lead_res else {
		"pending": 0, "overdue": 0, "generated": 0, "won": 0, "lost": 0, "completed_visits": 0
	}

	# -------------------------------------------------------------
	# 2. TALLY TSS RENEWAL SUMMARY
	# -------------------------------------------------------------
	tss_conds = ["COALESCE(isdeleted, 0) = 0"]
	tss_params = {"from_date": from_dt, "to_date": to_dt}

	if target_execs:
		tss_conds.append("(crm_ex_1 IN %(aliases)s OR (crm_executive IN %(aliases)s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
		tss_params["aliases"] = tuple(exec_aliases)

	tss_where = " AND ".join(tss_conds)
	tss_res = frappe.db.sql(f"""
		SELECT
			COUNT(CASE WHEN COALESCE(LOWER(crm_status), '') IN ('', 'open', 'pending', 'follow up', 'in progress', 'new') AND COALESCE(acc_expiry_date, portal_expiry_date) BETWEEN %(from_date)s AND %(to_date)s THEN 1 END) as pending,
			COUNT(CASE WHEN DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE() AND LOWER(crm_status) NOT IN ('won', 'renewed', 'closed', 'lost', 'sold', 'closed - won', 'closed - lost') THEN 1 END) as overdue,
			COUNT(CASE WHEN LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold') AND COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) BETWEEN %(from_date)s AND %(to_date)s AND ((previous_tss_expiry_date IS NOT NULL AND previous_tss_expiry_date BETWEEN %(from_date)s AND %(to_date)s) OR (previous_tss_expiry_date IS NULL AND (acc_expiry_date BETWEEN %(from_date)s AND %(to_date)s OR acc_expiry_date > %(to_date)s))) THEN 1 END) as won,
			COUNT(CASE WHEN LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold') AND COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) BETWEEN %(from_date)s AND %(to_date)s AND COALESCE(previous_tss_expiry_date, acc_expiry_date) < %(from_date)s THEN 1 END) as old_renewal,
			COUNT(CASE WHEN LOWER(crm_status) IN ('lost', 'not interested', 'closed - lost') AND COALESCE(acc_expiry_date, portal_expiry_date) BETWEEN %(from_date)s AND %(to_date)s THEN 1 END) as lost
		FROM `tabHbs Tally Renewal`
		WHERE {tss_where}
	""", tss_params, as_dict=True)
	tss_data = tss_res[0] if tss_res else {
		"pending": 0, "overdue": 0, "won": 0, "old_renewal": 0, "lost": 0
	}

	# -------------------------------------------------------------
	# 2B. MONTHLY ALLOCATED TSS WORKING SUMMARY (Data Transfer Cohort)
	# -------------------------------------------------------------
	at_conds = [
		"data_transfer_date BETWEEN %(from_date)s AND %(to_date)s",
		"COALESCE(isdeleted, 0) = 0"
	]
	at_params = {"from_date": from_dt, "to_date": to_dt}

	if target_execs:
		at_conds.append("(crm_ex_1 IN %(aliases)s OR (crm_executive IN %(aliases)s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
		at_params["aliases"] = tuple(exec_aliases)

	at_where = " AND ".join(at_conds)
	at_res = frappe.db.sql(f"""
		SELECT
			COUNT(1) as transferred,
			COUNT(CASE WHEN COALESCE(LOWER(crm_status), '') IN ('', 'open', 'pending', 'follow up', 'in progress', 'new') THEN 1 END) as pending,
			COUNT(CASE WHEN DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE() AND LOWER(crm_status) NOT IN ('won', 'renewed', 'closed', 'lost', 'sold', 'closed - won', 'closed - lost') THEN 1 END) as overdue,
			COUNT(CASE WHEN LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold') AND COALESCE(previous_tss_expiry_date, acc_expiry_date) >= %(from_date)s THEN 1 END) as won,
			COUNT(CASE WHEN LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold') AND COALESCE(previous_tss_expiry_date, acc_expiry_date) < %(from_date)s THEN 1 END) as old_renewal,
			COUNT(CASE WHEN LOWER(crm_status) IN ('lost', 'not interested', 'closed - lost') THEN 1 END) as lost
		FROM `tabHbs Tally Renewal`
		WHERE {at_where}
	""", at_params, as_dict=True)
	transferred_tss_data = at_res[0] if at_res else {
		"transferred": 0, "pending": 0, "overdue": 0, "won": 0, "old_renewal": 0, "lost": 0
	}

	# -------------------------------------------------------------
	# 3. SALES & INCENTIVE (BILLING) SUMMARY
	# -------------------------------------------------------------
	sales_conds = ["voucher_date BETWEEN %(from_date)s AND %(to_date)s", "docstatus < 2"]
	sales_params = {"from_date": from_dt, "to_date": to_dt}

	if target_execs:
		# tabHbs Incentive Sheet stores executive user or executive full_name
		sales_conds.append("(executive IN %(aliases)s OR executive_name IN %(aliases)s)")
		sales_params["aliases"] = tuple(exec_aliases)
		sales_where = " AND ".join(sales_conds)
		sales_res = frappe.db.sql(f"""
			SELECT
				COALESCE(SUM(CASE WHEN voucher_type != 'Credit Note' THEN actual_amt ELSE 0 END), 0) as total_billing,
				COALESCE(SUM(CASE WHEN voucher_type = 'Credit Note' THEN actual_amt ELSE 0 END), 0) as credit_note,
				COALESCE(SUM(incentive), 0) as total_incentive,
				COUNT(DISTINCT vch_no) as total_transactions
			FROM `tabHbs Incentive Sheet`
			WHERE {sales_where}
		""", sales_params, as_dict=True)
	else:
		sales_where = " AND ".join(sales_conds)
		sales_res = frappe.db.sql(f"""
			SELECT
				COALESCE(SUM(CASE WHEN voucher_type != 'Credit Note' THEN line_amt ELSE 0 END), 0) as total_billing,
				COALESCE(SUM(CASE WHEN voucher_type = 'Credit Note' THEN line_amt ELSE 0 END), 0) as credit_note,
				COUNT(DISTINCT vch_no) as total_transactions
			FROM (
				SELECT 
					vch_no, voucher_type, 
					MAX(actual_amt) as line_amt
				FROM `tabHbs Incentive Sheet`
				WHERE {sales_where}
				GROUP BY vch_no, voucher_type, item_name, COALESCE(NULLIF(master_id, ''), name)
			) distinct_lines
		""", sales_params, as_dict=True)
		total_inc = frappe.db.sql(f"""
			SELECT COALESCE(SUM(incentive), 0)
			FROM `tabHbs Incentive Sheet`
			WHERE {sales_where}
		""", sales_params)[0][0]
		if sales_res:
			sales_res[0]["total_incentive"] = total_inc
	s_row = sales_res[0] if sales_res else {"total_billing": 0, "credit_note": 0, "total_incentive": 0, "total_transactions": 0}
	total_billing = flt(s_row["total_billing"])
	credit_note = flt(s_row["credit_note"])
	net_sales = total_billing - credit_note
	total_incentive = flt(s_row["total_incentive"]) if can_view_incentive(user) else 0

	sales_data = {
		"total_billing": total_billing,
		"credit_note": credit_note,
		"net_sales": net_sales,
		"total_incentive": total_incentive,
		"total_transactions": s_row["total_transactions"]
	}

	# -------------------------------------------------------------
	# 4. OUTSTANDING SUMMARY
	# -------------------------------------------------------------
	out_conds = ["pending_amt > 0", "TRIM(LOWER(COALESCE(status, ''))) = 'pending'"]
	out_params = {}

	if target_execs:
		out_conds.append("(executive_1 IN %(aliases)s OR executive_2 IN %(aliases)s)")
		out_params["aliases"] = tuple(exec_aliases)

	out_where = " AND ".join(out_conds)
	out_res = frappe.db.sql(f"""
		SELECT
			COALESCE(SUM(pending_amt), 0) as total_outstanding,
			COALESCE(SUM(CASE WHEN DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) > 15 THEN pending_amt ELSE 0 END), 0) as above_15_days,
			COALESCE(SUM(CASE WHEN DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) > 30 THEN pending_amt ELSE 0 END), 0) as above_30_days,
			COUNT(DISTINCT party_name) as parties_count,
			COUNT(CASE WHEN overdue_days > 0 OR (last_remarks_date IS NOT NULL AND last_remarks_date < CURDATE()) THEN 1 END) as overdue_fu_count,
			COALESCE(SUM(CASE WHEN overdue_days > 0 THEN pending_amt ELSE 0 END), 0) as overdue_fu_value
		FROM `tabHbs Outstanding`
		WHERE {out_where}
	""", out_params, as_dict=True)
	out_data = out_res[0] if out_res else {
		"total_outstanding": 0, "above_15_days": 0, "above_30_days": 0, "parties_count": 0,
		"overdue_fu_count": 0, "overdue_fu_value": 0
	}

	# -------------------------------------------------------------
	# 4b. SUPPORT TICKETS SUMMARY
	# -------------------------------------------------------------
	ticket_conds = ["docstatus < 2"]
	ticket_params = {
		"from_date": from_dt,
		"to_date": to_dt,
		"has_target": 1 if target_execs else 0,
		"aliases": tuple(exec_aliases) if target_execs else ("",)
	}
	if target_execs:
		ticket_conds.append("(executive IN %(aliases)s OR COALESCE(NULLIF(executive2, ''), executive) IN %(aliases)s)")

	ticket_where = " AND ".join(ticket_conds)
	ticket_res = frappe.db.sql(f"""
		SELECT
			COUNT(CASE WHEN DATE(creation) BETWEEN %(from_date)s AND %(to_date)s AND (%(has_target)s = 0 OR executive IN %(aliases)s) THEN 1 END) as created,
			COUNT(CASE WHEN UPPER(COALESCE(status, '')) IN ('NEW', 'FOLLOWUP', 'PENDING', 'OPEN', '') AND (%(has_target)s = 0 OR COALESCE(NULLIF(executive2, ''), executive) IN %(aliases)s) THEN 1 END) as pending,
			COUNT(CASE WHEN UPPER(COALESCE(status, '')) = 'COMPLETED' AND DATE(COALESCE(completed_on, modified, creation)) BETWEEN %(from_date)s AND %(to_date)s AND (%(has_target)s = 0 OR COALESCE(NULLIF(executive2, ''), executive) IN %(aliases)s) THEN 1 END) as resolved,
			COUNT(CASE WHEN amc_status = 'YES' AND DATE(creation) BETWEEN %(from_date)s AND %(to_date)s AND (%(has_target)s = 0 OR executive IN %(aliases)s) THEN 1 END) as amc,
			COUNT(CASE WHEN followup_date < CURDATE() AND UPPER(COALESCE(status, '')) NOT IN ('COMPLETED', 'LOST', 'CLOSED', 'CANCELLED') AND (%(has_target)s = 0 OR COALESCE(NULLIF(executive2, ''), executive) IN %(aliases)s) THEN 1 END) as overdue,
			COALESCE(ROUND(AVG(CASE WHEN UPPER(COALESCE(status, '')) = 'COMPLETED' AND total_time_taken_mins > 0 AND DATE(COALESCE(completed_on, modified, creation)) BETWEEN %(from_date)s AND %(to_date)s AND (%(has_target)s = 0 OR COALESCE(NULLIF(executive2, ''), executive) IN %(aliases)s) THEN total_time_taken_mins END), 1), 0) as avg_resolution_mins
		FROM `tabsupport_ticket`
		WHERE {ticket_where}
	""", ticket_params, as_dict=True)
	tickets_data = ticket_res[0] if ticket_res else {
		"created": 0, "pending": 0, "resolved": 0, "amc": 0, "overdue": 0, "avg_resolution_mins": 0
	}

	# -------------------------------------------------------------
	# 5. EXECUTIVE CAROUSEL & BREAKDOWN STATS (Consolidated High-Perf)
	# -------------------------------------------------------------
	is_admin = is_admin_or_manager(user)
	allowed_ids = get_user_hierarchy_subordinates(user) if not is_admin else None

	carousel_execs = []
	exec_breakdown = []
	all_aliases_map = _get_all_exec_aliases_map()

	exec_query_cond = "enabled = 1 AND user_type = 'System User' AND name NOT IN ('Administrator', 'Guest')"
	if allowed_ids:
		exec_query_cond += f" AND name IN ({', '.join(['%s'] * len(allowed_ids))})"
		active_users = frappe.db.sql(f"SELECT name, full_name FROM `tabUser` WHERE {exec_query_cond} ORDER BY full_name", tuple(allowed_ids), as_dict=True)
	else:
		active_users = frappe.db.sql(f"SELECT name, full_name FROM `tabUser` WHERE {exec_query_cond} ORDER BY full_name", as_dict=True)

	# Batch-aggregate across all 4 tables in 4 queries (O(1) queries regardless of user count)
	lead_grouped = frappe.db.sql("""
		SELECT
			executive_1, executive_2, executive_3,
			COUNT(CASE WHEN LOWER(status) IN ('open', 'pending', 'in progress', 'follow up', 'contacted', 'new', 'draft') THEN 1 END) as p,
			COUNT(CASE WHEN DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE() AND LOWER(status) NOT IN ('won', 'lost', 'cancelled', 'closed') THEN 1 END) as o,
			COUNT(CASE WHEN DATE(creation) BETWEEN %s AND %s THEN 1 END) as n,
			COUNT(CASE WHEN LOWER(status) = 'won' AND DATE(COALESCE(modified, creation)) BETWEEN %s AND %s THEN 1 END) as won,
			COUNT(CASE WHEN LOWER(status) = 'lost' AND DATE(COALESCE(modified, creation)) BETWEEN %s AND %s THEN 1 END) as lost,
			0 as visits
		FROM `tabHbs Crm Lead`
		WHERE docstatus < 2
		GROUP BY executive_1, executive_2, executive_3
	""", (from_dt, to_dt, from_dt, to_dt, from_dt, to_dt), as_dict=True)

	tss_grouped = frappe.db.sql("""
		SELECT
			crm_ex_1, crm_executive,
			COUNT(CASE WHEN COALESCE(LOWER(crm_status), '') IN ('', 'open', 'pending', 'follow up', 'new') AND COALESCE(acc_expiry_date, portal_expiry_date) BETWEEN %s AND %s THEN 1 END) as p,
			COUNT(CASE WHEN DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE() AND LOWER(crm_status) NOT IN ('won', 'renewed', 'closed', 'lost', 'sold', 'closed - won', 'closed - lost') THEN 1 END) as o
		FROM `tabHbs Tally Renewal`
		WHERE COALESCE(isdeleted, 0) = 0
		GROUP BY crm_ex_1, crm_executive
	""", (from_dt, to_dt), as_dict=True)

	out_grouped = frappe.db.sql("""
		SELECT executive_1, executive_2, COALESCE(SUM(pending_amt), 0) as val
		FROM `tabHbs Outstanding`
		WHERE pending_amt > 0 AND TRIM(LOWER(COALESCE(status, ''))) = 'pending'
		GROUP BY executive_1, executive_2
	""", as_dict=True)

	sales_grouped = frappe.db.sql("""
		SELECT
			executive, executive_name,
			COALESCE(SUM(CASE WHEN voucher_type != 'Credit Note' THEN actual_amt ELSE -actual_amt END), 0) as net_sales,
			COALESCE(SUM(incentive), 0) as incentive
		FROM `tabHbs Incentive Sheet`
		WHERE voucher_date BETWEEN %s AND %s AND docstatus < 2
		GROUP BY executive, executive_name
	""", (from_dt, to_dt), as_dict=True)

	ticket_grouped = frappe.db.sql("""
		SELECT
			executive, executive2,
			COUNT(CASE WHEN UPPER(COALESCE(status, '')) IN ('NEW', 'FOLLOWUP', 'PENDING', 'OPEN', '') THEN 1 END) as p,
			COUNT(CASE WHEN UPPER(COALESCE(status, '')) = 'COMPLETED' AND DATE(COALESCE(completed_on, modified, creation)) BETWEEN %s AND %s THEN 1 END) as res
		FROM `tabsupport_ticket`
		WHERE docstatus < 2
		GROUP BY executive, executive2
	""", (from_dt, to_dt), as_dict=True)

	def _matches(row, keys, alias_set):
		for k in keys:
			v = row.get(k)
			if v and v in alias_set:
				return True
		return False

	can_inc = can_view_incentive(user)

	for u in active_users:
		u_id = u["name"]
		u_name = u["full_name"] or u_id
		u_aliases = all_aliases_map.get(u_id) or {u_id}

		lp = lo = ln = lwon = llost = lvisits = 0
		for row in lead_grouped:
			if _matches(row, ("executive_1", "executive_2", "executive_3"), u_aliases):
				lp += row["p"] or 0
				lo += row["o"] or 0
				ln += row["n"] or 0
				lwon += row["won"] or 0
				llost += row["lost"] or 0
				lvisits += row["visits"] or 0

		tp = to_cnt = 0
		for row in tss_grouped:
			ex1 = (row.get("crm_ex_1") or "").strip()
			ex2 = (row.get("crm_executive") or "").strip()
			if (ex1 and ex1 in u_aliases) or (ex2 and ex2 in u_aliases and (ex2.lower() != "untagged@hbsmail.in" or ex1 in ("", "untagged@hbsmail.in"))):
				tp += row["p"] or 0
				to_cnt += row["o"] or 0

		out_amt_val = 0.0
		for row in out_grouped:
			if _matches(row, ("executive_1", "executive_2"), u_aliases):
				out_amt_val += flt(row["val"])

		net_sales_val = 0.0
		inc_val = 0.0
		for row in sales_grouped:
			if _matches(row, ("executive", "executive_name"), u_aliases):
				net_sales_val += flt(row["net_sales"])
				inc_val += flt(row["incentive"])

		tk_p = tk_res = 0
		for row in ticket_grouped:
			resolver = row.get("executive2") or row.get("executive")
			if resolver and resolver in u_aliases:
				tk_p += row["p"] or 0
				tk_res += row["res"] or 0

		carousel_execs.append({
			"id": u_id,
			"name": u_name,
			"leads_p": lp,
			"leads_o": lo,
			"leads_n": ln,
			"tss_p": tp,
			"tss_o": to_cnt,
			"tickets_p": tk_p,
			"tickets_r": tk_res,
			"outstanding": out_amt_val,
			"net_sales": net_sales_val
		})

		exec_breakdown.append({
			"executive": u_name,
			"executive_id": u_id,
			"pending": lp,
			"overdue": lo,
			"generated": ln,
			"won": lwon,
			"lost": llost,
			"visits": lvisits,
			"net_sales": net_sales_val,
			"outstanding": out_amt_val,
			"incentive": inc_val if can_inc else 0
		})

	# -------------------------------------------------------------
	# 7. TAB 2: PRODUCT / ITEM GROUP SALES & INCENTIVES
	# -------------------------------------------------------------
	prod_conds = ["voucher_date BETWEEN %(from_date)s AND %(to_date)s", "docstatus < 2"]
	prod_params = {"from_date": from_dt, "to_date": to_dt}
	if target_execs:
		prod_conds.append("(executive IN %(aliases)s OR executive_name IN %(aliases)s)")
		prod_params["aliases"] = tuple(exec_aliases)

	prod_where = " AND ".join(prod_conds)
	prod_sales_raw = frappe.db.sql(f"""
		SELECT
			COALESCE(NULLIF(TRIM(item_name), ''), 'Other Items') as item_group,
			SUM(CASE WHEN voucher_type != 'Credit Note' THEN qty ELSE 0 END) as gross_qty,
			SUM(CASE WHEN voucher_type != 'Credit Note' THEN actual_amt ELSE 0 END) as gross_sales_value,
			COUNT(DISTINCT CASE WHEN voucher_type != 'Credit Note' THEN vch_no END) as gross_txns,
			SUM(CASE WHEN voucher_type = 'Credit Note' THEN actual_amt ELSE 0 END) as credit_note_value,
			COUNT(DISTINCT CASE WHEN voucher_type = 'Credit Note' THEN vch_no END) as credit_txns,
			SUM(CASE WHEN voucher_type != 'Credit Note' THEN actual_amt ELSE -actual_amt END) as net_sales,
			SUM(incentive) as total_incentive
		FROM `tabHbs Incentive Sheet`
		WHERE {prod_where}
		GROUP BY item_group
		ORDER BY gross_sales_value DESC
		LIMIT 50
	""", prod_params, as_dict=True)

	if not can_view_incentive(user):
		for r in prod_sales_raw:
			r["total_incentive"] = 0

	# -------------------------------------------------------------
	# 8. TAB 3: PARTY-WISE OUTSTANDING CASES
	# -------------------------------------------------------------
	party_conds = ["pending_amt > 0", "TRIM(LOWER(COALESCE(status, ''))) = 'pending'"]
	party_params = {}
	if target_execs:
		party_conds.append("(executive_1 IN %(aliases)s OR executive_2 IN %(aliases)s)")
		party_params["aliases"] = tuple(exec_aliases)

	party_where = " AND ".join(party_conds)
	party_out_raw = frappe.db.sql(f"""
		SELECT
			party_name,
			contact_person,
			contact_number,
			executive_1,
			status as crm_status,
			due_date,
			last_remarks_date as followup_date,
			SUM(pending_amt) as balance,
			SUM(CASE WHEN DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) <= 15 THEN pending_amt ELSE 0 END) as current_bucket,
			SUM(CASE WHEN DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) > 15 AND DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) <= 30 THEN pending_amt ELSE 0 END) as bucket_15_30,
			SUM(CASE WHEN DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) > 30 THEN pending_amt ELSE 0 END) as bucket_above_30
		FROM `tabHbs Outstanding`
		WHERE {party_where}
		GROUP BY party_name, contact_person, contact_number, executive_1, status, due_date, last_remarks_date
		ORDER BY balance DESC
		LIMIT 100
	""", party_params, as_dict=True)

	user_name_map = {u["name"]: (u["full_name"] or u["name"]) for u in active_users}
	for r in party_out_raw:
		ex = r.get("executive_1")
		r["executive_name"] = user_name_map.get(ex, ex) if ex else ""

	return {
		"from_date": str(from_dt),
		"to_date": str(to_dt),
		"executive": executive or "ALL",
		"can_view_incentive": can_view_incentive(user),
		"leads": leads_data,
		"tss": tss_data,
		"transferred_tss": transferred_tss_data,
		"tickets": tickets_data,
		"sales": sales_data,
		"outstanding": out_data,
		"carousel": carousel_execs,
		"breakdown": exec_breakdown,
		"product_sales": prod_sales_raw,
		"party_outstanding": party_out_raw
	}


@frappe.whitelist()
def get_drilldown_records(metric_type, executive=None, from_date=None, to_date=None, page=1, limit=100):
	"""Fetch detailed record rows for in-page modal drill-down preview."""
	user = frappe.session.user
	target_execs = _resolve_scope_conditions(executive, user)
	exec_aliases = _get_exec_aliases(target_execs) if target_execs else None

	today = getdate(nowdate())
	from_dt = getdate(from_date) if from_date else today.replace(day=1)
	to_dt = getdate(to_date) if to_date else get_last_day(today)
	offset = (cint(page) - 1) * cint(limit)

	# Format response
	doctype = ""
	filters_list = {}
	columns = []
	rows = []
	total_count = None
	total_amount = None

	if metric_type == "leads_won":
		doctype = "Hbs Crm Lead"
		conds = ["LOWER(status) = 'won'", "DATE(COALESCE(modified, creation)) BETWEEN %s AND %s", "docstatus < 2"]
		params = [from_dt, to_dt]
		if target_execs:
			conds.append("(executive_1 IN %s OR executive_2 IN %s OR executive_3 IN %s)")
			params.extend([tuple(exec_aliases), tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "PI Number", "Quotation Date", "Deal Value", "Status"]
		raw = frappe.db.sql(f"""
			SELECT name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, pi_number, quotation_date, final_total as deal_value, status
			FROM `tabHbs Crm Lead` WHERE {where} ORDER BY modified DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)
		rows = raw
		filters_list = {"status": "Won"}

	elif metric_type == "leads_pending":
		doctype = "Hbs Crm Lead"
		conds = ["LOWER(status) IN ('open', 'pending', 'in progress', 'follow up', 'contacted', 'draft', 'new')", "docstatus < 2"]
		params = []
		if target_execs:
			conds.append("(executive_1 IN %s OR executive_2 IN %s OR executive_3 IN %s)")
			params.extend([tuple(exec_aliases), tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Follow-up Date", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, follow_up_date, status, last_remark
			FROM `tabHbs Crm Lead` WHERE {where} ORDER BY modified DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "leads_overdue":
		doctype = "Hbs Crm Lead"
		conds = ["DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE()", "status NOT IN ('Won', 'Lost', 'Cancelled', 'Closed')", "docstatus < 2"]
		params = []
		if target_execs:
			conds.append("(executive_1 IN %s OR executive_2 IN %s OR executive_3 IN %s)")
			params.extend([tuple(exec_aliases), tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Follow-up Date", "Overdue Days", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, follow_up_date, DATEDIFF(CURDATE(), DATE_ADD(follow_up_date, INTERVAL 10 DAY)) as overdue_days, status, last_remark
			FROM `tabHbs Crm Lead` WHERE {where} ORDER BY follow_up_date ASC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "leads_generated":
		doctype = "Hbs Crm Lead"
		conds = ["DATE(creation) BETWEEN %s AND %s", "docstatus < 2"]
		params = [from_dt, to_dt]
		if target_execs:
			conds.append("(executive_1 IN %s OR executive_2 IN %s OR executive_3 IN %s)")
			params.extend([tuple(exec_aliases), tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Created On", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, DATE(creation) as created_on, status, last_remark
			FROM `tabHbs Crm Lead` WHERE {where} ORDER BY creation DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "leads_lost":
		doctype = "Hbs Crm Lead"
		conds = ["LOWER(status) = 'lost'", "DATE(COALESCE(modified, creation)) BETWEEN %s AND %s", "docstatus < 2"]
		params = [from_dt, to_dt]
		if target_execs:
			conds.append("(executive_1 IN %s OR executive_2 IN %s OR executive_3 IN %s)")
			params.extend([tuple(exec_aliases), tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Lost Date", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, DATE(COALESCE(modified, creation)) as lost_date, status, last_remark
			FROM `tabHbs Crm Lead` WHERE {where} ORDER BY modified DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "leads_visits":
		doctype = "Hbs Crm Lead"
		conds = ["demo_done = 1", "docstatus < 2"]
		params = []
		if target_execs:
			conds.append("(executive_1 IN %s OR executive_2 IN %s OR executive_3 IN %s)")
			params.extend([tuple(exec_aliases), tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Company Name", "Contact Name", "Mobile", "Lead Type", "Executive", "Follow-up Date", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, company_name, contact_name, contact_phone as mobile, lead_type, executive_1 as executive, follow_up_date, status, last_remark
			FROM `tabHbs Crm Lead` WHERE {where} ORDER BY modified DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "tss_pending":
		doctype = "Hbs Tally Renewal"
		conds = [
			"COALESCE(LOWER(crm_status), '') IN ('', 'open', 'pending', 'follow up', 'in progress', 'new')",
			"COALESCE(acc_expiry_date, portal_expiry_date) BETWEEN %s AND %s",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Expiry Date", "Follow-up Date", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, follow_up_date, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY COALESCE(acc_expiry_date, portal_expiry_date) ASC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "tss_overdue":
		doctype = "Hbs Tally Renewal"
		conds = ["DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE()", "crm_status NOT IN ('Won', 'Renewed', 'Closed', 'Lost', 'Sold', 'Closed - Won', 'Closed - Lost')", "COALESCE(isdeleted, 0) = 0"]
		params = []
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Follow-up Date", "Overdue Days", "Expiry Date", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, follow_up_date, DATEDIFF(CURDATE(), DATE_ADD(follow_up_date, INTERVAL 10 DAY)) as overdue_days, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY follow_up_date ASC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "tss_won":
		doctype = "Hbs Tally Renewal"
		conds = [
			"LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold')",
			"COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) BETWEEN %s AND %s",
			"((previous_tss_expiry_date IS NOT NULL AND previous_tss_expiry_date BETWEEN %s AND %s) OR (previous_tss_expiry_date IS NULL AND (acc_expiry_date BETWEEN %s AND %s OR acc_expiry_date > %s)))",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt, from_dt, to_dt, from_dt, to_dt, to_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Expiry Date", "Renewed On", "Status", "Last Remark"]
		total_count = frappe.db.sql(f"SELECT COUNT(1) FROM `tabHbs Tally Renewal` WHERE {where}", tuple(params))[0][0]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, COALESCE(previous_tss_expiry_date, acc_expiry_date) as expiry_date, COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) as renewed_on, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "tss_old_renewal":
		doctype = "Hbs Tally Renewal"
		conds = [
			"LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold')",
			"COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) BETWEEN %s AND %s",
			"COALESCE(previous_tss_expiry_date, acc_expiry_date) < %s",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt, from_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Old Expiry Date", "Renewed On", "New Expiry Date", "Status", "Last Remark"]
		total_count = frappe.db.sql(f"SELECT COUNT(1) FROM `tabHbs Tally Renewal` WHERE {where}", tuple(params))[0][0]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, COALESCE(previous_tss_expiry_date, acc_expiry_date) as old_expiry_date, COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) as renewed_on, acc_expiry_date as new_expiry_date, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "tss_lost":
		doctype = "Hbs Tally Renewal"
		conds = [
			"LOWER(crm_status) IN ('lost', 'not interested', 'closed - lost')",
			"COALESCE(acc_expiry_date, portal_expiry_date) BETWEEN %s AND %s",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Expiry Date", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY modified DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "transferred_tss_all":
		doctype = "Hbs Tally Renewal"
		conds = [
			"data_transfer_date BETWEEN %s AND %s",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Expiry Date", "Follow-up Date", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, follow_up_date, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY data_transfer_date DESC, name ASC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "transferred_tss_pending":
		doctype = "Hbs Tally Renewal"
		conds = [
			"data_transfer_date BETWEEN %s AND %s",
			"COALESCE(LOWER(crm_status), '') IN ('', 'open', 'pending', 'follow up', 'in progress', 'new')",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Follow-up Date", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, follow_up_date, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY follow_up_date ASC, data_transfer_date DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "transferred_tss_overdue":
		doctype = "Hbs Tally Renewal"
		conds = [
			"data_transfer_date BETWEEN %s AND %s",
			"DATE_ADD(follow_up_date, INTERVAL 10 DAY) < CURDATE()",
			"crm_status NOT IN ('Won', 'Renewed', 'Closed', 'Lost', 'Sold', 'Closed - Won', 'Closed - Lost')",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Follow-up Date", "Overdue Days", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, follow_up_date, DATEDIFF(CURDATE(), DATE_ADD(follow_up_date, INTERVAL 10 DAY)) as overdue_days, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY follow_up_date ASC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "transferred_tss_won":
		doctype = "Hbs Tally Renewal"
		conds = [
			"data_transfer_date BETWEEN %s AND %s",
			"LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold')",
			"COALESCE(previous_tss_expiry_date, acc_expiry_date) >= %s",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt, from_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Expiry Date", "Renewed On", "Status", "Last Remark"]
		total_count = frappe.db.sql(f"SELECT COUNT(1) FROM `tabHbs Tally Renewal` WHERE {where}", tuple(params))[0][0]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, COALESCE(previous_tss_expiry_date, acc_expiry_date) as expiry_date, COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) as renewed_on, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "transferred_tss_old_renewal":
		doctype = "Hbs Tally Renewal"
		conds = [
			"data_transfer_date BETWEEN %s AND %s",
			"LOWER(crm_status) IN ('won', 'renewed', 'closed - won', 'sold')",
			"COALESCE(previous_tss_expiry_date, acc_expiry_date) < %s",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt, from_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Old Expiry Date", "Renewed On", "New Expiry Date", "Status", "Last Remark"]
		total_count = frappe.db.sql(f"SELECT COUNT(1) FROM `tabHbs Tally Renewal` WHERE {where}", tuple(params))[0][0]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, COALESCE(previous_tss_expiry_date, acc_expiry_date) as old_expiry_date, COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) as renewed_on, acc_expiry_date as new_expiry_date, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY COALESCE(last_tss_renewal_date, last_remarks_date, DATE(modified)) DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "transferred_tss_lost":
		doctype = "Hbs Tally Renewal"
		conds = [
			"data_transfer_date BETWEEN %s AND %s",
			"LOWER(crm_status) IN ('lost', 'not interested', 'closed - lost')",
			"COALESCE(isdeleted, 0) = 0"
		]
		params = [from_dt, to_dt]
		if target_execs:
			conds.append("(crm_ex_1 IN %s OR (crm_executive IN %s AND (LOWER(COALESCE(crm_executive, '')) != 'untagged@hbsmail.in' OR COALESCE(crm_ex_1, '') IN ('', 'untagged@hbsmail.in'))))")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["ID", "Party Name", "Serial No", "Mobile", "Executive", "Transfer Date", "Expiry Date", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT name, cc_acc_name as party_name, tss_tally_serial as serial_no, COALESCE(NULLIF(cc_mobile, ''), cc_phone) as mobile, crm_ex_1 as executive, data_transfer_date as transfer_date, COALESCE(acc_expiry_date, portal_expiry_date) as expiry_date, crm_status as status, last_remark
			FROM `tabHbs Tally Renewal` WHERE {where} ORDER BY modified DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type in ("outstanding_15", "outstanding_30", "outstanding_all"):
		doctype = "Hbs Outstanding"
		conds = ["pending_amt > 0", "TRIM(LOWER(COALESCE(status, ''))) = 'pending'"]
		params = []
		if metric_type == "outstanding_30":
			conds.append("DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) > 30")
		elif metric_type == "outstanding_15":
			conds.append("DATEDIFF(CURDATE(), COALESCE(due_date, bill_date)) > 15")
		if target_execs:
			conds.append("(executive_1 IN %s OR executive_2 IN %s)")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["Bill No", "Party Name", "Contact Person", "Phone", "Bill Date", "Due Date", "Pending Amt", "Overdue Days", "Executive", "Payment Status", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT bill_no, party_name, contact_person, contact_number as phone, bill_date, due_date, pending_amt, overdue_days, executive_1 as executive, payment_status, status, last_remark
			FROM `tabHbs Outstanding` WHERE {where} ORDER BY pending_amt DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type == "outstanding_parties":
		doctype = "Hbs Outstanding"
		conds = ["pending_amt > 0", "TRIM(LOWER(COALESCE(status, ''))) = 'pending'"]
		params = []
		if target_execs:
			conds.append("(executive_1 IN %s OR executive_2 IN %s)")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])
		where = " AND ".join(conds)
		columns = ["Party Name", "Contact Person", "Phone", "Total Balance", "Executive", "Status", "Last Remark"]
		rows = frappe.db.sql(f"""
			SELECT party_name, contact_person, contact_number as phone, SUM(pending_amt) as total_balance, executive_1 as executive, status, MAX(last_remark) as last_remark
			FROM `tabHbs Outstanding` WHERE {where} GROUP BY party_name, contact_person, contact_number, executive_1, status
			ORDER BY total_balance DESC LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	elif metric_type in ("sales_all", "sales_billing", "sales_credit", "sales_net", "sales_incentive"):
		doctype = "Hbs Incentive Sheet"
		conds = ["voucher_date BETWEEN %s AND %s", "docstatus < 2"]
		params = [from_dt, to_dt]
		if metric_type in ("sales_all", "sales_billing"):
			conds.append("voucher_type != 'Credit Note'")
		elif metric_type == "sales_credit":
			conds.append("voucher_type = 'Credit Note'")
		elif metric_type == "sales_incentive":
			conds.append("COALESCE(incentive, 0) > 0")

		if target_execs:
			conds.append("(executive IN %s OR executive_name IN %s)")
			params.extend([tuple(exec_aliases), tuple(exec_aliases)])

		where = " AND ".join(conds)
		columns = ["ID", "Voucher Date", "Vch No", "Voucher Type", "Party Name", "Item Name", "Qty", "Rate", "Amount", "Executive", "Incentive"]

		if not target_execs:
			tot_res = frappe.db.sql(f"""
				SELECT 
					COUNT(1) as total_count,
					COALESCE(SUM(CASE WHEN voucher_type != 'Credit Note' THEN line_amt ELSE -line_amt END), 0) as net_amt,
					COALESCE(SUM(line_amt), 0) as total_amt,
					COALESCE(SUM(inc), 0) as total_inc
				FROM (
					SELECT 
						vch_no, voucher_type, item_name, COALESCE(NULLIF(master_id, ''), name),
						MAX(actual_amt) as line_amt,
						SUM(incentive) as inc
					FROM `tabHbs Incentive Sheet` 
					WHERE {where} 
					GROUP BY vch_no, voucher_type, item_name, COALESCE(NULLIF(master_id, ''), name)
				) distinct_lines
			""", tuple(params), as_dict=True)
			if tot_res:
				total_count = tot_res[0].total_count or 0
				if metric_type == "sales_net":
					total_amount = tot_res[0].net_amt or 0.0
				elif metric_type == "sales_incentive":
					total_amount = tot_res[0].total_inc or 0.0
				else:
					total_amount = tot_res[0].total_amt or 0.0

			rows = frappe.db.sql(f"""
				SELECT 
					MIN(name) as name, 
					voucher_date, 
					vch_no, 
					voucher_type, 
					party_name, 
					item_name, 
					MAX(qty) as qty, 
					MAX(rate) as rate, 
					MAX(actual_amt) as amount, 
					GROUP_CONCAT(DISTINCT COALESCE(NULLIF(executive_name, ''), executive) SEPARATOR ', ') as executive, 
					SUM(incentive) as incentive
				FROM `tabHbs Incentive Sheet` 
				WHERE {where} 
				GROUP BY vch_no, voucher_type, item_name, COALESCE(NULLIF(master_id, ''), name)
				ORDER BY voucher_date DESC 
				LIMIT %s OFFSET %s
			""", tuple(params + [cint(limit), offset]), as_dict=True)
		else:
			tot_res = frappe.db.sql(f"""
				SELECT 
					COUNT(1) as total_count,
					COALESCE(SUM(CASE WHEN voucher_type != 'Credit Note' THEN actual_amt ELSE -actual_amt END), 0) as net_amt,
					COALESCE(SUM(actual_amt), 0) as total_amt,
					COALESCE(SUM(incentive), 0) as total_inc
				FROM `tabHbs Incentive Sheet` 
				WHERE {where}
			""", tuple(params), as_dict=True)
			if tot_res:
				total_count = tot_res[0].total_count or 0
				if metric_type == "sales_net":
					total_amount = tot_res[0].net_amt or 0.0
				elif metric_type == "sales_incentive":
					total_amount = tot_res[0].total_inc or 0.0
				else:
					total_amount = tot_res[0].total_amt or 0.0

			rows = frappe.db.sql(f"""
				SELECT name, voucher_date, vch_no, voucher_type, party_name, item_name, qty, rate, actual_amt as amount, executive_name as executive, incentive
				FROM `tabHbs Incentive Sheet` WHERE {where} ORDER BY voucher_date DESC LIMIT %s OFFSET %s
			""", tuple(params + [cint(limit), offset]), as_dict=True)

		if not can_view_incentive(user):
			if "Incentive" in columns:
				columns.remove("Incentive")
			for r in rows:
				r.pop("incentive", None)

	elif metric_type in ("ticket_created", "ticket_pending", "ticket_resolved", "ticket_amc", "ticket_overdue", "ticket_all"):
		doctype = "support_ticket"
		conds = ["docstatus < 2"]
		params = []
		if metric_type == "ticket_created":
			conds.append("DATE(creation) BETWEEN %s AND %s")
			params.extend([from_dt, to_dt])
		elif metric_type == "ticket_pending":
			conds.append("UPPER(COALESCE(status, '')) IN ('NEW', 'FOLLOWUP', 'PENDING', 'OPEN', '')")
		elif metric_type == "ticket_resolved":
			conds.append("UPPER(COALESCE(status, '')) = 'COMPLETED'")
			conds.append("DATE(COALESCE(completed_on, modified, creation)) BETWEEN %s AND %s")
			params.extend([from_dt, to_dt])
		elif metric_type == "ticket_amc":
			conds.append("amc_status = 'YES'")
			conds.append("DATE(creation) BETWEEN %s AND %s")
			params.extend([from_dt, to_dt])
		elif metric_type == "ticket_overdue":
			conds.append("followup_date < CURDATE()")
			conds.append("UPPER(COALESCE(status, '')) NOT IN ('COMPLETED', 'LOST', 'CLOSED', 'CANCELLED')")

		if target_execs:
			if metric_type in ("ticket_created", "ticket_amc"):
				conds.append("executive IN %s")
				params.append(tuple(exec_aliases))
			elif metric_type in ("ticket_resolved", "ticket_pending", "ticket_overdue"):
				conds.append("COALESCE(NULLIF(executive2, ''), executive) IN %s")
				params.append(tuple(exec_aliases))
			else:
				conds.append("(executive IN %s OR executive2 IN %s)")
				params.extend([tuple(exec_aliases), tuple(exec_aliases)])

		where = " AND ".join(conds)
		columns = ["Ticket ID", "Party Name", "Serial No", "Mobile", "Call Type", "AMC", "Priority", "Executive", "Follow-up Date", "Status", "Time Taken"]
		exec_col_expr = "COALESCE(NULLIF(executive, ''), executive2)" if metric_type in ("ticket_created", "ticket_amc") else "COALESCE(NULLIF(executive2, ''), executive)"
		rows = frappe.db.sql(f"""
			SELECT
				name, party_name, serial_no, contact_phone as mobile, call_type,
				amc_status, priority, {exec_col_expr} as executive,
				followup_date, status, COALESCE(NULLIF(total_time_taken, ''), pending_time) as time_taken
			FROM `tabsupport_ticket`
			WHERE {where}
			ORDER BY modified DESC
			LIMIT %s OFFSET %s
		""", tuple(params + [cint(limit), offset]), as_dict=True)

	# Calculate summary totals for modal header cards if not computed via SQL
	if total_count is None:
		total_count = len(rows)
	if total_amount is None:
		total_amount = 0.0
		for r in rows:
			if metric_type == "sales_net":
				amt = flt(r.get("amount", 0))
				if r.get("voucher_type") == "Credit Note":
					total_amount -= amt
				else:
					total_amount += amt
			elif metric_type == "sales_incentive":
				total_amount += flt(r.get("incentive", 0))
			elif metric_type in ("sales_all", "sales_billing", "sales_credit"):
				total_amount += flt(r.get("amount", 0))
			elif "pending_amt" in r and r["pending_amt"]:
				total_amount += flt(r["pending_amt"])
			elif "total_balance" in r and r["total_balance"]:
				total_amount += flt(r["total_balance"])
			elif "amount" in r and r["amount"]:
				total_amount += flt(r["amount"])
			elif "deal_value" in r and r["deal_value"]:
				total_amount += flt(r["deal_value"])

	return {
		"doctype": doctype,
		"columns": columns,
		"rows": rows,
		"filters": filters_list,
		"metric_type": metric_type,
		"total_count": total_count,
		"total_amount": total_amount
	}


@frappe.whitelist()
def get_executive_daily_activities(date=None, executive=None, activity_type=None, module=None, page=1, limit=300):
	"""Fetch daily executive activities, performance KPIs, and executive daily scorecards."""
	user = frappe.session.user
	if not can_view_activity_log(user):
		frappe.throw(_("Daily Work Log is restricted to Administrators, Owners, and Supervisors only."), frappe.PermissionError)

	is_admin = is_admin_or_manager(user)
	allowed_subordinates = None
	if not is_admin:
		allowed_subordinates = get_user_hierarchy_subordinates(user)

	try:
		target_date = getdate(date) if (date and str(date).strip()) else getdate(nowdate())
	except Exception:
		target_date = getdate(nowdate())
	offset = (cint(page) - 1) * cint(limit)

	conds = ["activity_date = %s"]
	params = [target_date]

	# Role-based scoping
	if not is_admin:
		if executive and executive.strip() and executive != "ALL":
			scoped_exec = [executive] if executive in allowed_subordinates else allowed_subordinates
		else:
			scoped_exec = allowed_subordinates
		aliases = _get_exec_aliases(scoped_exec)
		conds.append("(user IN %s OR user_name IN %s)")
		params.extend([tuple(aliases), tuple(aliases)])
	else:
		if executive and executive.strip() and executive != "ALL":
			aliases = _get_exec_aliases([executive])
			conds.append("(user IN %s OR user_name IN %s)")
			params.extend([tuple(aliases), tuple(aliases)])

	if activity_type and activity_type.strip() and activity_type != "ALL":
		conds.append("activity_type = %s")
		params.append(activity_type.strip())

	if module and module.strip() and module != "ALL":
		conds.append("reference_doctype = %s")
		params.append(module.strip())

	where = " AND ".join(conds)

	# 1. Summary KPI Counters
	kpi_row = frappe.db.sql(f"""
		SELECT
			COUNT(*) as total_activities,
			COUNT(CASE WHEN activity_type = 'New Lead Created' THEN 1 END) as new_leads_count,
			COUNT(CASE WHEN activity_type LIKE '%%Remark%%' THEN 1 END) as followups_done,
			COUNT(CASE WHEN activity_type = 'Follow-up Rescheduled' THEN 1 END) as rescheduled_count,
			COUNT(CASE WHEN activity_type = 'Deal Won' THEN 1 END) as deals_won,
			COUNT(CASE WHEN activity_type = 'Deal Lost' THEN 1 END) as deals_lost,
			COUNT(CASE WHEN activity_type = 'Visit Done' THEN 1 END) as visits_done,
			COUNT(DISTINCT party_name) as records_touched,
			COUNT(CASE WHEN reference_doctype = 'Hbs Crm Lead' THEN 1 END) as leads_count,
			COUNT(CASE WHEN reference_doctype = 'Hbs Tally Renewal' THEN 1 END) as renewals_count,
			COUNT(CASE WHEN reference_doctype = 'Hbs Outstanding' THEN 1 END) as outstanding_count,
			COUNT(CASE WHEN reference_doctype = 'support_ticket' THEN 1 END) as tickets_count
		FROM `tabHbs Executive Activity Log`
		WHERE {where}
	""", tuple(params), as_dict=True)[0]

	# 2. Hourly breakdown (9 AM - 8 PM)
	hourly_raw = frappe.db.sql(f"""
		SELECT HOUR(activity_time) as h, COUNT(*) as cnt
		FROM `tabHbs Executive Activity Log`
		WHERE {where} AND activity_time IS NOT NULL
		GROUP BY HOUR(activity_time)
		ORDER BY h ASC
	""", tuple(params), as_dict=True)

	hourly_map = {r["h"]: r["cnt"] for r in hourly_raw}
	hourly_data = []
	for hour in range(9, 20):
		label = f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"
		hourly_data.append({
			"hour": hour,
			"label": label,
			"count": hourly_map.get(hour, 0)
		})

	# 3. Timeline records list
	rows = frappe.db.sql(f"""
		SELECT
			name, user, user_name, activity_date, activity_time, activity_type,
			reference_doctype, reference_name, party_name, contact_person,
			contact_phone, follow_up_date, status_before, status_after, details
		FROM `tabHbs Executive Activity Log`
		WHERE {where}
		ORDER BY activity_time DESC
		LIMIT %s OFFSET %s
	""", tuple(params + [cint(limit), offset]), as_dict=True)

	# 4. Active Executives Filter List
	exec_conds = ["activity_date = %s", "user IS NOT NULL", "user != 'Administrator'"]
	exec_params = [target_date]
	if not is_admin:
		exec_conds.append("(user IN %s OR user_name IN %s)")
		exec_params.extend([tuple(aliases), tuple(aliases)])
	exec_rows = frappe.db.sql(f"""
		SELECT DISTINCT user, user_name
		FROM `tabHbs Executive Activity Log`
		WHERE {" AND ".join(exec_conds)}
		ORDER BY user_name ASC
	""", tuple(exec_params), as_dict=True)

	# 5. Team Executive Daily Scorecard (Who worked today & work hours span)
	scorecard_conds = ["activity_date = %s", "user IS NOT NULL", "user != 'Administrator'"]
	scorecard_params = [target_date]
	if not is_admin:
		scorecard_conds.append("(user IN %s OR user_name IN %s)")
		scorecard_params.extend([tuple(aliases), tuple(aliases)])
	scorecard_raw = frappe.db.sql(f"""
		SELECT
			user,
			COALESCE(NULLIF(user_name, ''), user) as user_name,
			COUNT(*) as total_actions,
			COUNT(CASE WHEN activity_type = 'New Lead Created' THEN 1 END) as new_leads,
			COUNT(CASE WHEN activity_type LIKE '%%Remark%%' THEN 1 END) as followups,
			COUNT(CASE WHEN activity_type = 'Deal Won' THEN 1 END) as deals_won,
			COUNT(CASE WHEN activity_type = 'Visit Done' THEN 1 END) as visits_done,
			COUNT(CASE WHEN reference_doctype = 'support_ticket' AND activity_type = 'Ticket Created' THEN 1 END) as tickets_created,
			COUNT(CASE WHEN reference_doctype = 'support_ticket' AND activity_type != 'Ticket Created' THEN 1 END) as tickets_worked,
			COUNT(DISTINCT party_name) as accounts_touched,
			MIN(activity_time) as first_time,
			MAX(activity_time) as last_time
		FROM `tabHbs Executive Activity Log`
		WHERE {" AND ".join(scorecard_conds)}
		GROUP BY user, user_name
		ORDER BY total_actions DESC
	""", tuple(scorecard_params), as_dict=True)

	active_uids = {r["user"] for r in scorecard_raw}
	team_scorecard = list(scorecard_raw)
	candidate_uids = allowed_subordinates if not is_admin else [
		u["name"] for u in frappe.db.sql("SELECT name FROM `tabUser` WHERE enabled=1 AND user_type='System User' AND name NOT IN ('Administrator', 'Guest')", as_dict=True)
	]
	for c_uid in (candidate_uids or []):
		if c_uid and c_uid not in active_uids and c_uid not in ("Administrator", "admin", "Guest"):
			c_name = frappe.get_cached_value("User", c_uid, "full_name") or c_uid
			team_scorecard.append({
				"user": c_uid,
				"user_name": c_name,
				"total_actions": 0,
				"new_leads": 0,
				"followups": 0,
				"deals_won": 0,
				"visits_done": 0,
				"tickets_created": 0,
				"tickets_worked": 0,
				"accounts_touched": 0,
				"first_time": None,
				"last_time": None,
				"is_inactive": True
			})

	# 6. Page Visit & Active Screen Time Aggregation (single indexed query)
	pv_conds = ["visit_date = %s", "user != 'Administrator'"]
	pv_params = [target_date]
	if not is_admin:
		pv_conds.append("user IN %s")
		pv_params.append(tuple(allowed_subordinates or [user]))

	app_time_rows = frappe.db.sql(f"""
		SELECT user, COALESCE(SUM(active_seconds), 0) as total_secs
		FROM `tabHbs Page Visit Log`
		WHERE {" AND ".join(pv_conds)}
		GROUP BY user
	""", tuple(pv_params), as_dict=True)
	app_time_map = {r["user"]: cint(r["total_secs"]) for r in app_time_rows}

	for r in team_scorecard:
		r["app_time_seconds"] = app_time_map.get(r["user"], 0)

	page_visits = []
	if executive and executive.strip() and executive != "ALL":
		target_execs = [executive.strip()] if is_admin else (
			[executive.strip()] if executive.strip() in (allowed_subordinates or []) else (allowed_subordinates or [user])
		)
		page_visits = frappe.db.sql("""
			SELECT page_name, page_route, active_seconds, visit_count, first_visit_time, last_visit_time
			FROM `tabHbs Page Visit Log`
			WHERE visit_date = %s AND user IN %s
			ORDER BY active_seconds DESC, visit_count DESC
		""", (target_date, tuple(target_execs)), as_dict=True)

	team_scorecard.sort(key=lambda x: (-x["total_actions"], -x["app_time_seconds"], str(x["user_name"])))

	return {
		"date": str(target_date),
		"executive": executive or "ALL",
		"kpis": kpi_row,
		"hourly": hourly_data,
		"timeline": rows,
		"executives": exec_rows,
		"scorecard": team_scorecard,
		"page_visits": page_visits
	}
