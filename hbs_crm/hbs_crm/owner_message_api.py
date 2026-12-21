"""Owner-to-Executive instruction messages with realtime + unread-on-login popups."""

import json
import frappe
from frappe import _
from frappe.utils import cint, cstr, now_datetime
from hbs_crm.hbs_crm.services.access_policy import is_owner_or_admin


@frappe.whitelist(methods=["GET"])
def can_send_owner_message() -> bool:
	return bool(is_owner_or_admin())


@frappe.whitelist(methods=["GET", "POST"])
def get_active_executives(txt=""):
	"""Return active System Users for MultiSelectPills autocomplete."""
	if not is_owner_or_admin():
		return []
	q = cstr(txt or "").strip()
	filters = {"enabled": 1, "user_type": "System User", "name": ["not in", ["Guest"]]}
	or_filters = [["User", "name", "like", f"%{q}%"], ["User", "full_name", "like", f"%{q}%"]] if q else None
	users = frappe.get_all(
		"User",
		filters=filters,
		or_filters=or_filters,
		fields=["name as value", "full_name as description"],
		order_by="full_name asc",
		limit_page_length=25,
		ignore_permissions=True,
	)
	return users


def _parse_recipients(recipient=None, recipients=None) -> list[str]:
	if recipients:
		if isinstance(recipients, str):
			s = recipients.strip()
			if s.startswith("["):
				try:
					recipients = json.loads(s)
				except json.JSONDecodeError:
					recipients = [x.strip() for x in s.split(",") if x.strip()]
			else:
				recipients = [x.strip() for x in s.split(",") if x.strip()]
		return [cstr(u).strip() for u in recipients if cstr(u).strip()]
	rec = cstr(recipient or "").strip()
	return [rec] if rec else []


@frappe.whitelist(methods=["POST"])
def send_owner_message(message, recipient=None, recipients=None, send_to_all=0, subject=None, reference_doctype=None, reference_name=None):
	"""Create Hbs Owner Message record(s) and push realtime popup to recipient(s)."""
	if not is_owner_or_admin():
		frappe.throw(_("Only Owner or Admin can send instructions."), frappe.PermissionError)

	msg_text = cstr(message or "").strip()
	if not msg_text:
		frappe.throw(_("Message is required."), frappe.ValidationError)

	sender = frappe.session.user
	sender_name = frappe.db.get_value("User", sender, "full_name") or sender
	subj = cstr(subject or "").strip()
	ref_dt = cstr(reference_doctype or "").strip() or None
	ref_dn = cstr(reference_name or "").strip() or None
	if bool(ref_dt) != bool(ref_dn):
		ref_dt = ref_dn = None

	if cint(send_to_all):
		hierarchy_users = [u for u in frappe.get_all("Hbs User Hierarchy", pluck="user") if u and u != sender]
		targets = (
			frappe.get_all("User", filters={"name": ["in", hierarchy_users], "enabled": 1}, pluck="name")
			if hierarchy_users
			else []
		)
		if not targets:
			frappe.throw(_("No active executives found in Hbs User Hierarchy."))
	else:
		parsed = list(dict.fromkeys(_parse_recipients(recipient=recipient, recipients=recipients)))
		enabled_set = set(
			frappe.get_all("User", filters={"name": ["in", parsed], "enabled": 1}, pluck="name")
			if parsed
			else []
		)
		targets = [u for u in parsed if u in enabled_set]
		if not targets:
			frappe.throw(_("Please select at least one valid Executive."), frappe.ValidationError)

	created = []
	for user_id in dict.fromkeys(targets):
		doc = frappe.get_doc({
			"doctype": "Hbs Owner Message",
			"sender": sender,
			"sender_name": sender_name,
			"recipient": user_id,
			"subject": subj,
			"message": msg_text,
			"reference_doctype": ref_dt,
			"reference_name": ref_dn,
			"status": "Unread",
		})
		doc.insert(ignore_permissions=True)
		created.append(doc.name)
		frappe.publish_realtime(
			"hbs_owner_message",
			{
				"name": doc.name,
				"sender": sender,
				"sender_name": sender_name,
				"subject": subj,
				"message": msg_text,
				"reference_doctype": ref_dt or "",
				"reference_name": ref_dn or "",
				"creation": str(doc.creation),
			},
			user=user_id,
			after_commit=True,
		)

	return {"status": "sent", "count": len(created), "names": created}


@frappe.whitelist(methods=["GET"])
def get_unread_owner_messages():
	user = frappe.session.user
	if not user or user == "Guest":
		return []
	return frappe.get_all(
		"Hbs Owner Message",
		filters={"recipient": user, "status": "Unread"},
		fields=["name", "sender", "sender_name", "subject", "message", "reference_doctype", "reference_name", "creation"],
		order_by="creation asc",
		limit_page_length=20,
		ignore_permissions=True,
	)


@frappe.whitelist(methods=["POST"])
def mark_owner_message_read(name):
	user = frappe.session.user
	recipient = frappe.db.get_value("Hbs Owner Message", name, "recipient")
	if recipient is None:
		frappe.throw(_("Instruction not found"), frappe.DoesNotExistError)
	if recipient != user and not is_owner_or_admin(user):
		frappe.throw(_("Permission Denied"), frappe.PermissionError)
	frappe.db.set_value(
		"Hbs Owner Message",
		name,
		{"status": "Read", "read_at": now_datetime()},
	)
	return {"status": "Read", "name": name}
