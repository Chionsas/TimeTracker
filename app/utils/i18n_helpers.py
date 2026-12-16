"""
Internationalization helpers for translating model field values and choices.

This module provides translation functions for all enum-based fields in models,
ensuring consistent translations across the application.
"""

import functools
from contextlib import nullcontext

from flask_babel import force_locale
from flask_babel import gettext as _
from flask_babel import lazy_gettext as _l


def N_(message):
    """Mark a message for extraction without translating it here.

    For text stored or passed around in English (seed data, class attributes,
    service results) and translated with ``_()`` where it is shown.
    """
    return message


def client_locale(client):
    """Context for text sent to a client (emails, portal notifications, attached PDFs).

    Uses the client's preferred language when one is set; otherwise the current locale
    (the sender's) stays in effect. ``client`` may be a Client or a client id.
    """
    if client is not None and not hasattr(client, "preferred_language"):
        from app.models import Client

        client = Client.query.get(client)
    code = getattr(client, "preferred_language", None)
    return force_locale(code) if code else nullcontext()


def in_client_locale(get_client):
    """Decorator: run the function in ``client_locale(get_client(*args, **kwargs))``."""

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            with client_locale(get_client(*args, **kwargs)):
                return func(*args, **kwargs)

        return wrapper

    return decorator


# Task Status Translations
def get_task_status_display(status):
    """Get translated display name for task status"""
    status_map = {
        "todo": _("To Do"),
        "in_progress": _("In Progress"),
        "review": _("Review"),
        "done": _("Done"),
        "cancelled": _("Cancelled"),
    }
    return status_map.get(status, status.replace("_", " ").title())


def get_task_statuses():
    """Get list of all task statuses with translations"""
    return [
        ("todo", _("To Do")),
        ("in_progress", _("In Progress")),
        ("review", _("Review")),
        ("done", _("Done")),
        ("cancelled", _("Cancelled")),
    ]


# Task Priority Translations
def get_task_priority_display(priority):
    """Get translated display name for task priority"""
    priority_map = {"low": _("Low"), "medium": _("Medium"), "high": _("High"), "urgent": _("Urgent")}
    return priority_map.get(priority, priority.capitalize())


def get_task_priorities():
    """Get list of all task priorities with translations"""
    return [("low", _("Low")), ("medium", _("Medium")), ("high", _("High")), ("urgent", _("Urgent"))]


# Project Status Translations
def get_project_status_display(status):
    """Get translated display name for project status"""
    status_map = {"active": _("Active"), "inactive": _("Inactive"), "archived": _("Archived")}
    return status_map.get(status, status.capitalize())


def get_project_statuses():
    """Get list of all project statuses with translations"""
    return [("active", _("Active")), ("inactive", _("Inactive")), ("archived", _("Archived"))]


# Invoice Status Translations
def get_invoice_status_display(status):
    """Get translated display name for invoice status"""
    status_map = {
        "draft": _("Draft"),
        "issued": _("Issued"),
        "sent": _("Sent"),
        "paid": _("Paid"),
        "overdue": _("Overdue"),
        "cancelled": _("Cancelled"),
    }
    return status_map.get(status, status.capitalize())


def get_invoice_statuses():
    """Get list of all invoice statuses with translations"""
    return [
        ("draft", _("Draft")),
        ("sent", _("Sent")),
        ("paid", _("Paid")),
        ("overdue", _("Overdue")),
        ("cancelled", _("Cancelled")),
    ]


# Invoice Payment Status Translations
def get_payment_status_display(status):
    """Get translated display name for payment status"""
    status_map = {
        "unpaid": _("Unpaid"),
        "partially_paid": _("Partially Paid"),
        "fully_paid": _("Fully Paid"),
        "overpaid": _("Overpaid"),
    }
    return status_map.get(status, status.replace("_", " ").title())


def get_payment_statuses():
    """Get list of all payment statuses with translations"""
    return [
        ("unpaid", _("Unpaid")),
        ("partially_paid", _("Partially Paid")),
        ("fully_paid", _("Fully Paid")),
        ("overpaid", _("Overpaid")),
    ]


# Client Notification Type Translations
def get_notification_type_display(notification_type):
    """Get translated display name for a client notification type"""
    type_map = {
        "invoice_created": _("Invoice Created"),
        "invoice_paid": _("Invoice Paid"),
        "invoice_overdue": _("Invoice Overdue"),
        "project_milestone": _("Project Milestone"),
        "budget_alert": _("Budget Alert"),
        "time_entry_approval": _("Time Entry Approval"),
        "project_status_change": _("Project Status Change"),
        "quote_available": _("Quote Available"),
        "comment_added": _("Comment Added"),
        "file_uploaded": _("File Uploaded"),
        "general": _("General"),
    }
    return type_map.get(notification_type, notification_type.replace("_", " ").title())


# Payment Method Translations
def get_payment_method_display(method):
    """Get translated display name for payment method"""
    method_map = {
        "cash": _("Cash"),
        "check": _("Check"),
        "bank_transfer": _("Bank Transfer"),
        "credit_card": _("Credit Card"),
        "debit_card": _("Debit Card"),
        "paypal": _("PayPal"),
        "stripe": _("Stripe"),
        "company_card": _("Company Card"),
        "other": _("Other"),
    }
    return method_map.get(method, method.replace("_", " ").title())


def get_payment_methods():
    """Get list of all payment methods with translations"""
    return [
        ("cash", _("Cash")),
        ("check", _("Check")),
        ("bank_transfer", _("Bank Transfer")),
        ("credit_card", _("Credit Card")),
        ("debit_card", _("Debit Card")),
        ("paypal", _("PayPal")),
        ("stripe", _("Stripe")),
        ("company_card", _("Company Card")),
        ("other", _("Other")),
    ]


# Expense Status Translations
def get_expense_status_display(status):
    """Get translated display name for expense status"""
    status_map = {
        "pending": _("Pending"),
        "approved": _("Approved"),
        "rejected": _("Rejected"),
        "reimbursed": _("Reimbursed"),
    }
    return status_map.get(status, status.capitalize())


def get_expense_statuses():
    """Get list of all expense statuses with translations"""
    return [
        ("pending", _("Pending")),
        ("approved", _("Approved")),
        ("rejected", _("Rejected")),
        ("reimbursed", _("Reimbursed")),
    ]


# Expense Category Translations
def get_expense_category_display(category):
    """Get translated display name for expense category"""
    category_map = {
        "travel": _("Travel"),
        "meals": _("Meals"),
        "accommodation": _("Accommodation"),
        "supplies": _("Supplies"),
        "software": _("Software"),
        "equipment": _("Equipment"),
        "services": _("Services"),
        "marketing": _("Marketing"),
        "training": _("Training"),
        "other": _("Other"),
    }
    return category_map.get(category, category.capitalize())


def get_expense_categories():
    """Get list of all expense categories with translations"""
    return [
        ("travel", _("Travel")),
        ("meals", _("Meals")),
        ("accommodation", _("Accommodation")),
        ("supplies", _("Supplies")),
        ("software", _("Software")),
        ("equipment", _("Equipment")),
        ("services", _("Services")),
        ("marketing", _("Marketing")),
        ("training", _("Training")),
        ("other", _("Other")),
    ]


# Mileage Status Translations (same as expense)
def get_mileage_status_display(status):
    """Get translated display name for mileage status"""
    return get_expense_status_display(status)


def get_mileage_statuses():
    """Get list of all mileage statuses with translations"""
    return get_expense_statuses()


# Per Diem Status Translations (same as expense)
def get_per_diem_status_display(status):
    """Get translated display name for per diem status"""
    return get_expense_status_display(status)


def get_per_diem_statuses():
    """Get list of all per diem statuses with translations"""
    return get_expense_statuses()


# Import/Export Job Status Translations
def get_job_status_display(status):
    """Get translated display name for import/export job status"""
    status_map = {
        "pending": _("Pending"),
        "processing": _("Processing"),
        "completed": _("Completed"),
        "failed": _("Failed"),
        "partial": _("Partial"),
    }
    return status_map.get(status, status.capitalize())


def get_job_statuses():
    """Get list of all job statuses with translations"""
    return [
        ("pending", _("Pending")),
        ("processing", _("Processing")),
        ("completed", _("Completed")),
        ("failed", _("Failed")),
        ("partial", _("Partial")),
    ]


# Weekly Goal Status Translations
def get_goal_status_display(status):
    """Get translated display name for weekly goal status"""
    status_map = {
        "active": _("Active"),
        "completed": _("Completed"),
        "failed": _("Failed"),
        "cancelled": _("Cancelled"),
    }
    return status_map.get(status, status.capitalize())


def get_goal_statuses():
    """Get list of all goal statuses with translations"""
    return [
        ("active", _("Active")),
        ("completed", _("Completed")),
        ("failed", _("Failed")),
        ("cancelled", _("Cancelled")),
    ]


# Budget Alert Type/Level Translations
def get_alert_type_display(alert_type):
    """Get translated display name for budget alert type"""
    alert_map = {
        "warning_80": _("80% Budget Warning"),
        "warning_100": _("Budget Limit Reached"),
        "over_budget": _("Over Budget"),
    }
    return alert_map.get(alert_type, alert_type.replace("_", " ").title())


def get_alert_level_display(alert_level):
    """Get translated display name for alert level"""
    level_map = {"info": _("Info"), "warning": _("Warning"), "critical": _("Critical")}
    return level_map.get(alert_level, alert_level.capitalize())


def get_alert_levels():
    """Get list of all alert levels with translations"""
    return [("info", _("Info")), ("warning", _("Warning")), ("critical", _("Critical"))]


# Client Status Translations
def get_client_status_display(status):
    """Get translated display name for client status"""
    status_map = {"active": _("Active"), "inactive": _("Inactive")}
    return status_map.get(status, status.capitalize())


def get_client_statuses():
    """Get list of all client statuses with translations"""
    return [("active", _("Active")), ("inactive", _("Inactive"))]


# CRM: deal stages and statuses, lead statuses
def get_deal_stage_display(stage):
    """Get translated display name for a deal pipeline stage"""
    stage_map = {
        "prospecting": _("Prospecting"),
        "qualification": _("Qualification"),
        "proposal": _("Proposal"),
        "negotiation": _("Negotiation"),
        "closed_won": _("Closed Won"),
        "closed_lost": _("Closed Lost"),
    }
    return stage_map.get(stage, (stage or "").replace("_", " ").title())


def get_deal_status_display(status):
    """Get translated display name for deal status"""
    status_map = {"open": _("Open"), "won": _("Won"), "lost": _("Lost"), "cancelled": _("Cancelled")}
    return status_map.get(status, (status or "").title())


def get_lead_status_display(status):
    """Get translated display name for lead status"""
    status_map = {
        "new": _("New"),
        "contacted": _("Contacted"),
        "qualified": _("Qualified"),
        "converted": _("Converted"),
        "lost": _("Lost"),
    }
    return status_map.get(status, (status or "").title())


def get_crm_activity_type_display(activity_type):
    """Get translated display name for a CRM activity or communication type"""
    type_map = {
        "call": _("Call"),
        "email": _("Email"),
        "meeting": _("Meeting"),
        "note": _("Note"),
        "message": _("Message"),
        "stage_change": _("Stage change"),
        "status_change": _("Status change"),
        "score_change": _("Score change"),
    }
    return type_map.get(activity_type, (activity_type or "").replace("_", " ").title())


def get_audit_action_display(action):
    """Get translated display name for an audit log action"""
    action_map = {"created": _("Created"), "updated": _("Updated"), "deleted": _("Deleted")}
    return action_map.get(action, action)


# Generic Status Badge Classes
def get_status_badge_class(status, status_type="generic"):
    """Get Tailwind CSS badge classes for status"""
    # Common status colors
    badge_classes = {
        # Task statuses
        "todo": "bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300",
        "in_progress": "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-300",
        "review": "bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-300",
        "done": "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-300",
        "cancelled": "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-300",
        # Invoice/Payment statuses
        "draft": "bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300",
        "sent": "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-300",
        "paid": "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-300",
        "overdue": "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-300",
        "unpaid": "bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-300",
        "partially_paid": "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-300",
        "fully_paid": "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-300",
        # Approval statuses
        "pending": "bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-300",
        "approved": "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-300",
        "rejected": "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-300",
        "reimbursed": "bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-300",
        # Processing statuses
        "processing": "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-300",
        "completed": "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-300",
        "failed": "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-300",
        "partial": "bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-300",
        # Active/Inactive
        "active": "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-300",
        "inactive": "bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300",
        "archived": "bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300",
    }

    return badge_classes.get(status, "bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300")


def get_priority_badge_class(priority):
    """Get Tailwind CSS badge classes for priority"""
    priority_classes = {
        "low": "bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300",
        "medium": "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-300",
        "high": "bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-300",
        "urgent": "bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-300",
    }

    return priority_classes.get(priority, "bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-300")


# Register these functions to be available in templates
def register_i18n_filters(app):
    """Register i18n template filters"""
    app.jinja_env.filters["task_status"] = get_task_status_display
    app.jinja_env.filters["task_priority"] = get_task_priority_display
    app.jinja_env.filters["project_status"] = get_project_status_display
    app.jinja_env.filters["invoice_status"] = get_invoice_status_display
    app.jinja_env.filters["payment_status"] = get_payment_status_display
    app.jinja_env.filters["payment_method"] = get_payment_method_display
    app.jinja_env.filters["notification_type"] = get_notification_type_display
    app.jinja_env.filters["expense_status"] = get_expense_status_display
    app.jinja_env.filters["expense_category"] = get_expense_category_display
    app.jinja_env.filters["mileage_status"] = get_mileage_status_display
    app.jinja_env.filters["per_diem_status"] = get_per_diem_status_display
    app.jinja_env.filters["job_status"] = get_job_status_display
    app.jinja_env.filters["goal_status"] = get_goal_status_display
    app.jinja_env.filters["alert_type"] = get_alert_type_display
    app.jinja_env.filters["alert_level"] = get_alert_level_display
    app.jinja_env.filters["client_status"] = get_client_status_display
    app.jinja_env.filters["deal_stage"] = get_deal_stage_display
    app.jinja_env.filters["deal_status"] = get_deal_status_display
    app.jinja_env.filters["lead_status"] = get_lead_status_display
    app.jinja_env.filters["crm_activity_type"] = get_crm_activity_type_display
    app.jinja_env.filters["audit_action"] = get_audit_action_display
    app.jinja_env.filters["status_badge"] = get_status_badge_class
    app.jinja_env.filters["priority_badge"] = get_priority_badge_class
