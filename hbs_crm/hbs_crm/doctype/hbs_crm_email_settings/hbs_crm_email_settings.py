# Copyright (c) 2026, Hbs and contributors
# For license information, please see license.txt

import smtplib
import frappe
from frappe import _
from frappe.model.document import Document


class HbsCRMEmailSettings(Document):
	def validate(self):
		if self.enable_auto_email and not self.email_id:
			frappe.throw(_("Please provide an Email ID / Username when Auto Email is enabled."))
		if self.email_id and not self.get_password("password", raise_exception=False):
			frappe.throw(_("Please enter Password / App Password for Email ID."))
		sup_email = (getattr(self, "support_email_id", None) or "").strip()
		if sup_email and not self.get_password("support_password", raise_exception=False):
			frappe.throw(_("Please enter Support App Password for Support Email ID."))

	def on_update(self):
		if self.smtp_server and self.email_id:
			self.sync_frappe_email_account()
		sup_email = (getattr(self, "support_email_id", None) or "").strip()
		if self.smtp_server and sup_email and sup_email.lower() != (self.email_id or "").strip().lower():
			self._upsert_email_account("HBS Support Email Account", sup_email, "support_password", is_default=False)

	def _upsert_email_account(self, account_name, email_id, password_field, is_default=False):
		existing = account_name if frappe.db.exists("Email Account", account_name) else frappe.db.get_value("Email Account", {"email_id": email_id}, "name")
		if existing:
			email_account = frappe.get_doc("Email Account", existing)
		else:
			email_account = frappe.new_doc("Email Account")
			email_account.email_account_name = account_name

		email_account.email_id = email_id
		email_account.smtp_server = self.smtp_server
		email_account.smtp_port = self.smtp_port or 587
		email_account.use_tls = 1 if self.use_tls else 0
		email_account.use_ssl = 1 if self.use_ssl else 0
		email_account.enable_outgoing = 1
		email_account.default_outgoing = 1 if is_default else 0

		raw_password = self.get_password(password_field, raise_exception=False)
		if raw_password:
			email_account.password = raw_password

		email_account.flags.ignore_permissions = True
		email_account.save()

	def sync_frappe_email_account(self):
		"""Sync settings to a standard Frappe Email Account to enable seamless email queuing."""
		self._upsert_email_account("HBS CRM Email Account", self.email_id, "password", is_default=True)

	@frappe.whitelist()
	def test_smtp_connection(self):
		"""Test connection to the SMTP server with provided credentials."""
		if not self.smtp_server:
			frappe.throw(_("Please specify an SMTP Server / Host."))
		if not self.email_id:
			frappe.throw(_("Please specify an Email ID / Username."))

		password = self.get_password("password", raise_exception=False)
		if not password and frappe.db.exists("Hbs CRM Email Settings"):
			password = frappe.get_doc("Hbs CRM Email Settings").get_password("password", raise_exception=False)

		if not password:
			frappe.throw(_("Please enter your SMTP Password before testing connection."))

		port = int(self.smtp_port or 587)

		try:
			if self.use_ssl:
				server = smtplib.SMTP_SSL(self.smtp_server, port, timeout=10)
			else:
				server = smtplib.SMTP(self.smtp_server, port, timeout=10)
				if self.use_tls:
					server.starttls()

			server.login(self.email_id, password)
			server.quit()
			frappe.msgprint(_("SMTP Connection Successful! Credentials are valid."), title=_("Success"), indicator="green")
			return True
		except Exception as e:
			frappe.msgprint(_("SMTP Connection Failed: {0}").format(str(e)), title=_("Connection Error"), indicator="red")
			return False


@frappe.whitelist()
def update_renewal_email_template_for_executives():
	"""Update live database record for Hbs CRM Email Settings so template reflects Executive 1 details."""
	if not frappe.db.exists("DocType", "Hbs CRM Email Settings"):
		return False

	doc = frappe.get_single("Hbs CRM Email Settings")
	current_body = doc.renewal_email_body or ""

	new_body = current_body

	import re
	clean_signature = (
		"<p>Warm regards,<br>\n"
		"<b>{{ executive.full_name or 'HBS Sales Team' }}</b>"
		"{%- if executive.designation %}<br>{{ executive.designation }}{% endif -%}"
		"{%- if executive.mobile_no %}<br>Mobile: {{ executive.mobile_no }}{% endif -%}"
		"{%- if executive.email %}<br>Email: {{ executive.email }}{% endif -%}\n"
		"</p>"
	)

	if "Warm regards" in new_body:
		has_closing_div = new_body.strip().endswith("</div>")
		clean_sig = clean_signature + ("</div>" if has_closing_div else "")
		new_body = re.sub(r"<p[^>]*>\s*Warm regards[\s\S]*$", clean_sig, new_body)
	elif not new_body.strip():
		from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.hbs_tally_renewal import DEFAULT_RENEWAL_EMAIL_BODY
		new_body = DEFAULT_RENEWAL_EMAIL_BODY

	frappe.db.set_single_value("Hbs CRM Email Settings", "renewal_email_body", new_body)
	frappe.db.commit()
	return True
