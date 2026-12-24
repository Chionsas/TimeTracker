"""
Client Notification Service
Handles notifications for client portal users
"""

import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union
from urllib.parse import quote

from flask_babel import gettext as _

from app import db
from app.models import Client, Contact
from app.models.client_notification import (
    ClientNotification,
    ClientNotificationPreferences,
    NotificationType,
    format_params,
)
from app.utils.email import send_template_email
from app.utils.i18n_helpers import N_, in_client_locale
from app.utils.timezone import now_in_app_timezone

logger = logging.getLogger(__name__)

# Notification text: a plain string, or an untranslated message from _text().
Text = Union[str, Tuple[str, Dict[str, Any]]]


def _text(message: str, **params) -> Tuple[str, Dict[str, Any]]:
    """Notification text that the portal shows in the visitor's language.

    The stored title/message is rendered once, in the client's language, for the email
    and the live push; the portal reads the untranslated message back from
    ``extra_data["i18n"]`` (see ``ClientNotification.localized``), because a visitor
    can switch the portal language and older notifications would otherwise stay in
    the language they were created in.
    """
    return message, params


class ClientNotificationService:
    """Service for managing client notifications"""

    def create_notification(
        self,
        client_id: int,
        notification_type: str,
        title: Text,
        message: Text,
        link_url: Optional[str] = None,
        link_text: Optional[Text] = None,
        metadata: Optional[Dict[str, Any]] = None,
        send_email: bool = True,
    ) -> ClientNotification:
        """Create a notification for a client"""
        extra_data = dict(metadata or {})
        i18n = {}

        def render(field, text):
            if not isinstance(text, tuple):
                return text
            message, params = text
            # JSON keeps str/int/float; amounts are Decimal, and "%s" shows both the same.
            params = {k: v if v is None or isinstance(v, (str, int, float)) else str(v) for k, v in params.items()}
            i18n[field] = [message, params]
            return _(message, **format_params(params))

        title = render("title", title)
        message = render("message", message)
        link_text = render("link_text", link_text)
        if i18n:
            extra_data["i18n"] = i18n

        notification = ClientNotification(
            client_id=client_id,
            type=notification_type,
            title=title,
            message=message,
            link_url=link_url,
            link_text=link_text,
            extra_data=extra_data,
        )
        db.session.add(notification)
        db.session.commit()

        # Real-time: emit to client portal room
        try:
            from app import socketio

            socketio.emit(
                "client_notification",
                {
                    "id": notification.id,
                    "type": notification.type,
                    "title": notification.title,
                    "message": notification.message,
                    "link_url": notification.link_url,
                    "link_text": notification.link_text,
                },
                room=f"client_portal_{client_id}",
            )
            socketio.emit(
                "portal_refresh",
                {
                    "title": notification.title,
                    "message": notification.message,
                    "type": notification.type,
                    "reload": notification.type
                    in {
                        "invoice_created",
                        "invoice_paid",
                        "invoice_overdue",
                        "budget_alert",
                        "time_entry_approval",
                        "quote_available",
                        "project_milestone",
                    },
                },
                room=f"client_portal_{client_id}",
            )
        except Exception as e:
            logger.debug("SocketIO emit for client notification skipped: %s", e)

        # Send email if enabled
        if send_email:
            try:
                self._send_email_notification(notification)
            except Exception as e:
                logger.error(f"Failed to send email notification: {e}", exc_info=True)

        return notification

    @in_client_locale(lambda self, *a, **k: k.get("client_id", a[1] if len(a) > 1 else None))
    def notify_invoice_created(self, invoice_id: int, client_id: int):
        """Notify client about new invoice"""
        from app.models import Invoice

        invoice = Invoice.query.get(invoice_id)
        if not invoice:
            return
        from app.utils.billing_entities import notify_on_issue

        if notify_on_issue(invoice):
            # A draft of our legal entity: the client is told when it is issued, with its number
            return

        notification = self.create_notification(
            client_id=client_id,
            notification_type=NotificationType.INVOICE_CREATED.value,
            title=_text(N_("New Invoice: %(invoice_number)s"), invoice_number=invoice.display_number),
            message=_text(
                N_("A new invoice has been created for %(amount)s %(currency)s."),
                amount=invoice.total_amount,
                currency=invoice.currency_code,
            ),
            link_url=f"/client-portal/invoices/{quote(invoice.url_number, safe='')}",
            link_text=_text(N_("View Invoice")),
            metadata={"invoice_id": invoice_id},
        )
        return notification

    @in_client_locale(lambda self, *a, **k: k.get("client_id", a[1] if len(a) > 1 else None))
    def notify_invoice_paid(self, invoice_id: int, client_id: int, amount: float):
        """Notify client about invoice payment"""
        from app.models import Invoice

        invoice = Invoice.query.get(invoice_id)
        if not invoice:
            return
        # A draft is not the client's to see yet: no notice, and its portal link would not open
        if invoice.status == "draft":
            return

        # "Paid" only once the payments cover the invoice; a part payment is a payment received
        if invoice.payment_status in ("fully_paid", "overpaid"):
            title = _text(N_("Invoice Paid: %(invoice_number)s"), invoice_number=invoice.display_number)
        else:
            title = _text(N_("Payment Received: %(invoice_number)s"), invoice_number=invoice.display_number)

        notification = self.create_notification(
            client_id=client_id,
            notification_type=NotificationType.INVOICE_PAID.value,
            title=title,
            message=_text(
                N_("Payment of %(amount)s %(currency)s has been received for invoice %(invoice_number)s."),
                amount=amount,
                currency=invoice.currency_code,
                invoice_number=invoice.display_number,
            ),
            link_url=f"/client-portal/invoices/{quote(invoice.url_number, safe='')}",
            link_text=_text(N_("View Invoice")),
            metadata={"invoice_id": invoice_id, "amount": amount},
        )
        return notification

    @in_client_locale(lambda self, *a, **k: k.get("client_id", a[1] if len(a) > 1 else None))
    def notify_invoice_overdue(self, invoice_id: int, client_id: int, days_overdue: int):
        """Notify client about overdue invoice"""
        from app.models import Invoice

        invoice = Invoice.query.get(invoice_id)
        if not invoice:
            return

        notification = self.create_notification(
            client_id=client_id,
            notification_type=NotificationType.INVOICE_OVERDUE.value,
            title=_text(N_("Overdue Invoice: %(invoice_number)s"), invoice_number=invoice.display_number),
            message=_text(
                N_("Invoice %(invoice_number)s is %(days)s days overdue. Amount: %(amount)s %(currency)s."),
                invoice_number=invoice.display_number,
                days=days_overdue,
                amount=invoice.outstanding_amount,
                currency=invoice.currency_code,
            ),
            link_url=f"/client-portal/invoices/{quote(invoice.url_number, safe='')}",
            link_text=_text(N_("View Invoice")),
            metadata={"invoice_id": invoice_id, "days_overdue": days_overdue},
        )
        return notification

    @in_client_locale(lambda self, *a, **k: k.get("client_id", a[1] if len(a) > 1 else None))
    def notify_time_entry_approval(self, approval_id: int, client_id: int):
        """Notify client about time entry approval request"""
        from app.models.client_time_approval import ClientTimeApproval

        approval = ClientTimeApproval.query.get(approval_id)
        if not approval or not approval.time_entry:
            return

        notification = self.create_notification(
            client_id=client_id,
            notification_type=NotificationType.TIME_ENTRY_APPROVAL.value,
            title=_text(N_("Time Entry Approval Requested")),
            message=_text(
                N_("A time entry for %(project)s requires your approval."),
                project=approval.time_entry.project.name if approval.time_entry.project else _("project"),
            ),
            link_url=f"/client-portal/approvals/{approval_id}",
            link_text=_text(N_("Review Approval")),
            metadata={"approval_id": approval_id, "time_entry_id": approval.time_entry_id},
        )
        return notification

    @in_client_locale(lambda self, *a, **k: k.get("client_id", a[1] if len(a) > 1 else None))
    def notify_quote_available(self, quote_id: int, client_id: int):
        """Notify client about new quote"""
        from urllib.parse import quote as url_quote  # the module's ``quote``, shadowed below

        from app.models import Quote

        quote = Quote.query.get(quote_id)
        if not quote:
            return

        notification = self.create_notification(
            client_id=client_id,
            notification_type=NotificationType.QUOTE_AVAILABLE.value,
            title=_text(N_("New Quote: %(quote_number)s"), quote_number=quote.quote_number),
            message=_text(
                N_("A new quote has been created for %(amount)s %(currency)s."),
                amount=quote.total_amount,
                currency=quote.currency_code,
            ),
            link_url=f"/client-portal/quotes/{url_quote(quote.url_number, safe='')}",
            link_text=_text(N_("View Quote")),
            metadata={"quote_id": quote_id},
        )
        return notification

    @in_client_locale(lambda self, *a, **k: k.get("client_id", a[1] if len(a) > 1 else None))
    def notify_project_milestone(self, project_id: int, client_id: int, milestone_name: str):
        """Notify client about project milestone"""
        from app.models import Project

        project = Project.query.get(project_id)
        if not project:
            return

        notification = self.create_notification(
            client_id=client_id,
            notification_type=NotificationType.PROJECT_MILESTONE.value,
            title=_text(N_("Milestone Reached: %(milestone)s"), milestone=milestone_name),
            message=_text(
                N_("Project %(project)s has reached the milestone: %(milestone)s."),
                project=project.name,
                milestone=milestone_name,
            ),
            link_url=f"/client-portal/projects",
            link_text=_text(N_("View Projects")),
            metadata={"project_id": project_id, "milestone": milestone_name},
        )
        return notification

    @in_client_locale(lambda self, *a, **k: k.get("client_id", a[1] if len(a) > 1 else None))
    def notify_budget_alert(self, project_id: int, client_id: int, budget_percentage: float):
        """Notify client about budget threshold"""
        from app.models import Project

        project = Project.query.get(project_id)
        if not project:
            return

        notification = self.create_notification(
            client_id=client_id,
            notification_type=NotificationType.BUDGET_ALERT.value,
            title=_text(N_("Budget Alert: %(project)s"), project=project.name),
            message=_text(
                N_("Project %(project)s has reached %(percentage).0f%% of its budget."),
                project=project.name,
                percentage=budget_percentage,
            ),
            link_url=f"/client-portal/projects",
            link_text=_text(N_("View Project")),
            metadata={"project_id": project_id, "budget_percentage": budget_percentage},
        )
        return notification

    def _send_email_notification(self, notification: ClientNotification):
        """Send email notification to client contacts"""
        # Get notification preferences
        prefs = ClientNotificationPreferences.query.filter_by(client_id=notification.client_id).first()
        if not prefs or not prefs.email_enabled:
            return

        # Check if email is enabled for this notification type
        try:
            notif_type = NotificationType(notification.type)
            if not prefs.should_send_email(notif_type):
                return
        except ValueError:
            # Unknown notification type, default to sending
            pass

        # Get client contacts
        contacts = Contact.query.filter_by(client_id=notification.client_id, is_active=True).all()
        if not contacts:
            return

        # Resolve relative portal paths to absolute URLs for mail clients
        absolute_link_url = self._absolutize_link(notification.link_url)

        # Send email to all active contacts
        for contact in contacts:
            if contact.email:
                try:
                    send_template_email(
                        to=contact.email,
                        subject=notification.title,
                        template="email/client_notification.html",
                        notification=notification,
                        contact=contact,
                        absolute_link_url=absolute_link_url,
                    )
                except Exception as e:
                    logger.error(f"Failed to send notification email to {contact.email}: {e}", exc_info=True)

    @staticmethod
    def _absolutize_link(link_url: Optional[str]) -> Optional[str]:
        """Turn a portal-relative path into an absolute URL for outbound email."""
        if not link_url:
            return None
        if re.match(r"^https?://", link_url, re.IGNORECASE):
            return link_url
        from app.utils.urls import get_app_base_url

        base = get_app_base_url() or ""
        if not base:
            return link_url
        return base.rstrip("/") + "/" + link_url.lstrip("/")

    def mark_as_read(self, notification_id: int, client_id: int) -> bool:
        """Mark a notification as read"""
        notification = ClientNotification.query.filter_by(id=notification_id, client_id=client_id).first()
        if not notification:
            return False

        notification.mark_as_read()
        return True

    def mark_read_for_link(self, client_id: int, path: str) -> int:
        """Mark read the client's unread notifications that link to ``path``.

        Links are stored percent-encoded (an invoice number's space as %20);
        a request's path comes decoded, so both spellings are matched.
        """
        count = ClientNotification.query.filter(
            ClientNotification.client_id == client_id,
            ClientNotification.is_read.is_(False),
            ClientNotification.link_url.in_({path, quote(path)}),
        ).update({"is_read": True, "read_at": now_in_app_timezone()}, synchronize_session=False)
        if count:
            db.session.commit()
        return count

    def mark_all_as_read(self, client_id: int) -> int:
        """Mark all notifications as read for a client"""
        count = ClientNotification.query.filter_by(client_id=client_id, is_read=False).update(
            {"is_read": True, "read_at": datetime.utcnow()}
        )
        db.session.commit()
        return count

    def get_unread_count(self, client_id: int) -> int:
        """Get unread notification count"""
        return ClientNotification.get_unread_count(client_id)

    def get_notifications(self, client_id: int, limit: int = 50, unread_only: bool = False) -> List[ClientNotification]:
        """Get notifications for a client"""
        query = ClientNotification.query.filter_by(client_id=client_id)
        if unread_only:
            query = query.filter_by(is_read=False)
        return query.order_by(ClientNotification.created_at.desc()).limit(limit).all()


def notify_quote_shown(quote) -> None:
    """Tell the client a quote is there for them: once, when it starts being shown in the portal.

    Called after the commit that shows it; a failure is logged, never raised into that request.
    """
    if not quote.client_id:
        return
    try:
        ClientNotificationService().notify_quote_available(quote.id, quote.client_id)
    except Exception as e:
        logger.error(f"Failed to send client notification for quote {quote.id}: {e}", exc_info=True)
