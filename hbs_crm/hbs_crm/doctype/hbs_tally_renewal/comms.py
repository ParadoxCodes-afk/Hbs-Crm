"""Email templates, quotation HTML/PDF rendering, and email sending for Hbs Tally Renewal."""

import json
import re

import frappe
from frappe import _

from hbs_crm.hbs_crm.utils import get_logged_in_user_context, is_owner_or_admin


DEFAULT_RENEWAL_EMAIL_SUBJECT = "Quotation for Tally TSS Renewal - Serial: {{ doc.tss_tally_serial or doc.tally_serial or '' }} ({{ doc.cc_acc_name or doc.portal_acc_name or doc.cc_contact or doc.portal_contact or doc.tss_tally_serial or doc.tally_serial or 'Valued Client' }})"


DEFAULT_RENEWAL_EMAIL_BODY = """<p>Dear {{ doc.cc_contact or doc.portal_contact or doc.cc_acc_name or doc.portal_acc_name or ('Serial ' ~ (doc.tss_tally_serial or doc.tally_serial or '')) or 'Valued Client' }},</p>
<p>Greetings from HBS!</p>
<p>Please find below the quotation for the renewal of your Tally Software Services (TSS):</p>
<div style="background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 12px 16px; margin: 12px 0; font-family: sans-serif;">
	<table style="width: 100%; border-collapse: collapse; font-size: 13px;">
		<tr>
			<td style="padding: 4px 0; color: #64748b; width: 160px;"><b>Company / Account:</b></td>
			<td style="padding: 4px 0; color: #1e293b;"><b>{{ doc.cc_acc_name or doc.portal_acc_name or doc.cc_contact or doc.portal_contact or doc.tss_tally_serial or doc.tally_serial or 'N/A' }}</b></td>
		</tr>
		<tr>
			<td style="padding: 4px 0; color: #64748b;"><b>Tally Serial Number:</b></td>
			<td style="padding: 4px 0; color: #1e293b;"><b>{{ doc.tss_tally_serial or doc.tally_serial or 'N/A' }}</b></td>
		</tr>
		<tr>
			<td style="padding: 4px 0; color: #64748b;"><b>License / Edition:</b></td>
			<td style="padding: 4px 0; color: #1e293b;">{{ doc.license or doc.edition or doc.flavour or 'TallyPrime' }}</td>
		</tr>
		<tr>
			<td style="padding: 4px 0; color: #64748b;"><b>TSS Expiry Date:</b></td>
			<td style="padding: 4px 0; color: #1e293b;">{{ doc.acc_expiry_date or doc.portal_expiry_date or 'N/A' }}</td>
		</tr>
		{% if doc.cc_amount or doc.final_total %}
		<tr>
			<td style="padding: 6px 0 4px 0; color: #059669; font-size: 14px;"><b>Renewal Amount:</b></td>
			<td style="padding: 6px 0 4px 0; color: #059669; font-size: 14px; font-weight: bold;">₹{{ doc.final_total or doc.cc_amount }}</td>
		</tr>
		{% endif %}
	</table>
</div>
<p><b>Benefits of Active Tally TSS:</b></p>
<ul style="margin-top: 4px; margin-bottom: 12px; padding-left: 20px; color: #334155; font-size: 13px;">
	<li>Access to latest TallyPrime releases, product upgrades &amp; feature enhancements.</li>
	<li>Seamless connected e-Invoicing and e-Way Bill generation directly from Tally.</li>
	<li>Automated banking features, payment reconciliations, and bank statement import.</li>
	<li>Anytime, anywhere secure remote access and web browser reports.</li>
	<li>Continuous compliance with latest statutory and tax changes.</li>
</ul>
<p>Please review and let us know your confirmation to proceed with the renewal.</p>
<p>Warm regards,<br>
<b>{{ executive.full_name or 'HBS Sales Team' }}</b>
{%- if executive.designation %}<br>{{ executive.designation }}{% endif -%}
{%- if executive.mobile_no %}<br>Mobile: {{ executive.mobile_no }}{% endif -%}
{%- if executive.email %}<br>Email: {{ executive.email }}{% endif -%}
</p>"""


def get_renewal_client_recipients(doc):
	"""Resolve deduplicated recipient emails from admin_id, portal_email, then cc_email/director_email."""
	recipients = []
	for raw in [getattr(doc, "admin_id", None), getattr(doc, "portal_email", None)]:
		if raw and str(raw).strip():
			for e in str(raw).replace(";", ",").split(","):
				e = e.strip()
				if e and "@" in e and e.lower() not in [r.lower() for r in recipients]:
					recipients.append(e)

	if not recipients:
		for raw in [getattr(doc, "cc_email", None), getattr(doc, "director_email", None)]:
			if raw and str(raw).strip():
				for e in str(raw).replace(";", ",").split(","):
					e = e.strip()
					if e and "@" in e and e.lower() not in [r.lower() for r in recipients]:
						recipients.append(e)

	return recipients


def get_renewal_executive_context(doc):
	"""Resolve Executive 1 (crm_ex_1) contact details for renewal email templates."""
	exec_user = (getattr(doc, "crm_ex_1", None) or "").strip()
	if exec_user and frappe.db.exists("User", exec_user):
		return get_logged_in_user_context(exec_user)
	return {
		"full_name": "HBS Sales Team",
		"email": "",
		"mobile_no": "",
		"phone": "",
		"phone_number": "",
		"designation": "",
	}


def render_renewal_email_for_doc(doc, executive_dict=None):
	"""Render email subject and body using Jinja from settings or defaults."""
	if executive_dict is None:
		executive_dict = get_renewal_executive_context(doc)
	settings = frappe.get_single("Hbs CRM Email Settings") if frappe.db.exists("DocType", "Hbs CRM Email Settings") else frappe._dict()
	subject_template = (getattr(settings, "renewal_email_subject", None) or "").strip() or DEFAULT_RENEWAL_EMAIL_SUBJECT
	body_template = (getattr(settings, "renewal_email_body", None) or "").strip() or DEFAULT_RENEWAL_EMAIL_BODY

	context = {"doc": doc, "executive": executive_dict, "logged_in_user": executive_dict}
	subject = frappe.render_template(subject_template, context)
	message = frappe.render_template(body_template, context)
	return {"subject": subject, "message": message}


def get_renewal_email_template_defaults():
	"""Fetch default renewal quotation email settings configured in Hbs CRM Email Settings."""
	settings = frappe.get_single("Hbs CRM Email Settings") if frappe.db.exists("DocType", "Hbs CRM Email Settings") else frappe._dict()
	subject = (getattr(settings, "renewal_email_subject", None) or "").strip() or DEFAULT_RENEWAL_EMAIL_SUBJECT
	message = (getattr(settings, "renewal_email_body", None) or "").strip() or DEFAULT_RENEWAL_EMAIL_BODY
	sender_name = getattr(settings, "sender_name", None) or "HBS Sales Team"
	from_email = getattr(settings, "email_id", None) or "tally@hbsmail.in"
	return {
		"subject": subject,
		"message": message,
		"sender_name": sender_name,
		"from_email": from_email,
	}


def get_rendered_renewal_email_template(name):
	"""Render TSS quotation email subject and body using Hbs CRM Email Settings and doc fields."""
	from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.hbs_tally_renewal import has_permission

	doc = frappe.get_doc("Hbs Tally Renewal", name)
	user = frappe.session.user
	if not is_owner_or_admin(user) and not has_permission(doc, "read", user):
		frappe.throw(_("Permission Denied"), title=_("Permission Denied"))

	settings = frappe.get_single("Hbs CRM Email Settings") if frappe.db.exists("DocType", "Hbs CRM Email Settings") else frappe._dict()
	exec_dict = get_renewal_executive_context(doc)

	rendered = render_renewal_email_for_doc(doc, exec_dict)
	user_email = exec_dict.get("email") or (frappe.session.user if frappe.session and "@" in str(frappe.session.user) else "")
	recipients = get_renewal_client_recipients(doc)

	return {
		"subject": rendered["subject"],
		"message": rendered["message"],
		"to_email": ", ".join(recipients),
		"cc_email": user_email,
		"from_email": settings.email_id or "tally@hbsmail.in",
		"sender_name": settings.sender_name or "HBS Sales Team",
	}


def get_renewal_quotation_pdf_attachment(doc):
	"""Render the HBS Renewal Quotation print format to PDF and return an attachments list (or [] on failure)."""
	from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.hbs_tally_renewal import assign_renewal_pi_and_date

	try:
		assign_renewal_pi_and_date(doc)
		name_str = str(doc.name)
		doc.name = name_str
		pdf_content = frappe.get_print(
			doctype=doc.doctype,
			name=name_str,
			doc=doc,
			print_format="HBS Renewal Quotation",
			as_pdf=True,
		)
		if pdf_content:
			fname = f"Quotation_{doc.tss_tally_serial or doc.tally_serial or doc.name}.pdf"
			return [{"fname": fname, "fcontent": pdf_content}]
	except Exception as e:
		frappe.log_error(f"PDF generation error for Renewal {doc.name}: {str(e)}", "Quotation PDF Warning")
	return []


def get_renewal_quotation_html(name):
	"""Render the HBS Renewal Quotation print format to HTML for preview inside modal."""
	from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.hbs_tally_renewal import assign_renewal_pi_and_date, has_permission

	name_str = str(name)
	doc = frappe.get_doc("Hbs Tally Renewal", name_str)
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user) and not has_permission(doc, "read", user):
		frappe.throw(_("Permission Denied"), frappe.PermissionError)

	assign_renewal_pi_and_date(doc)
	doc.name = str(doc.name)
	raw_html = frappe.get_print(
		doctype="Hbs Tally Renewal",
		name=name_str,
		doc=doc,
		print_format="HBS Renewal Quotation",
		as_pdf=False,
	)
	return re.sub(r'<div class="action-banner[^>]*>[\s\S]*?</div>', "", raw_html)


def download_renewal_quotation_pdf(name, print_format=None):
	"""Download the renewal quotation as PDF with '{Account_Name}_Renewal_Quotation.pdf' filename."""
	from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.hbs_tally_renewal import assign_renewal_pi_and_date, has_permission

	name_str = str(name)
	doc = frappe.get_doc("Hbs Tally Renewal", name_str)
	user = frappe.session.user if frappe.session else "System"
	if not is_owner_or_admin(user) and not has_permission(doc, "read", user):
		frappe.throw(_("Permission Denied"), frappe.PermissionError)

	assign_renewal_pi_and_date(doc)
	pformat = print_format or getattr(doc, "quotation_format", None) or "HBS Renewal Quotation"
	doc.name = str(doc.name)

	pdf_content = frappe.get_print(
		doctype="Hbs Tally Renewal",
		name=name_str,
		doc=doc,
		print_format=pformat,
		as_pdf=True,
	)

	company = (getattr(doc, "cc_acc_name", None) or getattr(doc, "portal_acc_name", None) or getattr(doc, "company_name", None) or str(doc.name)).strip()
	safe_company = re.sub(r'[\\/*?:"<>|]', "_", company).strip()
	filename = f"{safe_company}_Renewal_Quotation.pdf" if safe_company else f"{doc.name}_Renewal_Quotation.pdf"

	frappe.local.response.filename = filename
	frappe.local.response.filecontent = pdf_content
	frappe.local.response.type = "download"


def _resolve_sender(from_email=None, sender_name=None):
	display_name = sender_name or "HBS Sales Team"
	email_addr = from_email or "tally@hbsmail.in"
	if frappe.db.exists("Hbs CRM Email Settings"):
		settings = frappe.get_doc("Hbs CRM Email Settings")
		if not from_email and settings.email_id:
			email_addr = settings.email_id
		if not sender_name and settings.sender_name:
			display_name = settings.sender_name
	return f"{display_name} <{email_addr}>", email_addr


def send_manual_renewal_email(name, to_email, subject, message, cc_email=None, from_email=None, sender_name=None, extra_attachments=None, attach_print=1):
	"""Backend endpoint for sending interactive quotation email to client for Hbs Tally Renewal."""
	from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.hbs_tally_renewal import assign_renewal_pi_and_date, has_permission

	doc = frappe.get_doc("Hbs Tally Renewal", name)
	user = frappe.session.user
	if not is_owner_or_admin(user) and not has_permission(doc, "read", user):
		frappe.throw(_("You do not have permission to send quotation for this renewal."), title=_("Permission Denied"))

	if not to_email:
		frappe.throw(_("Recipient 'To' Email is required."))

	user_email = (frappe.session.user or "").strip().lower()
	recipients_list = [e.strip() for e in to_email.split(",") if e.strip()]
	if user_email and [e.lower() for e in recipients_list] == [user_email]:
		frappe.throw(_("The 'To' field cannot be your own executive email ({0}). Please enter the client's email address.").format(to_email))

	if not doc.cc_email and recipients_list:
		doc.db_set("cc_email", recipients_list[0], update_modified=False)
		doc.cc_email = recipients_list[0]

	sender, email_addr = _resolve_sender(from_email, sender_name)
	assign_renewal_pi_and_date(doc)

	attachments = []
	if frappe.utils.cint(attach_print) == 1:
		attachments.extend(get_renewal_quotation_pdf_attachment(doc))
	if extra_attachments:
		if isinstance(extra_attachments, str):
			try:
				extra_attachments = json.loads(extra_attachments)
			except Exception:
				extra_attachments = [extra_attachments]

		for file_url in extra_attachments:
			if not file_url or not isinstance(file_url, str):
				continue
			file_url = file_url.strip()
			if not file_url:
				continue
			try:
				file_names = frappe.get_all("File", filters={"file_url": file_url}, fields=["name", "file_name"])
				if file_names:
					file_doc = frappe.get_doc("File", file_names[0].name)
					attachments.append({"fname": file_doc.file_name, "fcontent": file_doc.get_content()})
			except Exception as e:
				frappe.log_error(f"Failed to attach file {file_url}: {str(e)}", "Email Attachment Error")

	frappe.sendmail(
		recipients=recipients_list,
		cc=[e.strip() for e in cc_email.split(",") if e.strip()] if cc_email else None,
		sender=sender,
		reply_to=email_addr,
		subject=subject,
		message=message,
		attachments=attachments if attachments else None,
		reference_doctype=doc.doctype,
		reference_name=doc.name,
		expose_recipients="header",
		now=True,
	)

	return True


def send_bulk_renewal_email(names, subject_template, message_template, cc_email=None, from_email=None, sender_name=None, attach_print=1):
	"""Send batch quotation emails to multiple selected Hbs Tally Renewal records with Jinja template rendering."""
	from hbs_crm.hbs_crm.doctype.hbs_tally_renewal.hbs_tally_renewal import assign_renewal_pi_and_date, has_permission

	if isinstance(names, str):
		try:
			names = json.loads(names)
		except Exception:
			names = [n.strip() for n in names.split(",") if n.strip()]

	if not names or not isinstance(names, list):
		frappe.throw(_("No renewal records selected for bulk email."))

	sender, email_addr = _resolve_sender(from_email, sender_name)
	logged_in_user_dict = get_logged_in_user_context()
	user_email = frappe.session.user if frappe.session and frappe.session.user else "System"
	default_exec_cc = cc_email or logged_in_user_dict.get("email") or (frappe.session.user if frappe.session and "@" in str(frappe.session.user) else None)

	user_role = frappe.db.get_value("Hbs User Hierarchy", {"user": user_email}, "role_type")
	can_bulk_all = is_owner_or_admin(user_email) or user_role == "Manager"

	sent_records = []
	skipped_records = []
	failed_records = []

	for name in names:
		serial = "-"
		party = "-"
		try:
			doc = frappe.get_doc("Hbs Tally Renewal", name)
			serial = str(doc.tss_tally_serial or doc.tally_serial or doc.name or "-").strip()
			party = str(doc.cc_acc_name or doc.portal_acc_name or "-").strip()

			if not can_bulk_all and not has_permission(doc, "read", user_email):
				failed_records.append({
					"name": name,
					"serial": serial,
					"party": party,
					"email": "-",
					"error": _("Permission Denied"),
				})
				continue

			recipients = get_renewal_client_recipients(doc)
			if not recipients:
				skipped_records.append({
					"name": name,
					"serial": serial,
					"party": party,
					"reason": _("No Email ID found"),
				})
				continue

			assign_renewal_pi_and_date(doc)
			exec_dict = get_renewal_executive_context(doc)
			ctx = {"doc": doc, "executive": exec_dict, "logged_in_user": exec_dict}
			rendered_subject = frappe.render_template(subject_template, ctx)
			rendered_message = frappe.render_template(message_template, ctx)

			cc = [e.strip() for e in default_exec_cc.split(",") if e.strip()] if default_exec_cc else None
			pdf_attach = get_renewal_quotation_pdf_attachment(doc) if frappe.utils.cint(attach_print) == 1 else []

			frappe.sendmail(
				recipients=recipients,
				cc=cc,
				sender=sender,
				reply_to=email_addr,
				subject=rendered_subject,
				message=rendered_message,
				attachments=pdf_attach if pdf_attach else None,
				reference_doctype=doc.doctype,
				reference_name=doc.name,
				expose_recipients="header",
				now=True,
			)

			sent_records.append({
				"name": name,
				"serial": serial,
				"party": party,
				"email": ", ".join(recipients),
			})
		except Exception as e:
			err_str = str(e)
			frappe.log_error(f"Bulk quotation email failed for {name}: {err_str}", "Bulk Renewal Email Error")
			failed_records.append({
				"name": name,
				"serial": serial,
				"party": party,
				"email": "-",
				"error": err_str,
			})

	frappe.db.commit()

	return {
		"status": "success",
		"success_count": len(sent_records),
		"sent_records": sent_records,
		"skipped_records": skipped_records,
		"skipped_no_email": [r["name"] for r in skipped_records],
		"failed_records": failed_records,
	}
