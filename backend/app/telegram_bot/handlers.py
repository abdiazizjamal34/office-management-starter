
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    WebAppInfo,
    Update,
)

from telegram.ext import ContextTypes
from decimal import Decimal, InvalidOperation
from .api_client import PlatformAPI

logger = logging.getLogger(__name__)

BTN_PROFILE = "My Profile"
BTN_SERVICES = "Services"
BTN_CUSTOMERS = "Customers"
BTN_REQUESTS = "Service Requests"
BTN_TICKETS = "🎫 Ticket Requests"
BTN_STAFF = "Staff Management"
BTN_CREATE_STAFF = "Create Staff"
BTN_LIST_STAFF = "List Staff"
BTN_HEALTH = "System Health"
BTN_HELP = "Help"
BTN_BACK = "Main Menu"
BTN_SEARCH_CUSTOMERS = "Search Customers"
BTN_ADD_CUSTOMER = "Add Customer"
BTN_LIST_REQUESTS = "List Requests"
BTN_CREATE_REQUEST = "Create Request"
BTN_UPDATE_REQUEST = "Update Request Status"
BTN_VIEW_PROGRESS = "View Progress"
BTN_RECORD_PAYMENT = "Record Payment"
BTN_TICKET_DETAILS = "Record Ticket Details"
BTN_VIEW_SERVICES = "View Services"
BTN_ADD_SERVICE = "Add Service"
BTN_EDIT_SERVICE = "Edit Service"
# Service editing buttons
BTN_EDIT_NAME = "Edit Name"
BTN_EDIT_DESCRIPTION = "Edit Description"
BTN_EDIT_PRICE = "Edit Base Price"
BTN_EDIT_DAYS = "Edit Estimated Days"

# Ticket editing buttons
BTN_TICKET_EDIT_FROM_CITY = "Edit Departure City"
BTN_TICKET_EDIT_TO_CITY = "Edit Destination City"
BTN_TICKET_EDIT_BUY_PRICE = "Edit Buy Price"
BTN_TICKET_EDIT_SELL_PRICE = "Edit Sell Price"
BTN_TICKET_EDIT_NOTES = "Edit Notes"
BTN_TICKET_EDIT_TRAVEL_DATE = "Edit Travel Date"
BTN_TICKET_EDIT_AIRLINE_PNR = "Edit Airline PNR"
BTN_TICKET_EDIT_TICKET_NUMBER = "Edit Ticket Number"
BTN_CONFIRM_EDIT = "Confirm"
BTN_CANCEL_EDIT = "Cancel"

# Ticket Request buttons
BTN_LIST_TICKETS = "List Tickets"
BTN_CREATE_TICKET = "Create Ticket"
BTN_VIEW_TICKET = "View Ticket"
BTN_EDIT_TICKET = "Edit Ticket"
BTN_TICKET_STATUS = "Update Status"
BTN_TICKET_PAYMENT = "Record Payment"
BTN_TICKET_FINANCIAL = "Financial Summary"

REQUEST_STATUS_TRANSITIONS = {
    "registered": {"in_progress", "cancelled"},
    "in_progress": {"ready", "cancelled"},
    "ready": {"in_progress", "completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}

def get_api(context: ContextTypes.DEFAULT_TYPE) -> PlatformAPI:
    return context.application.bot_data["platform_api"]


def get_telegram_id(update: Update) -> int | None:
    user = update.effective_user
    return user.id if user else None


def main_keyboard(permissions: list[str]) -> ReplyKeyboardMarkup:
    rows = [[BTN_PROFILE, BTN_SERVICES]]

    if "customers.read" in permissions or "customers.manage" in permissions:
        rows.append([BTN_CUSTOMERS])

    if "requests.read" in permissions or "requests.manage" in permissions:
        rows.append([BTN_REQUESTS])

    if "ticket_requests.read" in permissions or "ticket_requests.manage" in permissions:
        rows.append([BTN_TICKETS])

    if "users.read" in permissions or "users.manage" in permissions:
        rows.append([BTN_STAFF])

    rows.append([BTN_HEALTH, BTN_HELP])

    return ReplyKeyboardMarkup(
        rows,
        resize_keyboard=True,
        is_persistent=True,
    )


def submenu_keyboard(rows: list[list[str]]) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        rows + [[BTN_BACK]],
        resize_keyboard=True,
        is_persistent=True,
    )


def navigation_keyboard() -> ReplyKeyboardMarkup:
    """Keep a visible way back to the main menu while a user enters data."""
    return ReplyKeyboardMarkup(
        [[BTN_BACK]],
        resize_keyboard=True,
        is_persistent=True,
    )


async def load_context(update: Update, context: ContextTypes.DEFAULT_TYPE):
    telegram_id = get_telegram_id(update)
    if not telegram_id:
        return None

    api = get_api(context)
    try:
        profile = await api.get_bot_context(telegram_id)
        context.user_data["bot_context"] = profile
        return profile
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            await update.effective_message.reply_text(
                "Your Telegram account is not linked to an active platform account.\n\n"
                "Use /link CODE to link your account."
            )
        elif exc.response.status_code == 401:
            await update.effective_message.reply_text(
                "Bot authentication failed. Contact the platform administrator."
            )
        else:
            await update.effective_message.reply_text(
                "Unable to load your account permissions. Please try again."
            )
        logger.warning("Bot context request failed: HTTP %s", exc.response.status_code)
        return None
    except Exception:
        logger.exception("Unable to load Telegram user context")
        await update.effective_message.reply_text(
            "Unable to connect to the platform. Please try again later."
        )
        return None


async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    profile = await load_context(update, context)
    if not profile:
        return

    context.user_data.pop("flow", None)
    context.user_data.pop("staff_draft", None)
    context.user_data.pop("staff_departments", None)
    context.user_data.pop("staff_edit_user_id", None)
    permissions = profile.get("permissions", [])

    await update.effective_message.reply_text(
        f"Welcome to Office Management, {profile.get('full_name', 'User')}.\n\n"
        "Choose an operation from the menu below.",
        reply_markup=main_keyboard(permissions),
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    first_name = user.first_name if user else "there"

    if context.args and context.args[0].startswith("invite_"):
        if not user or not update.effective_message:
            return
        token = context.args[0][7:].upper()
        if len(token) != 32 or not all(c in "0123456789ABCDEF" for c in token):
            await update.effective_message.reply_text(
                "This staff invitation link is invalid. Ask your administrator for a new one."
            )
            return
        base_url = context.application.bot_data.get("telegram_mini_app_url", "")
        if not base_url.startswith("https://"):
            await update.effective_message.reply_text(
                "Secure account setup is not available yet. Please contact your administrator."
            )
            return
        try:
            claim = await get_api(context).claim_staff_invitation(
                token,
                user.id,
                user.username,
            )
            separator = "&" if "?" in base_url else "?"
            setup_url = f"{base_url}{separator}invite={token}"
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "Complete profile securely",
                    web_app=WebAppInfo(url=setup_url),
                )
            ]])
            await update.effective_message.reply_text(
                f"Welcome, {claim.get('full_name', first_name)}.\n\n"
                "Your Telegram account is linked. Finish setting your password and activate your staff account below.",
                reply_markup=keyboard,
            )
        except httpx.HTTPStatusError as exc:
            logger.warning("Staff invitation claim failed: HTTP %s", exc.response.status_code)
            try:
                api_detail = exc.response.json().get("detail")
            except Exception:
                api_detail = None
            if isinstance(api_detail, str) and api_detail:
                explanation = api_detail
            else:
                explanation = "The invitation could not be verified."
            await update.effective_message.reply_text(
                f"Staff invitation could not be claimed: {explanation}\n\n"
                "Ask the administrator to verify the Telegram username used for this invitation and its status."
            )
        except Exception:
            logger.exception("Unable to claim staff invitation")
            await update.effective_message.reply_text(
                "Unable to connect to the platform. Please try again later."
            )
        return

    await update.effective_message.reply_text(
        f"Hello, {first_name}!\n\n"
        "Welcome to the Office Management Platform."
    )
    await show_main_menu(update, context)


async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await show_main_menu(update, context)


async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    await update.effective_message.reply_text(
        "OFFICE MANAGEMENT BOT\n\n"
        "/start - Open the main menu\n"
        "/menu - Show the main menu\n"
        "/help - Show this help\n"
        "/health - Check API availability\n"
        "/link CODE - Link your Telegram account\n"
        "/me - View your profile\n\n"
        "Use the keyboard menu to manage services, customers, "
        "and service requests."
    )


async def health_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    try:
        result = await get_api(context).health()
        await update.effective_message.reply_text(
            f"Platform API is reachable.\nStatus: {result.get('status', 'available')}"
        )
    except Exception:
        logger.exception("Telegram health check failed")
        await update.effective_message.reply_text(
            "Platform API is unavailable. Check that FastAPI is running."
        )


async def link_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    message = update.effective_message
    telegram_user = update.effective_user

    if not message or not telegram_user:
        return

    if len(context.args) != 1:
        await message.reply_text(
            "Please provide your linking code.\n\n"
            "Example:\n/link YOUR_32_CHARACTER_CODE"
        )
        return

    code = context.args[0].strip().upper()

    if len(code) != 32 or not all(c in "0123456789ABCDEF" for c in code):
        await message.reply_text("Invalid code format. Generate a new linking code.")
        return

    try:
        await get_api(context).verify_telegram_link(
            code=code,
            telegram_id=telegram_user.id,
            telegram_username=telegram_user.username,
        )
        await message.reply_text(
            "Your Telegram account has been linked successfully."
        )
        await show_main_menu(update, context)

    except httpx.HTTPStatusError as exc:
        messages = {
            400: "The linking code is invalid, expired, or already used.",
            401: "Bot authentication failed. Contact the administrator.",
            403: "Your platform account is inactive.",
            409: "This Telegram account or platform account is already linked.",
        }
        await message.reply_text(
            messages.get(exc.response.status_code, "Unable to complete account linking.")
        )
        logger.warning("Telegram link failed: HTTP %s", exc.response.status_code)

    except Exception:
        logger.exception("Telegram account linking failed")
        await message.reply_text("Unable to connect to the platform.")


async def me_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    profile = await load_context(update, context)
    if not profile:
        return

    await update.effective_message.reply_text(
        "YOUR PLATFORM PROFILE\n\n"
        f"Name: {profile.get('full_name', 'Not available')}\n"
        f"Email: {profile.get('email') or 'Not available'}\n"
        f"Roles: {', '.join(profile.get('roles', [])) or 'Not assigned'}\n"
        f"Organization: {profile.get('organization_name', 'Not available')}\n"
        f"User ID: {profile.get('id')}"
    )


def has_permission(profile: dict, permission: str) -> bool:
    return permission in profile.get("permissions", [])


def format_request_datetime(value) -> str:
    if not value:
        return "Not available"

    try:
        if isinstance(value, datetime):
            parsed = value
        else:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))

        nairobi = timezone(timedelta(hours=3), name="EAT")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=nairobi)
        return parsed.astimezone(nairobi).strftime("%d-%b-%Y %H:%M EAT")
    except (TypeError, ValueError):
        return str(value)

async def show_service_catalogue(
    message,
    api: PlatformAPI,
    telegram_id: int,
) -> None:
    services = await api.get_services(telegram_id)

    if not services:
        await message.reply_text("No active services are currently available.")
        return

    # Group by category
    categories = {
        "visa": [],
        "ticketing": [],
        "facilitation": [],
    }
    for svc in services:
        cat = svc.get("category", "facilitation")
        if cat in categories:
            categories[cat].append(svc)

    category_labels = {
        "visa": "🛂 VISA SERVICES",
        "ticketing": "✈️ TICKETING SERVICES",
        "facilitation": "📋 FACILITATION SERVICES",
    }

    for cat, cat_services in categories.items():
        if not cat_services:
            continue

        await message.reply_text(
            f"{category_labels[cat]}\n"
            f"{'─' * 30}"
        )

        for service in cat_services[:15]:
            service_id = service.get("id")
            name = service.get("name", "Unnamed service")
            description = service.get("description") or "No description available."
            days = service.get("estimated_days")
            category = service.get("category", "facilitation")

            estimated_time = (
                f"{days} days" if days is not None else "To be confirmed"
            )

            # Build price display based on category
            if category == "ticketing":
                buy_price = service.get("buy_price")
                sell_price = service.get("sell_price")
                commission = None
                if buy_price is not None and sell_price is not None:
                    commission = Decimal(str(sell_price)) - Decimal(str(buy_price))
                price_text = (
                    f"Buy: {buy_price} ETB\n"
                    f"Sell: {sell_price} ETB\n"
                    f"Commission: {commission} ETB"
                )
            else:
                base_price = service.get("base_price", service.get("price", 0))
                price_text = f"Price: {base_price} ETB"

            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "View Details",
                    callback_data=f"svc:view:{service_id}",
                )
            ]])

            await message.reply_text(
                f"**{name}**\n\n"
                f"{price_text}\n"
                f"Estimated time: {estimated_time}\n\n"
                f"{description}",
                reply_markup=keyboard,
                parse_mode="Markdown",
            )


async def show_service_requests(message, api: PlatformAPI, telegram_id: int) -> None:
    requests = await api.get_service_requests(telegram_id)

    if not requests:
        await message.reply_text("No service requests found.")
        return

    await message.reply_text("LATEST SERVICE REQUESTS")

    # Keep each request readable and give every item its own details button.
    for req in requests[:20]:
        customer_name = req.get("customer_name_snapshot") or "Unknown customer"
        customer_id = req.get("customer_id") or "Not available"
        service_name = req.get("service_name_snapshot") or "Unknown service"
        phone = req.get("customer_phone_snapshot") or req.get("tracking_id") or "Not available"
        price = req.get("price_snapshot", "Not available")
        currency = req.get("currency") or "ETB"
        request_id = req.get("id")

        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "View details",
                callback_data=f"svc:reqinfo:{request_id}",
            )
        ]])

        await message.reply_text(
            f"SERVICE REQUEST #{request_id}\n\n"
            f"Customer: {customer_name}\n"
            f"Customer ID: {customer_id}\n"
            f"Phone: {phone}\n"
            f"Service: {service_name}\n"
            f"Status: {req.get('status', 'unknown')}\n"
            f"Price: {price} {currency}",
            reply_markup=keyboard,
        )


# ============================================================
# TICKET REQUEST HELPER FUNCTIONS
# ============================================================

async def show_ticket_requests(message, api: PlatformAPI, telegram_id: int) -> None:
    tickets = await api.get_ticket_requests(telegram_id)

    if not tickets:
        await message.reply_text("No ticket requests found.")
        return

    await message.reply_text("LATEST TICKET REQUESTS")

    for ticket in tickets[:20]:
        customer_name = ticket.get("customer_name_snapshot") or "Unknown customer"
        customer_id = ticket.get("customer_id") or "Not available"
        from_city = ticket.get("from_city") or "N/A"
        to_city = ticket.get("to_city") or "N/A"
        sell_price = ticket.get("sell_price", "Not available")
        buy_price = ticket.get("buy_price", "Not available")
        commission = ticket.get("commission", "Not available")
        currency = ticket.get("currency") or "ETB"
        ticket_id = ticket.get("id")
        status = ticket.get("status", "unknown")

        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "View details",
                callback_data=f"ticket:view:{ticket_id}",
            )
        ]])

        await message.reply_text(
            f"TICKET REQUEST #{ticket_id}\n\n"
            f"Customer: {customer_name}\n"
            f"Customer ID: {customer_id}\n"
            f"Route: {from_city} → {to_city}\n"
            f"Status: {status}\n"
            f"Buy: {buy_price} {currency}\n"
            f"Sell: {sell_price} {currency}\n"
            f"Commission: {commission} {currency}",
            reply_markup=keyboard,
        )


async def show_ticket_request_details(
    message,
    api: PlatformAPI,
    telegram_id: int,
    ticket_id: int,
) -> None:
    ticket = await api.get_ticket_request(telegram_id, ticket_id)

    customer_name = ticket.get("customer_name_snapshot") or "Unknown customer"
    customer_id = ticket.get("customer_id") or "Not available"
    customer_phone = ticket.get("customer_phone_snapshot") or "Not available"
    from_city = ticket.get("from_city") or "N/A"
    to_city = ticket.get("to_city") or "N/A"
    travel_date = ticket.get("travel_date")
    buy_price = ticket.get("buy_price")
    sell_price = ticket.get("sell_price")
    commission = ticket.get("commission")
    currency = ticket.get("currency") or "ETB"
    status = ticket.get("status", "unknown")
    notes = ticket.get("notes") or "No notes"
    airline_pnr = ticket.get("airline_pnr") or "Not set"
    ticket_number = ticket.get("ticket_number") or "Not set"
    tracking_id = ticket.get("tracking_id") or "N/A"
    created_at = format_request_datetime(ticket.get("created_at"))
    updated_at = format_request_datetime(ticket.get("updated_at"))

    travel_date_str = "Not specified"
    if travel_date:
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(travel_date.replace("Z", "+00:00"))
            travel_date_str = dt.strftime("%Y-%m-%d %H:%M")
        except Exception:
            travel_date_str = travel_date

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("Edit Ticket", callback_data=f"ticket:edit:{ticket_id}")],
        [InlineKeyboardButton("Update Status", callback_data=f"ticket:status:{ticket_id}")],
        [InlineKeyboardButton("Record Payment", callback_data=f"ticket:pay:{ticket_id}")],
        [InlineKeyboardButton("Financial Summary", callback_data=f"ticket:financial:{ticket_id}")],
    ])

    await message.reply_text(
        f"TICKET REQUEST #{ticket_id}\n\n"
        f"Tracking ID: {tracking_id}\n"
        f"Customer: {customer_name}\n"
        f"Customer ID: {customer_id}\n"
        f"Phone: {customer_phone}\n"
        f"Route: {from_city} → {to_city}\n"
        f"Travel Date: {travel_date_str}\n"
        f"Status: {status}\n"
        f"Buy Price: {buy_price} {currency}\n"
        f"Sell Price: {sell_price} {currency}\n"
        f"Commission: {commission} {currency}\n"
        f"Airline PNR: {airline_pnr}\n"
        f"Ticket Number: {ticket_number}\n"
        f"Notes: {notes}\n"
        f"Created: {created_at}\n"
        f"Updated: {updated_at}",
        reply_markup=keyboard,
    )


async def show_service_request_details(
    message,
    api: PlatformAPI,
    telegram_id: int,
    request_id: int,
) -> None:
    result = await api.get_service_request(telegram_id, request_id)
    req = result.get("request", {})
    history = result.get("history", [])

    history_lines = []
    for item in history:
        previous = item.get("previous_status") or "created"
        changed = item.get("new_status", "unknown")
        timestamp = format_request_datetime(item.get("created_at"))
        changed_by = item.get("changed_by_name") or "System"
        note = item.get("note") or ""
        line = f"- {previous} -> {changed}"
        if timestamp != "Not available":
            line += f" ({timestamp})"
        line += f" by {changed_by}"
        if note:
            line += f"\n  Note: {note}"
        history_lines.append(line)

    customer_name = req.get("customer_name_snapshot") or "Unknown customer"
    customer_id = req.get("customer_id") or "Not available"
    service_name = req.get("service_name_snapshot") or "Unknown service"
    phone = req.get("customer_phone_snapshot") or req.get("tracking_id") or "Not available"
    quoted_price = req.get("quoted_price", req.get("price_snapshot", "Not available"))
    currency = req.get("currency") or "ETB"
    assigned_to = req.get("assignee_name") or "Unassigned"
    status = req.get("status", "unknown")
    service_category = req.get("service_category", "facilitation")

    # Ticketing fields
    ticket_number = req.get("ticket_number")
    from_city = req.get("from_city")
    to_city = req.get("to_city")
    buy_price = req.get("buy_price")
    sell_price = req.get("sell_price")
    invoice_ref = req.get("invoice_ref")
    commission = req.get("commission")

    # Financials
    total_paid = req.get("total_paid", 0)
    balance_due = req.get("balance_due", 0)

    profile = await api.get_bot_context(telegram_id)
    action_buttons = [
        InlineKeyboardButton("Back to Requests", callback_data="svc:reqs")
    ]
    if has_permission(profile, "requests.manage"):
        action_buttons.append(
            InlineKeyboardButton(
                "Update Status",
                callback_data=f"svc:requpdate:{req.get('id', request_id)}",
            )
        )
    # Add ticketing button for ticketing services
    if service_category == "ticketing" and has_permission(profile, "requests.manage_ticketing"):
        if not ticket_number:
            action_buttons.append(
                InlineKeyboardButton(
                    "Record Ticket Details",
                    callback_data=f"svc:ticketdetails:{request_id}",
                )
            )
    # Payment button
    if has_permission(profile, "requests.manage_payments"):
        action_buttons.append(
            InlineKeyboardButton(
                "Record Payment",
                callback_data=f"svc:payment:{request_id}",
            )
        )
    # Progress button
    if has_permission(profile, "requests.read"):
        action_buttons.append(
            InlineKeyboardButton(
                "View Progress",
                callback_data=f"svc:progress:{request_id}",
            )
        )

    keyboard = InlineKeyboardMarkup([action_buttons])

    # Build details text
    lines = [
        f"SERVICE REQUEST DETAILS #{req.get('id', request_id)}\n",
        f"Customer: {customer_name}",
        f"Customer ID: {customer_id}",
        f"Phone: {phone}",
        f"Service: {service_name}",
        f"Category: {service_category.title()}",
        f"Status: {status}",
        f"Quoted Price: {quoted_price} {currency}",
    ]

    if service_category == "ticketing":
        lines.append(f"Route: {from_city or 'N/A'} → {to_city or 'N/A'}")
        if ticket_number:
            lines.append(f"Ticket #: {ticket_number}")
            lines.append(f"Invoice Ref: {invoice_ref or 'N/A'}")
            lines.append(f"Buy Price: {buy_price} ETB")
            lines.append(f"Sell Price: {sell_price} ETB")
            if commission is not None:
                lines.append(f"Commission: {commission} ETB")
        else:
            lines.append("Ticket details: Not recorded yet")

    lines.extend([
        f"Total Paid: {total_paid} ETB",
        f"Balance Due: {balance_due} ETB",
        f"Assigned to: {assigned_to}",
        f"Created: {format_request_datetime(req.get('created_at'))}",
        f"Notes: {req.get('notes') or 'None'}\n",
        "STATUS HISTORY",
        ("\n".join(history_lines) if history_lines else "No status history."),
    ])

    await message.reply_text(
        "\n".join(lines),
        reply_markup=keyboard,
    )



async def show_staff_directory(
    message,
    api: PlatformAPI,
    telegram_id: int,
    can_manage: bool = False,
) -> None:
    staff = await api.get_staff(telegram_id)
    if not staff:
        await message.reply_text("No staff accounts found.")
        return

    await message.reply_text("STAFF ACCOUNTS")
    for item in staff:
        state = "Active" if item.get("is_active") else "Pending profile setup"
        roles = ", ".join(item.get("roles") or []) or "No role"
        keyboard = None
        if can_manage and item.get("invitation_editable"):
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "Edit Telegram username",
                    callback_data=f"staff:username:{item.get('id')}",
                )
            ]])
        await message.reply_text(
            f"{item.get('full_name')}\n"
            f"Email: {item.get('email') or 'Not set'}\n"
            f"Employee number: {item.get('employee_number') or 'Not set'}\n"
            f"Department: {item.get('department_name') or 'Not assigned'}\n"
            f"Role: {roles}\n"
            f"Account: {state}\n"
            f"Expected Telegram username: {item.get('expected_telegram_username') or 'Not set'}",
            reply_markup=keyboard,
        )


async def staff_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    await query.answer()

    try:
        parts = query.data.split(":")
        if len(parts) != 3 or parts[1] != "username":
            return
        staff_user_id = int(parts[2])
        api = get_api(context)
        profile = await api.get_bot_context(query.from_user.id)
        if not has_permission(profile, "users.manage"):
            await query.message.reply_text("You do not have permission to edit staff accounts.")
            return

        staff = await api.get_staff(query.from_user.id)
        item = next((record for record in staff if record.get("id") == staff_user_id), None)
        if not item or not item.get("invitation_editable"):
            await query.message.reply_text("Only pending staff accounts can have their invitation username edited.")
            return

        context.user_data["staff_edit_user_id"] = staff_user_id
        context.user_data["flow"] = "staff_edit_telegram_username"
        current = item.get("expected_telegram_username")
        current_text = f"@{current}" if current else "Not set"
        await query.message.reply_text(
            f"EDIT TELEGRAM USERNAME\n\n"
            f"Staff member: {item.get('full_name')}\n"
            f"Current username: {current_text}\n\n"
            "Enter the correct Telegram username, with or without @.",
            reply_markup=navigation_keyboard(),
        )
    except ValueError:
        await query.message.reply_text("Invalid staff account selection.")
    except httpx.HTTPStatusError as exc:
        logger.warning("Staff username edit flow failed: HTTP %s", exc.response.status_code)
        try:
            detail = exc.response.json().get("detail")
        except Exception:
            detail = None
        await query.message.reply_text(
            detail if isinstance(detail, str) else
            "Unable to edit this staff invitation. Check the account status and your permissions."
        )
    except Exception:
        logger.exception("Staff username edit flow failed")
        await query.message.reply_text("Unable to edit this staff invitation. Please try again.")


async def handle_text(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    message = update.effective_message
    if not message or not message.text:
        return

    text = message.text.strip()
    telegram_id = get_telegram_id(update)

    if not telegram_id:
        return

    if text == BTN_BACK:
        await show_main_menu(update, context)
        return

    # Continue an active multi-step operation.
    flow = context.user_data.get("flow")
    if flow:
        await continue_flow(update, context, flow)
        return

    if text == BTN_HELP:
        await help_command(update, context)
        return

    if text == BTN_HEALTH:
        await health_command(update, context)
        return

    profile = await load_context(update, context)
    if not profile:
        return

    api = get_api(context)

    if text == BTN_PROFILE:
        await me_command(update, context)
        return

    if text == BTN_STAFF:
        rows = []
        if has_permission(profile, "users.read"):
            rows.append([BTN_LIST_STAFF])
        if has_permission(profile, "users.manage"):
            rows.append([BTN_CREATE_STAFF])
        await message.reply_text(
            "Choose a staff-management operation.",
            reply_markup=submenu_keyboard(rows),
        )
        return

    if text == BTN_LIST_STAFF:
        if not has_permission(profile, "users.read"):
            await message.reply_text("You do not have permission to view staff accounts.")
            return
        try:
            await show_staff_directory(
                message,
                api,
                telegram_id,
                can_manage=has_permission(profile, "users.manage"),
            )
        except httpx.HTTPStatusError as exc:
            logger.warning("Staff list API failed: HTTP %s", exc.response.status_code)
            if exc.response.status_code == 403:
                detail = "Your account does not have permission to view staff accounts."
            elif exc.response.status_code == 401:
                detail = "The bot could not authenticate with the platform API."
            elif exc.response.status_code == 404:
                detail = "Your Telegram account is not linked to an active platform account."
            else:
                detail = "The platform API could not retrieve staff accounts. Check the API logs and database migrations."
            await message.reply_text(detail)
        except httpx.HTTPError:
            logger.exception("Staff list API connection failed")
            await message.reply_text("The platform API is unreachable. Check the bot's PLATFORM_API_URL and API server.")
        except Exception:
            logger.exception("Unable to list staff accounts")
            await message.reply_text("Unable to retrieve staff accounts. Check the bot logs for details.")
        return

    if text == BTN_CREATE_STAFF:
        if not has_permission(profile, "users.manage"):
            await message.reply_text("You do not have permission to create staff accounts.")
            return
        if not context.application.bot_data.get("telegram_mini_app_url", "").startswith("https://"):
            await message.reply_text(
                "Staff onboarding is not configured yet. Set TELEGRAM_MINI_APP_URL to the public HTTPS setup page first."
            )
            return
        context.user_data["staff_draft"] = {}
        context.user_data["flow"] = "staff_full_name"
        await message.reply_text(
            "CREATE STAFF ACCOUNT\n\nEnter the staff member's full name.",
            reply_markup=navigation_keyboard(),
        )
        return

    
    if text == BTN_SERVICES:
        if not (
            has_permission(profile, "services.read")
            or has_permission(profile, "services.manage")
        ):
            await message.reply_text("You do not have permission to manage services.")
            return

        rows = []

        if has_permission(profile, "services.read"):
            rows.append([BTN_VIEW_SERVICES])

        if has_permission(profile, "services.manage"):
            rows.append([BTN_ADD_SERVICE])
            rows.append([BTN_EDIT_SERVICE])

        await message.reply_text(
            "Choose a service operation.",
            reply_markup=submenu_keyboard(rows),
        )
        return

    if text == BTN_VIEW_SERVICES:
        if not has_permission(profile, "services.read"):
            await message.reply_text(
                "You do not have permission to view services."
            )
            return

        try:
            await show_service_catalogue(message, api, telegram_id)

        except Exception:
            logger.exception("Unable to display service catalogue")
            await message.reply_text("Unable to retrieve services.")

        return

    if text == BTN_ADD_SERVICE:
        if not has_permission(profile, "services.manage"):
            await message.reply_text("You do not have permission to create services.")
            return

        context.user_data["flow"] = "service_name"

        await message.reply_text(
            "ADD NEW SERVICE\n\n"
            "Enter the service name (2–150 characters).",
            reply_markup=navigation_keyboard(),
        )
        return
    
    if text == BTN_EDIT_SERVICE:
        if not has_permission(profile, "services.manage"):
            await message.reply_text(
                "You do not have permission to edit services."
            )
            return

        try:
            services = await api.get_services(telegram_id)

            if not services:
                await message.reply_text("No active services found to edit.")
                return

            context.user_data["flow"] = "edit_service_id"

            lines = ["SELECT A SERVICE TO EDIT\n"]

            for service in services[:30]:
                base_price = service.get("base_price", service.get("price", 0))
                lines.append(
                    f"ID: {service.get('id')}\n"
                    f"Name: {service.get('name')}\n"
                    f"Base Price: {base_price} "
                    f"{service.get('currency', 'ETB')}"
                )

            lines.append("\nEnter the service ID.")

            await message.reply_text(
                "\n\n".join(lines),
                reply_markup=navigation_keyboard(),
            )

        except Exception:
            logger.exception("Unable to load services for editing")
            await message.reply_text("Unable to retrieve services.")

        return


    if text == BTN_CUSTOMERS:
        if not (
            has_permission(profile, "customers.read")
            or has_permission(profile, "customers.manage")
        ):
            await message.reply_text("You do not have permission to manage customers.")
            return
        await message.reply_text(
            "Choose a customer operation.",
            reply_markup=submenu_keyboard([
                [BTN_SEARCH_CUSTOMERS],
                [BTN_ADD_CUSTOMER],
            ]),
        )
        return

    if text == BTN_SEARCH_CUSTOMERS:
        if not has_permission(profile, "customers.read"):
            await message.reply_text("You do not have permission to view customers.")
            return
        context.user_data["flow"] = "customer_search"
        await message.reply_text(
            "Send a customer name or phone number to search.",
            reply_markup=navigation_keyboard(),
        )
        return

    if text == BTN_ADD_CUSTOMER:
        if not has_permission(profile, "customers.manage"):
            await message.reply_text("You do not have permission to add customers.")
            return
        context.user_data["flow"] = "customer_name"
        await message.reply_text(
            "Enter the customer's full name.",
            reply_markup=navigation_keyboard(),
        )
        return

    if text == BTN_REQUESTS:
        if not (
            has_permission(profile, "requests.read")
            or has_permission(profile, "requests.manage")
        ):
            await message.reply_text("You do not have permission to view requests.")
            return
        rows = [
            [BTN_LIST_REQUESTS],
            [BTN_CREATE_REQUEST],
            [BTN_UPDATE_REQUEST],
        ]
        if has_permission(profile, "requests.read"):
            rows.append([BTN_VIEW_PROGRESS])
        if has_permission(profile, "requests.manage_payments"):
            rows.append([BTN_RECORD_PAYMENT])
        await message.reply_text(
            "Choose a service-request operation.",
            reply_markup=submenu_keyboard(rows),
        )
        return

    if text == BTN_TICKETS:
        if not (
            has_permission(profile, "ticket_requests.read")
            or has_permission(profile, "ticket_requests.manage")
        ):
            await message.reply_text("You do not have permission to view ticket requests.")
            return
        rows = [
            [BTN_LIST_TICKETS],
            [BTN_CREATE_TICKET],
        ]
        if has_permission(profile, "ticket_requests.read"):
            rows.append([BTN_TICKET_FINANCIAL])
        await message.reply_text(
            "Choose a ticket request operation.",
            reply_markup=submenu_keyboard(rows),
        )
        return

    if text == BTN_LIST_TICKETS:
        if not has_permission(profile, "ticket_requests.read"):
            await message.reply_text("You do not have permission to view ticket requests.")
            return
        try:
            await show_ticket_requests(message, api, telegram_id)
        except Exception:
            logger.exception("Unable to list ticket requests")
            await message.reply_text("Unable to retrieve ticket requests.")
        return

    if text == BTN_CREATE_TICKET:
        if not has_permission(profile, "ticket_requests.manage"):
            await message.reply_text("You do not have permission to create ticket requests.")
            return
        # First, select a customer
        try:
            customers = await api.get_customers(telegram_id, limit=20)
            if not customers:
                await message.reply_text(
                    "No customers found. Please create a customer first.",
                    reply_markup=navigation_keyboard(),
                )
                return
            
            keyboard_rows = []
            for customer in customers[:15]:
                customer_id = customer.get("id")
                customer_name = customer.get("full_name", "Unnamed")
                customer_phone = customer.get("phone", "")
                
                keyboard_rows.append([
                    InlineKeyboardButton(
                        f"{customer_name} ({customer_phone})",
                        callback_data=f"ticket:customer:{customer_id}",
                    )
                ])
            
            keyboard_rows.append([
                InlineKeyboardButton(
                    "Search Customer",
                    callback_data="ticket:search",
                )
            ])
            
            if has_permission(profile, "customers.manage"):
                keyboard_rows.append([
                    InlineKeyboardButton(
                        "Create New Customer",
                        callback_data="ticket:create",
                    )
                ])
            
            await message.reply_text(
                "CREATE TICKET REQUEST\n\n"
                "Select the customer who needs this ticket, "
                "or search/create a customer.",
                reply_markup=InlineKeyboardMarkup(keyboard_rows),
            )
        except Exception:
            logger.exception("Unable to load customers for ticket creation")
            await message.reply_text("Unable to load customers.")
        return

    if text == BTN_TICKET_FINANCIAL:
        if not has_permission(profile, "ticket_requests.read"):
            await message.reply_text("You do not have permission to view financial summary.")
            return
        await message.reply_text(
            "Enter the ticket request ID to view financial summary.",
            reply_markup=navigation_keyboard(),
        )
        context.user_data["flow"] = "ticket_financial_lookup"
        return

    if text == BTN_LIST_REQUESTS:
        if not has_permission(profile, "requests.read"):
            await message.reply_text("You do not have permission to view requests.")
            return
        try:
            await show_service_requests(message, api, telegram_id)
        except Exception:
            logger.exception("Unable to list service requests")
            await message.reply_text("Unable to retrieve service requests.")
        return

    if text == BTN_CREATE_REQUEST:
        if not has_permission(profile, "requests.manage"):
            await message.reply_text("You do not have permission to create requests.")
            return
        if not has_permission(profile, "services.read"):
            await message.reply_text("You need service-list access to create a request from the menu.")
            return
        await show_service_catalogue(message, api, telegram_id)
        return

    if text == BTN_UPDATE_REQUEST:
        if not has_permission(profile, "requests.manage"):
            await message.reply_text("You do not have permission to update requests.")
            return
        context.user_data["flow"] = "request_update_id"
        await message.reply_text(
            "Enter the service request ID you want to update.",
            reply_markup=navigation_keyboard(),
        )
        return

    if text == BTN_VIEW_PROGRESS:
        if not has_permission(profile, "requests.read"):
            await message.reply_text("You do not have permission to view progress.")
            return
        context.user_data["flow"] = "progress_request_id"
        await message.reply_text(
            "Enter the service request ID to view progress:",
            reply_markup=navigation_keyboard(),
        )
        return

    if text == BTN_RECORD_PAYMENT:
        if not has_permission(profile, "requests.manage_payments"):
            await message.reply_text("You do not have permission to record payments.")
            return
        context.user_data["flow"] = "payment_request_id"
        await message.reply_text(
            "Enter the service request ID to record payment:",
            reply_markup=navigation_keyboard(),
        )
        return

    await message.reply_text("Please choose an operation using the menu below.")

async def service_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    query = update.callback_query

    if not query or not query.data:
        return

    await query.answer()

    telegram_id = get_telegram_id(update)
    if not telegram_id:
        return

    api = get_api(context)
    parts = query.data.split(":")

    try:
        if parts[1] == "reqs":
            await show_service_requests(query.message, api, telegram_id)
            return

        if parts[1] == "reqinfo":
            request_id = int(parts[2])
            await show_service_request_details(
                query.message,
                api,
                telegram_id,
                request_id,
            )
            return

        if parts[1] == "requpdate":
            request_id = int(parts[2])
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "requests.manage"):
                await query.message.reply_text(
                    "You do not have permission to update service requests."
                )
                return

            details = await api.get_service_request(telegram_id, request_id)
            request = details.get("request", {})
            current_status = request.get("status", "")
            allowed_statuses = REQUEST_STATUS_TRANSITIONS.get(current_status, set())
            if not allowed_statuses:
                await query.message.reply_text(
                    f"Request #{request_id} is already {current_status} and has no available status changes."
                )
                return

            buttons = [
                [InlineKeyboardButton(
                    status.replace("_", " ").title(),
                    callback_data=f"svc:reqset:{request_id}:{status}",
                )]
                for status in sorted(allowed_statuses)
            ]
            buttons.append([InlineKeyboardButton(
                "Back to Details",
                callback_data=f"svc:reqinfo:{request_id}",
            )])
            await query.message.reply_text(
                f"Choose the new status for request #{request_id}:\n"
                f"Current status: {current_status}",
                reply_markup=InlineKeyboardMarkup(buttons),
            )
            return

        if parts[1] == "reqset":
            request_id = int(parts[2])
            new_status = parts[3]
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "requests.manage"):
                await query.message.reply_text(
                    "You do not have permission to update service requests."
                )
                return

            result = await api.update_request_status(
                telegram_id,
                request_id,
                new_status,
            )
            await query.message.reply_text(
                f"Request #{request_id} status changed to "
                f"{result.get('status', new_status)}."
            )
            await show_service_request_details(
                query.message,
                api,
                telegram_id,
                request_id,
            )
            return

        # Return to the service catalogue.
        if parts[1] == "list":
            await show_service_catalogue(
                query.message,
                api,
                telegram_id,
            )
            return

        # Display the selected service details.
        if parts[1] == "view":
            service_id = int(parts[2])
            services = await api.get_services(telegram_id)

            service = next(
                (
                    item for item in services
                    if item.get("id") == service_id
                ),
                None,
            )

            if not service:
                await query.message.reply_text(
                    "This service is no longer available."
                )
                return

            days = service.get("estimated_days")
            estimated_time = (
                f"{days} days" if days is not None else "To be confirmed"
            )
            category = service.get("category", "facilitation")

            # Build price display based on category
            if category == "ticketing":
                buy_price = service.get("buy_price")
                sell_price = service.get("sell_price")
                commission = None
                if buy_price is not None and sell_price is not None:
                    commission = Decimal(str(sell_price)) - Decimal(str(buy_price))
                price_text = (
                    f"Buy Price: {buy_price} ETB\n"
                    f"Sell Price: {sell_price} ETB\n"
                    f"Commission: {commission} ETB"
                )
            else:
                base_price = service.get("base_price", service.get("price", 0))
                price_text = f"Base Price: {base_price} ETB"

            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "Create Service Request",
                        callback_data=f"svc:request:{service_id}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "Back to Services",
                        callback_data="svc:list",
                    )
                ],
            ])

            await query.message.reply_text(
                f"SERVICE DETAILS\n\n"
                f"Service: {service.get('name')}\n"
                f"Category: {category.title()}\n"
                f"{price_text}\n"
                f"Estimated completion: {estimated_time}\n\n"
                f"Description:\n"
                f"{service.get('description') or 'No description available.'}",
                reply_markup=keyboard,
            )
            return

        # Begin a request for the selected service.
        if parts[1] == "request":
            service_id = int(parts[2])

            services = await api.get_services(telegram_id)
            selected_service = next(
                (item for item in services if item.get("id") == service_id),
                None,
            )
            if not selected_service:
                await query.message.reply_text("This service is no longer available.")
                return
            context.user_data["request_service_name"] = selected_service.get("name")
            context.user_data["request_service_category"] = selected_service.get("category", "facilitation")

            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "requests.manage"):
                await query.message.reply_text(
                    "You do not have permission to create service requests."
                )
                return

            context.user_data["request_service_id"] = service_id

            customers = await api.get_customers(
                telegram_id,
                limit=20,
            )

            keyboard_rows = []

            for customer in customers:
                customer_id = customer.get("id")
                customer_name = customer.get("full_name", "Unnamed")
                customer_phone = customer.get("phone", "")

                keyboard_rows.append([
                    InlineKeyboardButton(
                        f"{customer_name} ({customer_phone})",
                        callback_data=(
                            f"svc:customer:{service_id}:{customer_id}"
                        ),
                    )
                ])

            keyboard_rows.append([
                InlineKeyboardButton(
                    "Search Customer",
                    callback_data=f"svc:search:{service_id}",
                )
            ])

            if has_permission(profile, "customers.manage"):
                keyboard_rows.append([
                    InlineKeyboardButton(
                        "Create New Customer",
                        callback_data=f"svc:create:{service_id}",
                    )
                ])

            await query.message.reply_text(
                "CREATE SERVICE REQUEST\n\n"
                "Select the customer who needs this service, "
                "or search/create a customer.",
                reply_markup=InlineKeyboardMarkup(keyboard_rows),
            )
            return

        # Select an existing customer.
        if parts[1] == "customer":
            service_id = int(parts[2])
            customer_id = int(parts[3])

            context.user_data["request_service_id"] = service_id
            if not context.user_data.get("request_service_name"):
                services = await api.get_services(telegram_id)
                selected_service = next(
                    (item for item in services if item.get("id") == service_id),
                    None,
                )
                if selected_service:
                    context.user_data["request_service_name"] = selected_service.get("name")
                    context.user_data["request_service_category"] = selected_service.get("category", "facilitation")
            context.user_data["request_customer_id"] = customer_id
            
            # Ask for quoted price first
            context.user_data["flow"] = "request_quoted_price"
            service_category = context.user_data.get("request_service_category", "facilitation")
            
            await query.message.reply_text(
                "CUSTOMER SELECTED\n\n"
                f"Customer ID: {customer_id}\n"
                f"Service: {context.user_data.get('request_service_name')}\n"
                f"Category: {service_category.title()}\n\n"
                "Enter the quoted price for this request (in ETB):",
                reply_markup=navigation_keyboard(),
            )
            return

        # Search for an existing customer.
        if parts[1] == "search":
            service_id = int(parts[2])

            context.user_data["request_service_id"] = service_id
            context.user_data["flow"] = "request_customer_search"

            await query.message.reply_text(
                "Enter the customer's name or phone number to search.",
                reply_markup=navigation_keyboard(),
            )
            return

        # Start creating a new customer for this request.
        if parts[1] == "create":
            service_id = int(parts[2])

            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "customers.manage"):
                await query.message.reply_text(
                    "You do not have permission to create customers."
                )
                return

            context.user_data["request_service_id"] = service_id
            context.user_data["customer_creation_for_request"] = True
            context.user_data["flow"] = "customer_name"

            await query.message.reply_text(
                "CREATE CUSTOMER FOR SERVICE REQUEST\n\n"
                "Enter the customer's full name.",
                reply_markup=navigation_keyboard(),
            )
            return

                # Confirm and create the service request.
        if parts[1] == "confirm":
            customer_id = context.user_data.get("request_customer_id")
            service_id = context.user_data.get("request_service_id")
            notes = context.user_data.get("request_notes_pending", "")
            quoted_price = context.user_data.get("request_quoted_price")
            from_city = context.user_data.get("request_from_city")
            to_city = context.user_data.get("request_to_city")
            buy_price = context.user_data.get("request_buy_price")
            sell_price = context.user_data.get("request_sell_price")

            if not customer_id or not service_id or not quoted_price:
                await query.message.reply_text(
                    "Your request session has expired. Please start again."
                )
                return

            result = await api.create_service_request(
                telegram_id,
                customer_id,
                service_id,
                quoted_price=quoted_price,
                notes=notes,
                from_city=from_city,
                to_city=to_city,
                buy_price=buy_price,
                sell_price=sell_price,
            )

            for key in (
                "request_customer_id",
                "request_service_id",
                "request_service_name",
                "request_service_category",
                "request_quoted_price",
                "request_from_city",
                "request_to_city",
                "request_buy_price",
                "request_sell_price",
                "request_notes_pending",
                "customer_creation_for_request",
                "new_customer_name",
                "new_customer_phone",
            ):
                context.user_data.pop(key, None)

            await query.message.reply_text(
                "SERVICE REQUEST CREATED SUCCESSFULLY!\n\n"
                f"Request ID: {result.get('id')}\n"
                f"Tracking ID: {result.get('tracking_id')}\n"
                f"Quoted Price: {result.get('quoted_price')} "
                f"{result.get('currency')}\n"
                f"Status: {result.get('status')}"
            )
            return

        # Cancel the pending request.
        if parts[1] == "cancel":
            for key in (
                "request_customer_id",
                "request_service_id",
                "request_service_name",
                "request_service_category",
                "request_quoted_price",
                "request_from_city",
                "request_to_city",
                "request_notes_pending",
                "flow",
            ):
                context.user_data.pop(key, None)

            await query.message.reply_text(
                "Service request cancelled. No request was created."
            )
            return

        # Record ticket details for ticketing service
        if parts[1] == "ticketdetails":
            request_id = int(parts[2])
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "requests.manage_ticketing"):
                await query.message.reply_text(
                    "You do not have permission to record ticket details."
                )
                return

            context.user_data["ticket_request_id"] = request_id
            context.user_data["flow"] = "ticket_number"
            
            await query.message.reply_text(
                "RECORD TICKET DETAILS\n\n"
                "Enter the ticket number:",
                reply_markup=navigation_keyboard(),
            )
            return

        # Record payment for service request
        if parts[1] == "payment":
            request_id = int(parts[2])
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "requests.manage_payments"):
                await query.message.reply_text(
                    "You do not have permission to record payments."
                )
                return

            context.user_data["payment_request_id"] = request_id
            context.user_data["flow"] = "payment_amount"
            
            await query.message.reply_text(
                "RECORD PAYMENT\n\n"
                "Enter the payment amount (in ETB):",
                reply_markup=navigation_keyboard(),
            )
            return

        # View progress timeline
        if parts[1] == "progress":
            request_id = int(parts[2])
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "requests.read"):
                await query.message.reply_text(
                    "You do not have permission to view progress."
                )
                return

            progress = await api.get_service_request_progress(telegram_id, request_id)
            
            # Format timeline for display
            timeline = progress.get("timeline", [])
            financials = progress.get("financials", {})
            
            lines = [
                f"PROGRESS TIMELINE - Request #{request_id}\n",
                f"Service: {progress.get('request', {}).get('service_name_snapshot', 'N/A')}",
                f"Category: {progress.get('service_category', 'N/A').title()}",
                f"Status: {progress.get('request', {}).get('status', 'N/A')}",
                f"Quoted: {financials.get('quoted_price', 0)} ETB",
                f"Paid: {financials.get('total_paid', 0)} ETB",
                f"Due: {financials.get('balance_due', 0)} ETB",
            ]
            
            if financials.get("commission"):
                lines.append(f"Commission: {financials['commission']} ETB")
            
            lines.append("\nTIMELINE:")
            
            for event in timeline[:30]:  # Limit to 30 events
                ts = format_request_datetime(event.get("timestamp"))
                lines.append(f"\n{ts} - {event.get('title', 'Event')}")
                if event.get("type") == "requirement":
                    lines.append(f"  ✓ {event.get('description', '')}")
                elif event.get("type") == "ticketing":
                    lines.append(f"  Ticket: {event.get('ticket_number')}")
                    lines.append(f"  Route: {event.get('from_city')} → {event.get('to_city')}")
                    lines.append(f"  Buy: {event.get('buy_price')} | Sell: {event.get('sell_price')}")
                    if event.get("commission"):
                        lines.append(f"  Commission: {event.get('commission')}")
                elif event.get("type") == "payment":
                    lines.append(f"  {event.get('method', '').title()}: {event.get('amount')} ETB")
                    if event.get("reference"):
                        lines.append(f"  Ref: {event.get('reference')}")
                elif event.get("type") == "status_change":
                    lines.append(f"  By: {event.get('changed_by')}")
                    if event.get("note"):
                        lines.append(f"  Note: {event.get('note')}")
                elif event.get("type") == "income_entry":
                    lines.append(f"  Income: {event.get('amount')} ETB ({event.get('category')})")
                elif event.get("type") == "expense_entry":
                    lines.append(f"  Expense: {event.get('amount')} ETB ({event.get('category')})")
            
            await query.message.reply_text("\n".join(lines))
            return

    except ValueError:
        await query.message.reply_text("Invalid selection. Please try again.")

    except httpx.HTTPStatusError as exc:
        logger.warning(
            "Service callback failed: HTTP %s",
            exc.response.status_code,
        )
        await query.message.reply_text(
            "The requested operation could not be completed. "
            "Please try again."
        )

    except Exception:
        logger.exception("Service callback failed")
        await query.message.reply_text(
            "Unable to process your selection. Please try again."
        )


async def ticket_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    query = update.callback_query

    if not query or not query.data:
        return

    await query.answer()

    telegram_id = get_telegram_id(update)
    if not telegram_id:
        return

    api = get_api(context)
    parts = query.data.split(":")

    try:
        if parts[1] == "view":
            ticket_id = int(parts[2])
            await show_ticket_request_details(query.message, api, telegram_id, ticket_id)
            return

        if parts[1] == "edit":
            ticket_id = int(parts[2])
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "ticket_requests.manage"):
                await query.message.reply_text("You do not have permission to edit ticket requests.")
                return

            ticket = await api.get_ticket_request(telegram_id, ticket_id)
            context.user_data["edit_ticket_id"] = ticket_id
            context.user_data["edit_ticket_name"] = f"{ticket.get('from_city')} → {ticket.get('to_city')}"
            context.user_data["flow"] = "ticket_edit_field"

            rows = [
                [BTN_TICKET_EDIT_FROM_CITY],
                [BTN_TICKET_EDIT_TO_CITY],
                [BTN_TICKET_EDIT_BUY_PRICE],
                [BTN_TICKET_EDIT_SELL_PRICE],
                [BTN_TICKET_EDIT_NOTES],
                [BTN_TICKET_EDIT_TRAVEL_DATE],
                [BTN_TICKET_EDIT_AIRLINE_PNR],
                [BTN_TICKET_EDIT_TICKET_NUMBER],
            ]
            await query.message.reply_text(
                f"EDIT TICKET REQUEST #{ticket_id}\n\n"
                f"Route: {ticket.get('from_city')} → {ticket.get('to_city')}\n"
                f"Buy: {ticket.get('buy_price')} {ticket.get('currency')}\n"
                f"Sell: {ticket.get('sell_price')} {ticket.get('currency')}\n"
                f"Travel Date: {ticket.get('travel_date') or 'Not specified'}\n"
                f"Notes: {ticket.get('notes') or 'None'}\n"
                f"Airline PNR: {ticket.get('airline_pnr') or 'None'}\n"
                f"Ticket Number: {ticket.get('ticket_number') or 'None'}\n\n"
                "Which field do you want to edit?",
                reply_markup=submenu_keyboard(rows),
            )
            return

        if parts[1] == "status":
            ticket_id = int(parts[2])
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "ticket_requests.manage"):
                await query.message.reply_text("You do not have permission to update ticket status.")
                return

            ticket = await api.get_ticket_request(telegram_id, ticket_id)
            current_status = ticket.get("status", "")

            valid_transitions = {
                "quoted": ["booked", "cancelled"],
                "booked": ["issued", "cancelled", "quoted"],
                "issued": ["cancelled", "refunded", "rebooked"],
                "cancelled": ["quoted", "rebooked"],
                "refunded": ["rebooked"],
                "rebooked": ["booked", "cancelled"],
            }
            allowed_statuses = valid_transitions.get(current_status, [])

            if not allowed_statuses:
                await query.message.reply_text(
                    f"Ticket #{ticket_id} is already {current_status} and has no available status changes."
                )
                return

            buttons = [
                [InlineKeyboardButton(s.title(), callback_data=f"ticket:setstatus:{ticket_id}:{s}")]
                for s in allowed_statuses
            ]
            buttons.append([InlineKeyboardButton("Cancel", callback_data=f"ticket:statuscancel:{ticket_id}")])

            await query.message.reply_text(
                f"UPDATE TICKET STATUS\n\n"
                f"Ticket: #{ticket_id}\n"
                f"Current: {current_status}\n\n"
                "Select new status:",
                reply_markup=InlineKeyboardMarkup(buttons),
            )
            return

        if parts[1] == "setstatus":
            ticket_id = int(parts[2])
            new_status = parts[3]
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "ticket_requests.manage"):
                await query.message.reply_text("You do not have permission to update ticket status.")
                return

            result = await api.update_ticket_request_status(telegram_id, ticket_id, new_status, "")
            await query.message.reply_text(
                f"TICKET STATUS UPDATED\n\n"
                f"Ticket #{ticket_id}\n"
                f"New status: {result.get('status')}",
                reply_markup=navigation_keyboard(),
            )
            return

        if parts[1] == "pay":
            ticket_id = int(parts[2])
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "ticket_requests.manage"):
                await query.message.reply_text("You do not have permission to record payments.")
                return

            context.user_data["ticket_payment_ticket_id"] = ticket_id
            context.user_data["flow"] = "ticket_payment_amount"
            await query.message.reply_text(
                "RECORD PAYMENT\n\n"
                "Enter the payment amount in ETB:",
                reply_markup=navigation_keyboard(),
            )
            return

        if parts[1] == "financial":
            ticket_id = int(parts[2])
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "ticket_requests.read"):
                await query.message.reply_text("You do not have permission to view financial summary.")
                return

            summary = await api.get_ticket_financial_summary(telegram_id, ticket_id)
            await query.message.reply_text(
                f"FINANCIAL SUMMARY\n\n"
                f"Ticket #{ticket_id}\n"
                f"Buy Price: {summary.get('buy_price')} {summary.get('currency')}\n"
                f"Sell Price: {summary.get('sell_price')} {summary.get('currency')}\n"
                f"Commission: {summary.get('commission')} {summary.get('currency')}\n"
                f"Total Paid: {summary.get('total_paid')} {summary.get('currency')}\n"
                f"Balance Due: {summary.get('balance_due')} {summary.get('currency')}",
                reply_markup=navigation_keyboard(),
            )
            return

        # Select an existing customer for ticket creation
        if parts[1] == "customer":
            customer_id = int(parts[2])
            
            # Verify customer exists
            try:
                customers = await api.get_customers(telegram_id, limit=20)
                customer = next((c for c in customers if c.get("id") == customer_id), None)
                if not customer:
                    await query.message.reply_text("Customer not found. Please try again.")
                    return
            except Exception:
                logger.exception("Failed to verify customer")
                await query.message.reply_text("Unable to verify customer. Please try again.")
                return
            
            context.user_data["ticket_customer_id"] = customer_id
            context.user_data["ticket_customer_name"] = customer.get("full_name")
            context.user_data["flow"] = "ticket_from_city"
            
            await query.message.reply_text(
                f"CUSTOMER SELECTED\n\n"
                f"Name: {customer.get('full_name')}\n"
                f"Phone: {customer.get('phone')}\n\n"
                "Enter the departure city (from):",
                reply_markup=navigation_keyboard(),
            )
            return

        # Search for a customer for ticket creation
        if parts[1] == "search":
            context.user_data["flow"] = "ticket_customer_search"
            await query.message.reply_text(
                "Enter the customer's name or phone number to search:",
                reply_markup=navigation_keyboard(),
            )
            return

        # Create a new customer for ticket creation
        if parts[1] == "create":
            profile = await api.get_bot_context(telegram_id)
            if not has_permission(profile, "customers.manage"):
                await query.message.reply_text(
                    "You do not have permission to create customers."
                )
                return
            
            context.user_data["customer_creation_for_ticket"] = True
            context.user_data["flow"] = "customer_name"
            await query.message.reply_text(
                "CREATE CUSTOMER FOR TICKET REQUEST\n\n"
                "Enter the customer's full name.",
                reply_markup=navigation_keyboard(),
            )
            return

    except httpx.HTTPStatusError as exc:
        logger.warning("Ticket callback failed: HTTP %s", exc.response.status_code)
        try:
            detail = exc.response.json().get("detail")
        except Exception:
            detail = None
        await query.message.reply_text(
            detail if isinstance(detail, str) else
            "Unable to process your selection. Check your permissions."
        )
    except Exception:
        logger.exception("Ticket callback failed")
        await query.message.reply_text("Unable to process your selection. Please try again.")


async def continue_flow(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    flow: str,
) -> None:
    message = update.effective_message
    telegram_id = get_telegram_id(update)
    value = message.text.strip()
    api = get_api(context)

    try:

        if flow == "staff_full_name":
            if len(value) < 2 or len(value) > 150:
                await message.reply_text("Enter a name between 2 and 150 characters.")
                return
            context.user_data["staff_draft"]["full_name"] = value
            context.user_data["flow"] = "staff_email"
            await message.reply_text("Enter the staff member's email address.")
            return

        if flow == "staff_edit_telegram_username":
            username = value.strip().lstrip("@")
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", username):
                await message.reply_text(
                    "Enter a valid Telegram username: 5–32 letters, numbers, or underscores, starting with a letter."
                )
                return
            staff_user_id = context.user_data.get("staff_edit_user_id")
            if not staff_user_id:
                context.user_data.pop("flow", None)
                await message.reply_text("This edit session expired. Open Staff Management and try again.")
                return
            result = await api.update_staff_telegram_username(
                telegram_id,
                staff_user_id,
                username,
            )
            context.user_data.pop("staff_edit_user_id", None)
            context.user_data.pop("flow", None)
            await message.reply_text(
                f"Expected Telegram username updated to @{result.get('telegram_username', username)}.\n\n"
                "The pending invitation has been extended for 72 hours. The staff member can open the same invitation link again."
            )
            await show_main_menu(update, context)
            return

        if flow == "staff_email":
            context.user_data["staff_draft"]["email"] = value
            context.user_data["flow"] = "staff_phone"
            await message.reply_text("Enter the staff member's phone number, or send - to skip.")
            return

        if flow == "staff_phone":
            context.user_data["staff_draft"]["phone"] = None if value == "-" else value
            context.user_data["flow"] = "staff_username"
            await message.reply_text("Enter their Telegram username (with or without @), or send - to skip.")
            return

        if flow == "staff_username":
            context.user_data["staff_draft"]["telegram_username"] = None if value == "-" else value
            if (
                not context.user_data["staff_draft"].get("phone")
                and not context.user_data["staff_draft"].get("telegram_username")
            ):
                await message.reply_text(
                    "Enter at least a phone number or Telegram username so the invitation can be matched to the intended staff member."
                )
                return
            context.user_data["flow"] = "staff_employee_number"
            await message.reply_text("Enter the employee number.")
            return

        if flow == "staff_employee_number":
            context.user_data["staff_draft"]["employee_number"] = value
            context.user_data["flow"] = "staff_job_title"
            await message.reply_text("Enter the job title, or send - to skip.")
            return

        if flow == "staff_job_title":
            context.user_data["staff_draft"]["job_title"] = "" if value == "-" else value
            departments = await api.get_departments(telegram_id)
            context.user_data["staff_departments"] = departments
            if departments:
                lines = ["Choose a department ID, or send - to skip:"]
                lines.extend(f"{item['id']}. {item['name']}" for item in departments)
                prompt = "\n".join(lines)
            else:
                prompt = "No active departments are available. Send - to continue without one."
            context.user_data["flow"] = "staff_department_id"
            await message.reply_text(prompt)
            return

        if flow == "staff_department_id":
            department_id = None if value == "-" else int(value)
            if department_id is not None and not any(
                item.get("id") == department_id
                for item in context.user_data.get("staff_departments", [])
            ):
                await message.reply_text("Choose a department ID from the list, or send - to skip.")
                return
            context.user_data["staff_draft"]["department_id"] = department_id
            context.user_data["flow"] = "staff_role"
            await message.reply_text(
                "Choose the staff role.",
                reply_markup=submenu_keyboard([
                    ["Staff"],
                    ["Department Manager"],
                    ["HR Manager"],
                    ["Finance Manager"],
                    ["Accountant"],
                ]),
            )
            return

        if flow == "staff_role":
            role_names = {
                "Staff": "staff",
                "Department Manager": "department_manager",
                "HR Manager": "hr_manager",
                "Finance Manager": "finance_manager",
                "Accountant": "accountant",
            }
            role_name = role_names.get(value)
            if not role_name:
                await message.reply_text("Choose a role using the buttons.")
                return
            draft = context.user_data["staff_draft"]
            if role_name == "department_manager" and draft.get("department_id") is None:
                context.user_data["flow"] = "staff_department_id"
                await message.reply_text(
                    "A department is required for a department manager. Choose a department ID or use Main Menu to cancel."
                )
                return
            draft["role_name"] = role_name
            department = next(
                (item.get("name") for item in context.user_data.get("staff_departments", [])
                 if item.get("id") == draft.get("department_id")),
                "Not assigned",
            )
            context.user_data["flow"] = "staff_confirm"
            await message.reply_text(
                "REVIEW STAFF ACCOUNT\n\n"
                f"Name: {draft['full_name']}\n"
                f"Email: {draft['email']}\n"
                f"Phone: {draft.get('phone') or 'Not provided'}\n"
                f"Telegram username: {draft.get('telegram_username') or 'Not provided'}\n"
                f"Employee number: {draft['employee_number']}\n"
                f"Job title: {draft.get('job_title') or 'Not provided'}\n"
                f"Department: {department}\n"
                f"Role: {value}\n\n"
                "Confirm to create the pending account and invitation.",
                reply_markup=submenu_keyboard([[BTN_CONFIRM_EDIT], [BTN_CANCEL_EDIT]]),
            )
            return

        if flow == "staff_confirm":
            if value == BTN_CANCEL_EDIT:
                context.user_data.pop("staff_draft", None)
                context.user_data.pop("staff_departments", None)
                context.user_data.pop("flow", None)
                await message.reply_text("Staff account creation cancelled.")
                await show_main_menu(update, context)
                return
            if value != BTN_CONFIRM_EDIT:
                await message.reply_text("Choose Confirm or Cancel using the buttons.")
                return

            bot_user = await context.bot.get_me()
            created = await api.create_staff(telegram_id, context.user_data["staff_draft"])
            invite_url = (
                f"https://t.me/{bot_user.username}?start=invite_"
                f"{created['invite_token']}"
            )
            context.user_data.pop("staff_draft", None)
            context.user_data.pop("staff_departments", None)
            context.user_data.pop("flow", None)
            await message.reply_text(
                "STAFF ACCOUNT CREATED\n\n"
                f"Name: {created['full_name']}\n"
                f"Email: {created['email']}\n"
                f"Status: Pending profile setup\n\n"
                "Share this one-time invitation link with the staff member. "
                "They must open it and press Start to link their Telegram account:\n"
                f"{invite_url}\n\n"
                "The username or phone is saved as a staff contact detail; the invitation is what links their Telegram account.\n"
                "The link expires in 72 hours."
            )
            await show_main_menu(update, context)
            return

        if flow == "request_customer_search":
            service_id = context.user_data["request_service_id"]

            customers = await api.get_customers(
                telegram_id,
                search=value,
                limit=20,
            )

            if not customers:
                profile = await api.get_bot_context(telegram_id)
                keyboard_rows = []

                if has_permission(profile, "customers.manage"):
                    keyboard_rows.append([
                        InlineKeyboardButton(
                            "Create New Customer",
                            callback_data=f"svc:create:{service_id}",
                        )
                    ])

                await message.reply_text(
                    "No matching customers found.",
                    reply_markup=(
                        InlineKeyboardMarkup(keyboard_rows)
                        if keyboard_rows else None
                    ),
                )
                context.user_data.pop("flow", None)
                return

            keyboard_rows = []

            for customer in customers:
                keyboard_rows.append([
                    InlineKeyboardButton(
                        f"{customer.get('full_name')} "
                        f"({customer.get('phone')})",
                        callback_data=(
                            f"svc:customer:{service_id}:{customer.get('id')}"
                        ),
                    )
                ])

            await message.reply_text(
                "Select the correct customer:",
                reply_markup=InlineKeyboardMarkup(keyboard_rows),
            )

            context.user_data.pop("flow", None)
            return
        if flow == "customer_search":
            context.user_data.pop("flow", None)
            customers = await api.get_customers(telegram_id, search=value)
            if not customers:
                await message.reply_text("No matching customers found.")
            else:
                lines = ["CUSTOMER SEARCH RESULTS\n"]
                for customer in customers:
                    lines.append(
                        f"ID: {customer.get('id')}\n"
                        f"Name: {customer.get('full_name')}\n"
                        f"Phone: {customer.get('phone')}\n"
                        f"Email: {customer.get('email') or 'Not provided'}"
                    )
                await message.reply_text("\n\n".join(lines))
            await show_main_menu(update, context)
            return



        # SERVICE EDITING FLOW

        if flow == "edit_service_id":
            service_id = int(value)

            if service_id <= 0:
                raise ValueError

            services = await api.get_services(telegram_id)
            selected = next(
                (
                    service for service in services
                    if service.get("id") == service_id
                ),
                None,
            )

            if not selected:
                await message.reply_text(
                    "Service not found in the active services list. "
                    "Please enter an available service ID."
                )
                return

            context.user_data["edit_service_id"] = service_id
            context.user_data["edit_service_name"] = selected["name"]
            context.user_data["flow"] = "edit_service_field"

            await message.reply_text(
                f"EDIT SERVICE #{service_id}\n\n"
                f"Current name: {selected['name']}\n"
                f"Current base price: {selected.get('base_price', selected.get('price', 0))} "
                f"{selected.get('currency', 'ETB')}\n"
                f"Current description: "
                f"{selected.get('description') or 'No description'}\n"
                f"Current estimated days: "
                f"{selected.get('estimated_days') if selected.get('estimated_days') is not None else 'Not specified'}\n\n"
                "Which field do you want to edit?",
                reply_markup=submenu_keyboard([
                    [BTN_EDIT_NAME],
                    [BTN_EDIT_DESCRIPTION],
                    [BTN_EDIT_PRICE],
                    [BTN_EDIT_DAYS],
                ]),
            )
            return

        if flow == "edit_service_field":
            field_map = {
                BTN_EDIT_NAME: "name",
                BTN_EDIT_DESCRIPTION: "description",
                BTN_EDIT_PRICE: "base_price",
                BTN_EDIT_DAYS: "estimated_days",
            }

            selected_field = field_map.get(value)

            if not selected_field:
                await message.reply_text(
                    "Please select one of the available fields."
                )
                return

            context.user_data["edit_service_field"] = selected_field
            context.user_data["flow"] = "edit_service_value"

            prompts = {
                "name": "Enter the new service name (2–150 characters).",
                "description": (
                    "Enter the new service description (maximum 3,000 characters).\n"
                    "Send - to clear the description."
                ),
                "base_price": (
                    "Enter the new base price in ETB.\n"
                    "Example: 290 or 450.50"
                ),
                "estimated_days": (
                    "Enter the new estimated days (0 or greater).\n"
                    "Send - to clear the estimated days."
                ),
            }

            await message.reply_text(
                prompts[selected_field],
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "edit_service_value":
            field = context.user_data["edit_service_field"]

            if field == "name":
                if len(value) < 2 or len(value) > 150:
                    await message.reply_text(
                        "Name must contain 2–150 characters. Try again."
                    )
                    return
                new_value = value

            elif field == "description":
                if len(value) > 3000:
                    await message.reply_text(
                        "Description cannot exceed 3,000 characters."
                    )
                    return
                new_value = "" if value == "-" else value

            elif field == "base_price":
                try:
                    price = Decimal(value)

                    if (
                        not price.is_finite()
                        or price < 0
                        or price.as_tuple().exponent < -2
                        or len(price.as_tuple().digits) > 14
                    ):
                        raise InvalidOperation

                    new_value = str(price)

                except InvalidOperation:
                    await message.reply_text(
                        "Invalid base price. Enter a non-negative amount "
                        "with up to 2 decimal places."
                    )
                    return

            elif field == "estimated_days":
                if value == "-":
                    new_value = None
                else:
                    try:
                        new_value = int(value)
                        if new_value < 0:
                            raise ValueError
                    except ValueError:
                        await message.reply_text(
                            "Enter a whole number of 0 or greater, "
                            "or send - to clear the value."
                        )
                        return

            context.user_data["edit_service_pending"] = {
                field: new_value
            }
            context.user_data["flow"] = "edit_service_confirm"

            display_value = (
                "Not specified" if new_value is None else str(new_value)
            )

            await message.reply_text(
                "REVIEW SERVICE CHANGE\n\n"
                f"Service: {context.user_data['edit_service_name']}\n"
                f"Field: {field.replace('_', ' ').title()}\n"
                f"New value: {display_value}\n\n"
                "Do you want to save this change?",
                reply_markup=submenu_keyboard([
                    [BTN_CONFIRM_EDIT],
                    [BTN_CANCEL_EDIT],
                ]),
            )
            return

        if flow == "edit_service_confirm":
            if value == BTN_CANCEL_EDIT:
                for key in (
                    "edit_service_id",
                    "edit_service_name",
                    "edit_service_field",
                    "edit_service_pending",
                    "flow",
                ):
                    context.user_data.pop(key, None)

                await message.reply_text("Service edit cancelled.")
                await show_main_menu(update, context)
                return

            if value != BTN_CONFIRM_EDIT:
                await message.reply_text(
                    "Please choose Confirm or Cancel."
                )
                return

            service_id = context.user_data["edit_service_id"]
            updates = context.user_data["edit_service_pending"]

            result = await api.update_service(
                telegram_id,
                service_id,
                updates,
            )

            for key in (
                "edit_service_id",
                "edit_service_name",
                "edit_service_field",
                "edit_service_pending",
                "flow",
            ):
                context.user_data.pop(key, None)

            await message.reply_text(
                "SERVICE UPDATED SUCCESSFULLY!\n\n"
                f"Service ID: {result.get('id')}\n"
                f"Name: {result.get('name')}\n"
                f"Base Price: {result.get('base_price')} "
                f"{result.get('currency', 'ETB')}\n"
                f"Description: {result.get('description') or 'No description'}\n"
                f"Estimated days: "
                f"{result.get('estimated_days') if result.get('estimated_days') is not None else 'Not specified'}"
            )

            await show_main_menu(update, context)
            return

        
        # SERVICE CREATION FLOW

        if flow == "service_name":
            if len(value) < 2 or len(value) > 150:
                await message.reply_text(
                    "Service name must contain 2–150 characters. Try again."
                )
                return

            context.user_data["new_service_name"] = value
            context.user_data["flow"] = "service_category"

            await message.reply_text(
                "SERVICE CATEGORY\n\n"
                "Choose the service category:",
                reply_markup=submenu_keyboard([
                    ["Visa"],
                    ["Ticketing"],
                    ["Facilitation"],
                ]),
            )
            return

        if flow == "service_category":
            category_map = {
                "Visa": "visa",
                "Ticketing": "ticketing",
                "Facilitation": "facilitation",
            }
            category = category_map.get(value)
            if not category:
                await message.reply_text("Choose a category using the buttons.")
                return
            context.user_data["new_service_category"] = category
            context.user_data["flow"] = "service_description"

            await message.reply_text(
                "SERVICE DESCRIPTION\n\n"
                "Enter a description for this service.\n"
                "Or send - to skip."
            )
            return

        if flow == "service_description":
            if len(value) > 3000:
                await message.reply_text(
                    "Description cannot exceed 3,000 characters. Try again."
                )
                return

            context.user_data["new_service_description"] = (
                "" if value == "-" else value
            )
            context.user_data["flow"] = "service_base_price"

            await message.reply_text(
                "BASE PRICE\n\n"
                "Enter the base price in ETB.\n"
                "Example: 290 or 450.50",
            )
            return

        if flow == "service_base_price":
            try:
                base_price = Decimal(value)

                if (
                    not base_price.is_finite()
                    or base_price < 0
                    or base_price.as_tuple().exponent < -2
                    or len(base_price.as_tuple().digits) > 14
                ):
                    raise InvalidOperation

            except InvalidOperation:
                await message.reply_text(
                    "Invalid price. Enter a non-negative amount "
                    "with up to 2 decimal places."
                )
                return

            context.user_data["new_service_base_price"] = str(base_price)
            category = context.user_data.get("new_service_category", "facilitation")

            if category == "ticketing":
                context.user_data["flow"] = "service_buy_price"
                await message.reply_text(
                    "TICKETING SERVICE - BUY PRICE\n\n"
                    "Enter the buy price (what airline charges) in ETB:",
                )
            else:
                context.user_data["flow"] = "service_estimated_days"
                await message.reply_text(
                    "ESTIMATED COMPLETION TIME\n\n"
                    "How many days will this service take?\n"
                    "Enter a whole number, or send - if unknown.",
                )
            return

        if flow == "service_buy_price":
            try:
                buy_price = Decimal(value)

                if (
                    not buy_price.is_finite()
                    or buy_price < 0
                    or buy_price.as_tuple().exponent < -2
                    or len(buy_price.as_tuple().digits) > 14
                ):
                    raise InvalidOperation

            except InvalidOperation:
                await message.reply_text(
                    "Invalid price. Enter a non-negative amount "
                    "with up to 2 decimal places."
                )
                return

            context.user_data["new_service_buy_price"] = str(buy_price)
            context.user_data["flow"] = "service_sell_price"

            await message.reply_text(
                "TICKETING SERVICE - SELL PRICE\n\n"
                "Enter the sell price (what customer pays) in ETB:",
            )
            return

        if flow == "service_sell_price":
            try:
                sell_price = Decimal(value)

                if (
                    not sell_price.is_finite()
                    or sell_price < 0
                    or sell_price.as_tuple().exponent < -2
                    or len(sell_price.as_tuple().digits) > 14
                ):
                    raise InvalidOperation

                buy_price = Decimal(context.user_data.get("new_service_buy_price", "0"))
                if sell_price < buy_price:
                    await message.reply_text(
                        f"Sell price must be >= buy price ({buy_price} ETB). "
                        f"Enter a valid sell price."
                    )
                    return

            except InvalidOperation:
                await message.reply_text(
                    "Invalid price. Enter a non-negative amount "
                    "with up to 2 decimal places."
                )
                return

            context.user_data["new_service_sell_price"] = str(sell_price)
            commission = sell_price - buy_price
            context.user_data["flow"] = "service_estimated_days"

            await message.reply_text(
                f"Commission: {commission} ETB\n\n"
                "ESTIMATED COMPLETION TIME\n\n"
                "How many days will this service take?\n"
                "Enter a whole number, or send - if unknown.",
            )
            return

        if flow == "service_estimated_days":
            if value == "-":
                estimated_days = None
            else:
                try:
                    estimated_days = int(value)

                    if estimated_days < 0:
                        raise ValueError

                except ValueError:
                    await message.reply_text(
                        "Please enter a whole number of 0 or greater, "
                        "or send - to skip."
                    )
                    return

            try:
                result = await api.create_service(
                    telegram_id=telegram_id,
                    name=context.user_data["new_service_name"],
                    description=context.user_data["new_service_description"],
                    category=context.user_data.get("new_service_category", "facilitation"),
                    base_price=context.user_data["new_service_base_price"],
                    buy_price=context.user_data.get("new_service_buy_price"),
                    sell_price=context.user_data.get("new_service_sell_price"),
                    estimated_days=estimated_days,
                )

            except Exception:
                raise

            for key in (
                "new_service_name",
                "new_service_category",
                "new_service_description",
                "new_service_base_price",
                "new_service_buy_price",
                "new_service_sell_price",
                "flow",
            ):
                context.user_data.pop(key, None)

            # Format response based on category
            category = result.get("category", "facilitation")
            if category == "ticketing":
                price_text = (
                    f"Buy: {result.get('buy_price')} ETB\n"
                    f"Sell: {result.get('sell_price')} ETB\n"
                    f"Commission: {Decimal(str(result.get('sell_price', 0))) - Decimal(str(result.get('buy_price', 0)))} ETB"
                )
            else:
                price_text = f"Base Price: {result.get('base_price', result.get('price', 0))} ETB"

            await message.reply_text(
                "SERVICE CREATED SUCCESSFULLY!\n\n"
                f"Service ID: {result.get('id')}\n"
                f"Name: {result.get('name')}\n"
                f"Category: {category.title()}\n"
                f"{price_text}\n"
                f"Estimated days: "
                f"{result.get('estimated_days') if result.get('estimated_days') is not None else 'Not specified'}"
            )

            await show_main_menu(update, context)
            return


        if flow == "customer_name":
            if len(value) < 2 or len(value) > 150:
                await message.reply_text("Enter a name between 2 and 150 characters.")
                return
            context.user_data["new_customer_name"] = value
            context.user_data["flow"] = "customer_phone"
            await message.reply_text("Enter the customer's phone number.")
            return

        if flow == "customer_phone":
            context.user_data["new_customer_phone"] = value
            context.user_data["flow"] = "customer_email"
            await message.reply_text(
                "Enter the customer's email, or send - to skip."
            )
            return

        if flow == "customer_email":
            email = None if value == "-" else value

            result = await api.create_customer(
                telegram_id,
                context.user_data.pop("new_customer_name"),
                context.user_data.pop("new_customer_phone"),
                email,
            )

            # If customer creation started from a service request,
            # continue that request instead of returning to the main menu.
            if context.user_data.pop(
                "customer_creation_for_request",
                False,
            ):
                context.user_data["request_customer_id"] = result.get("id")
                context.user_data["flow"] = "request_notes"

                await message.reply_text(
                    "CUSTOMER SAVED SUCCESSFULLY\n\n"
                    f"Customer: {result.get('full_name')}\n"
                    f"Phone: {result.get('phone')}\n\n"
                    "Now enter request notes, or send - to leave them empty."
                )
                return

            # If customer creation started from a ticket request,
            # continue that request instead of returning to the main menu.
            if context.user_data.pop(
                "customer_creation_for_ticket",
                False,
            ):
                context.user_data["ticket_customer_id"] = result.get("id")
                context.user_data["ticket_customer_name"] = result.get("full_name")
                context.user_data["flow"] = "ticket_from_city"

                await message.reply_text(
                    "CUSTOMER SAVED SUCCESSFULLY\n\n"
                    f"Customer: {result.get('full_name')}\n"
                    f"Phone: {result.get('phone')}\n\n"
                    "Enter the departure city (from):",
                    reply_markup=navigation_keyboard(),
                )
                return

            context.user_data.pop("flow", None)

            result_text = (
                "Customer saved successfully.\n"
                f"ID: {result.get('id')}\n"
                f"Name: {result.get('full_name')}\n"
                f"Phone: {result.get('phone')}"
            )

            if result.get("existing_customer"):
                result_text = (
                    "This phone number already exists.\n\n" + result_text
                )

            await message.reply_text(result_text)
            await show_main_menu(update, context)
            return

        if flow == "request_customer_id":
            customer_id = int(value)
            if customer_id <= 0:
                raise ValueError
            context.user_data["request_customer_id"] = customer_id
            context.user_data["flow"] = "request_service_id"
            await message.reply_text("Enter the service ID.")
            return

        if flow == "request_service_id":
            service_id = int(value)
            if service_id <= 0:
                raise ValueError
            services = await api.get_services(telegram_id)
            selected_service = next(
                (item for item in services if item.get("id") == service_id),
                None,
            )
            if not selected_service:
                await message.reply_text("Service not found. Enter an active service ID.")
                return
            context.user_data["request_service_id"] = service_id
            context.user_data["request_service_name"] = selected_service.get("name")
            context.user_data["flow"] = "request_notes"
            await message.reply_text(
                "Enter request notes, or send - to leave them empty."
            )
            return

        if flow == "request_notes":
            notes = "" if value == "-" else value

            context.user_data["request_notes_pending"] = notes
            context.user_data.pop("flow", None)

            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "Confirm Request",
                        callback_data="svc:confirm",
                    ),
                    InlineKeyboardButton(
                        "Cancel",
                        callback_data="svc:cancel",
                    ),
                ]
            ])

            await message.reply_text(
                "REVIEW YOUR SERVICE REQUEST\n\n"
                f"Service: {context.user_data.get('request_service_name') or 'Selected service'}\n"
                f"Customer ID: {context.user_data['request_customer_id']}\n"
                f"Notes: {notes or 'None'}\n\n"
                "Confirm to create this service request.",
                reply_markup=keyboard,
            )
            return

        if flow == "request_update_id":
            request_id = int(value)
            if request_id <= 0:
                raise ValueError
            context.user_data["request_update_id"] = request_id
            context.user_data["flow"] = "request_update_status"
            await message.reply_text(
                "Enter the new status:\n"
                "in_progress\n"
                "ready\n"
                "completed\n"
                "cancelled"
            )
            return

        if flow == "request_update_status":
            allowed = {"in_progress", "ready", "completed", "cancelled"}
            new_status = value.lower()
            if new_status not in allowed:
                await message.reply_text(
                    "Invalid status. Choose in_progress, ready, completed, or cancelled."
                )
                return
            context.user_data["request_new_status"] = new_status
            context.user_data["flow"] = "request_update_note"
            await message.reply_text("Enter a status-change note, or send - to skip.")
            return

        if flow == "request_update_note":
            note = "" if value == "-" else value
            request_id = context.user_data.pop("request_update_id")
            new_status = context.user_data.pop("request_new_status")
            result = await api.update_request_status(
                telegram_id,
                request_id,
                new_status,
                note,
            )
            context.user_data.pop("flow", None)
            await message.reply_text(
                f"Request #{result.get('id')} updated successfully.\n"
                f"New status: {result.get('status')}"
            )
            await show_main_menu(update, context)
            return

        # ===== NEW FLOWS FOR QUOTED PRICE & TICKETING =====

        if flow == "request_quoted_price":
            try:
                quoted_price = Decimal(value)
                if quoted_price <= 0:
                    raise InvalidOperation
                context.user_data["request_quoted_price"] = str(quoted_price)
            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid price. Enter a positive amount in ETB.")
                return

            service_category = context.user_data.get("request_service_category", "facilitation")
            if service_category == "ticketing":
                context.user_data["flow"] = "request_from_city"
                await message.reply_text(
                    "TICKETING SERVICE\n\n"
                    "Enter the departure city (from):",
                    reply_markup=navigation_keyboard(),
                )
            else:
                context.user_data["flow"] = "request_notes"
                await message.reply_text(
                    "Enter request notes, or send - to leave them empty.",
                    reply_markup=navigation_keyboard(),
                )
            return

        if flow == "request_from_city":
            if len(value) < 2 or len(value) > 100:
                await message.reply_text("Enter a valid city name (2-100 characters).")
                return
            context.user_data["request_from_city"] = value.strip()
            context.user_data["flow"] = "request_to_city"
            await message.reply_text(
                "Enter the destination city (to):",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "request_to_city":
            if len(value) < 2 or len(value) > 100:
                await message.reply_text("Enter a valid city name (2-100 characters).")
                return
            context.user_data["request_to_city"] = value.strip()
            context.user_data["flow"] = "request_buy_price"
            await message.reply_text(
                "Enter the BUY price (what airline charges us) in ETB:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "request_buy_price":
            try:
                buy_price = Decimal(value)
                if buy_price <= 0:
                    raise InvalidOperation
                context.user_data["request_buy_price"] = str(buy_price)
            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid price. Enter a positive amount in ETB.")
                return
            context.user_data["flow"] = "request_sell_price"
            await message.reply_text(
                "Enter the SELL price (what customer pays) in ETB:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "request_sell_price":
            try:
                sell_price = Decimal(value)
                if sell_price <= 0:
                    raise InvalidOperation
                context.user_data["request_sell_price"] = str(sell_price)
            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid price. Enter a positive amount in ETB.")
                return

            buy_price = Decimal(context.user_data.get("request_buy_price", "0"))
            if sell_price < buy_price:
                await message.reply_text(
                    f"Sell price must be >= buy price ({buy_price} ETB). "
                    "Enter a valid sell price."
                )
                return

            context.user_data["flow"] = "request_notes"
            await message.reply_text(
                "Enter request notes, or send - to leave them empty.",
                reply_markup=navigation_keyboard(),
            )
            return

        # ===== STANDALONE TICKET REQUEST FLOW =====

        if flow == "ticket_customer_search":
            customers = await api.get_customers(
                telegram_id,
                search=value,
                limit=20,
            )

            if not customers:
                profile = await api.get_bot_context(telegram_id)
                keyboard_rows = []

                if has_permission(profile, "customers.manage"):
                    keyboard_rows.append([
                        InlineKeyboardButton(
                            "Create New Customer",
                            callback_data="ticket:create",
                        )
                    ])

                await message.reply_text(
                    "No matching customers found.",
                    reply_markup=(
                        InlineKeyboardMarkup(keyboard_rows)
                        if keyboard_rows else None
                    ),
                )
                context.user_data.pop("flow", None)
                return

            keyboard_rows = []

            for customer in customers:
                keyboard_rows.append([
                    InlineKeyboardButton(
                        f"{customer.get('full_name')} "
                        f"({customer.get('phone')})",
                        callback_data=f"ticket:customer:{customer.get('id')}",
                    )
                ])

            await message.reply_text(
                "Select the correct customer:",
                reply_markup=InlineKeyboardMarkup(keyboard_rows),
            )

            context.user_data.pop("flow", None)
            return

        if flow == "ticket_from_city":
            if len(value) < 2 or len(value) > 100:
                await message.reply_text("Enter a valid city name (2-100 characters).")
                return
            context.user_data["ticket_from_city"] = value.strip()
            context.user_data["flow"] = "ticket_to_city"
            await message.reply_text(
                "Enter the destination city (to):",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_to_city":
            if len(value) < 2 or len(value) > 100:
                await message.reply_text("Enter a valid city name (2-100 characters).")
                return
            context.user_data["ticket_to_city"] = value.strip()
            context.user_data["flow"] = "ticket_travel_date"
            await message.reply_text(
                "Enter the travel date/time (YYYY-MM-DD HH:MM), or send - to skip:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_travel_date":
            travel_date = None
            if value != "-":
                try:
                    from datetime import datetime
                    travel_date = datetime.fromisoformat(value).isoformat()
                except ValueError:
                    await message.reply_text(
                        "Invalid format. Use YYYY-MM-DD HH:MM (e.g., 2026-12-25 14:30) or send - to skip."
                    )
                    return
            context.user_data["ticket_travel_date"] = travel_date
            context.user_data["flow"] = "ticket_buy_price"
            await message.reply_text(
                "Enter the BUY price (what airline charges you) in ETB:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_buy_price":
            try:
                buy_price = Decimal(value)
                if buy_price <= 0:
                    raise InvalidOperation
                context.user_data["ticket_buy_price"] = str(buy_price)
            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid price. Enter a positive amount in ETB.")
                return
            context.user_data["flow"] = "ticket_sell_price"
            await message.reply_text(
                "Enter the SELL price (what customer pays) in ETB:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_sell_price":
            try:
                sell_price = Decimal(value)
                if sell_price <= 0:
                    raise InvalidOperation
                buy_price = Decimal(context.user_data.get("ticket_buy_price", "0"))
                if sell_price < buy_price:
                    await message.reply_text(
                        f"Sell price must be >= buy price ({buy_price} ETB). "
                        "Enter a valid sell price."
                    )
                    return
                context.user_data["ticket_sell_price"] = str(sell_price)
                commission = sell_price - buy_price
            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid price. Enter a positive amount in ETB.")
                return
            context.user_data["flow"] = "ticket_notes"
            await message.reply_text(
                f"Commission: {commission} ETB\n\n"
                "Enter notes for this ticket request, or send - to leave empty:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_notes":
            notes = "" if value == "-" else value.strip()
            customer_id = context.user_data.get("ticket_customer_id")
            from_city = context.user_data.get("ticket_from_city")
            to_city = context.user_data.get("ticket_to_city")
            travel_date = context.user_data.get("ticket_travel_date")
            buy_price = context.user_data.get("ticket_buy_price")
            sell_price = context.user_data.get("ticket_sell_price")

            if not all([customer_id, from_city, to_city, buy_price, sell_price]):
                await message.reply_text("Session expired. Please start again.")
                for key in (
                    "ticket_customer_id", "ticket_customer_name", "ticket_from_city",
                    "ticket_to_city", "ticket_travel_date", "ticket_buy_price",
                    "ticket_sell_price", "flow"
                ):
                    context.user_data.pop(key, None)
                return

            try:
                result = await api.create_ticket_request(
                    telegram_id=telegram_id,
                    customer_id=customer_id,
                    from_city=from_city,
                    to_city=to_city,
                    buy_price=buy_price,
                    sell_price=sell_price,
                    travel_date=travel_date,
                    notes=notes,
                )
            except httpx.HTTPStatusError as exc:
                logger.warning("Create ticket request failed: HTTP %s", exc.response.status_code)
                try:
                    detail = exc.response.json().get("detail")
                except Exception:
                    detail = None
                await message.reply_text(
                    detail if isinstance(detail, str) else
                    "Unable to create ticket request. Please try again."
                )
                return
            except Exception:
                logger.exception("Create ticket request failed")
                await message.reply_text("Unable to create ticket request. Please try again.")
                return

            for key in (
                "ticket_customer_id", "ticket_customer_name", "ticket_from_city",
                "ticket_to_city", "ticket_travel_date", "ticket_buy_price",
                "ticket_sell_price", "flow"
            ):
                context.user_data.pop(key, None)

            commission = Decimal(str(sell_price)) - Decimal(str(buy_price))
            await message.reply_text(
                "TICKET REQUEST CREATED SUCCESSFULLY!\n\n"
                f"Ticket ID: {result.get('id')}\n"
                f"Tracking: {result.get('tracking_id')}\n"
                f"Customer: {context.user_data.get('ticket_customer_name', '')}\n"
                f"Route: {from_city} → {to_city}\n"
                f"Buy: {buy_price} ETB\n"
                f"Sell: {sell_price} ETB\n"
                f"Commission: {commission} ETB\n"
                f"Status: {result.get('status')}",
                reply_markup=navigation_keyboard(),
            )
            await show_main_menu(update, context)
            return

        # ===== TICKET EDIT FLOW =====

        if flow == "ticket_edit_field":
            field_map = {
                BTN_TICKET_EDIT_FROM_CITY: "from_city",
                BTN_TICKET_EDIT_TO_CITY: "to_city",
                BTN_TICKET_EDIT_BUY_PRICE: "buy_price",
                BTN_TICKET_EDIT_SELL_PRICE: "sell_price",
                BTN_TICKET_EDIT_NOTES: "notes",
                BTN_TICKET_EDIT_TRAVEL_DATE: "travel_date",
                BTN_TICKET_EDIT_AIRLINE_PNR: "airline_pnr",
                BTN_TICKET_EDIT_TICKET_NUMBER: "ticket_number",
            }

            selected_field = field_map.get(value)

            if not selected_field:
                await message.reply_text("Please select one of the available fields.")
                return

            context.user_data["edit_ticket_field"] = selected_field
            context.user_data["flow"] = "ticket_edit_value"

            prompts = {
                "from_city": "Enter the new departure city (from):",
                "to_city": "Enter the new destination city (to):",
                "buy_price": "Enter the new BUY price in ETB:",
                "sell_price": "Enter the new SELL price in ETB:",
                "notes": "Enter new notes, or send - to clear:",
                "travel_date": "Enter new travel date (YYYY-MM-DD HH:MM), or send - to clear:",
                "airline_pnr": "Enter new airline PNR, or send - to clear:",
                "ticket_number": "Enter new ticket number, or send - to clear:",
            }

            await message.reply_text(
                prompts.get(selected_field, "Enter the new value:"),
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_edit_value":
            field = context.user_data.get("edit_ticket_field")
            ticket_id = context.user_data.get("edit_ticket_id")

            if not ticket_id or not field:
                await message.reply_text("Session expired. Please start again.")
                return

            updates = {}

            try:
                if field in ("from_city", "to_city"):
                    if value == "-":
                        updates[field] = ""
                    elif len(value) < 2 or len(value) > 100:
                        await message.reply_text("Enter a valid city name (2-100 characters).")
                        return
                    else:
                        updates[field] = value.strip()

                elif field in ("buy_price", "sell_price"):
                    if value == "-":
                        updates[field] = None
                    else:
                        price = Decimal(value)
                        if price < 0:
                            raise InvalidOperation
                        updates[field] = str(price)

                elif field == "notes":
                    updates[field] = "" if value == "-" else value.strip()

                elif field == "travel_date":
                    if value == "-":
                        updates[field] = None
                    else:
                        try:
                            from datetime import datetime
                            updates[field] = datetime.fromisoformat(value).isoformat()
                        except ValueError:
                            await message.reply_text("Invalid format. Use YYYY-MM-DD HH:MM or send - to clear.")
                            return

                elif field in ("airline_pnr", "ticket_number"):
                    updates[field] = "" if value == "-" else value.strip()

            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid value. Please try again.")
                return

            try:
                result = await api.update_ticket_request(telegram_id, ticket_id, updates)
            except httpx.HTTPStatusError as exc:
                logger.warning("Update ticket request failed: HTTP %s", exc.response.status_code)
                try:
                    detail = exc.response.json().get("detail")
                except Exception:
                    detail = None
                await message.reply_text(
                    detail if isinstance(detail, str) else
                    "Unable to update ticket request."
                )
                return

            for key in ("edit_ticket_id", "edit_ticket_name", "edit_ticket_field", "flow"):
                context.user_data.pop(key, None)

            await message.reply_text(
                f"TICKET REQUEST #{result.get('id')} UPDATED\n\n"
                f"Route: {result.get('from_city')} → {result.get('to_city')}\n"
                f"Buy: {result.get('buy_price')} {result.get('currency')}\n"
                f"Sell: {result.get('sell_price')} {result.get('currency')}\n"
                f"Commission: {result.get('commission')} {result.get('currency')}\n"
                f"Status: {result.get('status')}",
                reply_markup=navigation_keyboard(),
            )
            await show_main_menu(update, context)
            return

        # ===== TICKET PAYMENT FLOW =====

        if flow == "ticket_payment_amount":
            try:
                amount = Decimal(value)
                if amount <= 0:
                    raise InvalidOperation
                context.user_data["ticket_payment_amount"] = str(amount)
            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid amount. Enter a positive amount in ETB.")
                return

            context.user_data["flow"] = "ticket_payment_method"
            await message.reply_text(
                "Select payment method:",
                reply_markup=submenu_keyboard([
                    ["Cash", "Bank Transfer"],
                    ["Card", "Mobile Money"],
                    ["Other"],
                ]),
            )
            return

        if flow == "ticket_payment_method":
            method_map = {
                "Cash": "cash",
                "Bank Transfer": "bank_transfer",
                "Card": "card",
                "Mobile Money": "mobile_money",
                "Other": "other",
            }
            method = method_map.get(value)
            if not method:
                await message.reply_text("Choose a payment method using the buttons.")
                return
            context.user_data["ticket_payment_method"] = method
            context.user_data["flow"] = "ticket_payment_reference"
            await message.reply_text(
                "Enter payment reference (invoice #, transaction ID), or send - to skip:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_payment_reference":
            reference = None if value == "-" else value.strip()
            ticket_id = context.user_data.get("ticket_payment_ticket_id")
            amount = context.user_data.get("ticket_payment_amount")
            method = context.user_data.get("ticket_payment_method")

            if not all([ticket_id, amount, method]):
                await message.reply_text("Session expired. Please start again.")
                return

            try:
                result = await api.create_ticket_request_payment(
                    telegram_id=telegram_id,
                    ticket_id=ticket_id,
                    amount=amount,
                    method=method,
                    reference=reference,
                )
            except httpx.HTTPStatusError as exc:
                logger.warning("Record ticket payment failed: HTTP %s", exc.response.status_code)
                try:
                    detail = exc.response.json().get("detail")
                except Exception:
                    detail = None
                await message.reply_text(
                    detail if isinstance(detail, str) else
                    "Unable to record payment."
                )
                return

            for key in ("ticket_payment_ticket_id", "ticket_payment_amount", "ticket_payment_method", "flow"):
                context.user_data.pop(key, None)

            await message.reply_text(
                "PAYMENT RECORDED SUCCESSFULLY!\n\n"
                f"Amount: {amount} ETB\n"
                f"Method: {method.replace('_', ' ').title()}\n"
                f"Reference: {reference or 'N/A'}",
                reply_markup=navigation_keyboard(),
            )
            await show_main_menu(update, context)
            return

        # ===== TICKET FINANCIAL LOOKUP =====

        if flow == "ticket_financial_lookup":
            try:
                ticket_id = int(value)
            except ValueError:
                await message.reply_text("Invalid ticket ID. Enter a valid number.")
                return

            try:
                summary = await api.get_ticket_financial_summary(telegram_id, ticket_id)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    await message.reply_text("Ticket request not found.")
                    return
                raise

            await message.reply_text(
                f"FINANCIAL SUMMARY\n\n"
                f"Ticket #{ticket_id}\n"
                f"Buy Price: {summary.get('buy_price')} {summary.get('currency')}\n"
                f"Sell Price: {summary.get('sell_price')} {summary.get('currency')}\n"
                f"Commission: {summary.get('commission')} {summary.get('currency')}\n"
                f"Total Paid: {summary.get('total_paid')} {summary.get('currency')}\n"
                f"Balance Due: {summary.get('balance_due')} {summary.get('currency')}",
                reply_markup=navigation_keyboard(),
            )
            await show_main_menu(update, context)
            return

        # ===== TICKET DETAILS FLOW =====
            if len(value) < 1 or len(value) > 50:
                await message.reply_text("Enter a valid ticket number (1-50 characters).")
                return
            context.user_data["ticket_number"] = value.strip()
            context.user_data["flow"] = "ticket_buy_price"
            await message.reply_text(
                "Enter the BUY price (what airline charges us) in ETB:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_buy_price":
            try:
                buy_price = Decimal(value)
                if buy_price <= 0:
                    raise InvalidOperation
                context.user_data["ticket_buy_price"] = str(buy_price)
            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid price. Enter a positive amount in ETB.")
                return
            context.user_data["flow"] = "ticket_sell_price"
            await message.reply_text(
                "Enter the SELL price (what customer pays) in ETB:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_sell_price":
            try:
                sell_price = Decimal(value)
                if sell_price <= 0:
                    raise InvalidOperation
                buy_price = Decimal(context.user_data.get("ticket_buy_price", "0"))
                if sell_price < buy_price:
                    await message.reply_text(
                        f"Sell price must be >= buy price ({buy_price} ETB). "
                        f"Enter a valid sell price."
                    )
                    return
                context.user_data["ticket_sell_price"] = str(sell_price)
                commission = sell_price - buy_price
            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid price. Enter a positive amount in ETB.")
                return
            context.user_data["flow"] = "ticket_invoice_ref"
            await message.reply_text(
                f"Commission: {commission} ETB\n\n"
                "Enter invoice/reference number, or send - to skip:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "ticket_invoice_ref":
            invoice_ref = None if value == "-" else value.strip()
            request_id = context.user_data.get("ticket_request_id")
            ticket_number = context.user_data.get("ticket_number")
            buy_price = context.user_data.get("ticket_buy_price")
            sell_price = context.user_data.get("ticket_sell_price")

            if not all([request_id, ticket_number, buy_price, sell_price]):
                await message.reply_text("Session expired. Please start again.")
                context.user_data.pop("flow", None)
                return

            result = await api.update_service_request_ticketing(
                telegram_id,
                request_id,
                ticket_number,
                buy_price,
                sell_price,
                invoice_ref,
            )

            commission = Decimal(sell_price) - Decimal(buy_price)
            for key in (
                "ticket_request_id",
                "ticket_number",
                "ticket_buy_price",
                "ticket_sell_price",
                "flow",
            ):
                context.user_data.pop(key, None)

            await message.reply_text(
                "TICKET DETAILS RECORDED SUCCESSFULLY!\n\n"
                f"Ticket #: {ticket_number}\n"
                f"Buy Price: {buy_price} ETB\n"
                f"Sell Price: {sell_price} ETB\n"
                f"Commission: {commission} ETB\n"
                f"Invoice Ref: {invoice_ref or 'N/A'}"
            )
            await show_main_menu(update, context)
            return

        # ===== PAYMENT FLOW =====

        if flow == "payment_amount":
            try:
                amount = Decimal(value)
                if amount <= 0:
                    raise InvalidOperation
                context.user_data["payment_amount"] = str(amount)
            except (InvalidOperation, ValueError):
                await message.reply_text("Invalid amount. Enter a positive amount in ETB.")
                return

            context.user_data["flow"] = "payment_type"
            await message.reply_text(
                "Select payment type:",
                reply_markup=submenu_keyboard([
                    ["Deposit", "Full"],
                    ["Partial", "Refund"],
                ]),
            )
            return

        if flow == "payment_type":
            payment_type_map = {
                "Deposit": "deposit",
                "Full": "full",
                "Partial": "partial",
                "Refund": "refund",
            }
            payment_type = payment_type_map.get(value)
            if not payment_type:
                await message.reply_text("Choose a payment type using the buttons.")
                return
            context.user_data["payment_type"] = payment_type
            context.user_data["flow"] = "payment_method"
            await message.reply_text(
                "Select payment method:",
                reply_markup=submenu_keyboard([
                    ["Cash", "Bank Transfer"],
                    ["Card", "Mobile Money"],
                    ["Other"],
                ]),
            )
            return

        if flow == "payment_method":
            payment_method_map = {
                "Cash": "cash",
                "Bank Transfer": "bank_transfer",
                "Card": "card",
                "Mobile Money": "mobile_money",
                "Other": "other",
            }
            payment_method = payment_method_map.get(value)
            if not payment_method:
                await message.reply_text("Choose a payment method using the buttons.")
                return
            context.user_data["payment_method"] = payment_method
            context.user_data["flow"] = "payment_reference"
            await message.reply_text(
                "Enter payment reference (invoice #, transaction ID, etc.), or send - to skip:",
                reply_markup=navigation_keyboard(),
            )
            return

        if flow == "payment_reference":
            reference = None if value == "-" else value.strip()
            request_id = context.user_data.get("payment_request_id")
            amount = context.user_data.get("payment_amount")
            payment_type = context.user_data.get("payment_type")
            payment_method = context.user_data.get("payment_method")

            if not all([request_id, amount, payment_type, payment_method]):
                await message.reply_text("Session expired. Please start again.")
                context.user_data.pop("flow", None)
                return

            result = await api.create_service_request_payment(
                telegram_id,
                request_id,
                amount,
                payment_type,
                payment_method,
                reference,
            )

            for key in (
                "payment_request_id",
                "payment_amount",
                "payment_type",
                "payment_method",
                "flow",
            ):
                context.user_data.pop(key, None)

            await message.reply_text(
                "PAYMENT RECORDED SUCCESSFULLY!\n\n"
                f"Amount: {amount} ETB\n"
                f"Type: {payment_type.title()}\n"
                f"Method: {payment_method.replace('_', ' ').title()}\n"
                f"Reference: {reference or 'N/A'}"
            )
            await show_main_menu(update, context)
            return

        # ===== PROGRESS VIEW FLOW =====

        if flow == "progress_request_id":
            try:
                request_id = int(value)
                if request_id <= 0:
                    raise ValueError
            except ValueError:
                await message.reply_text("Invalid request ID. Enter a valid number.")
                return

            profile = await load_context(update, context)
            if not profile or not has_permission(profile, "requests.read"):
                await message.reply_text("You do not have permission to view progress.")
                context.user_data.pop("flow", None)
                return

            api = get_api(context)
            progress = await api.get_service_request_progress(telegram_id, request_id)

            timeline = progress.get("timeline", [])
            financials = progress.get("financials", {})

            lines = [
                f"PROGRESS TIMELINE - Request #{request_id}\n",
                f"Service: {progress.get('request', {}).get('service_name_snapshot', 'N/A')}",
                f"Category: {progress.get('service_category', 'N/A').title()}",
                f"Status: {progress.get('request', {}).get('status', 'N/A')}",
                f"Quoted: {financials.get('quoted_price', 0)} ETB",
                f"Paid: {financials.get('total_paid', 0)} ETB",
                f"Due: {financials.get('balance_due', 0)} ETB",
            ]

            if financials.get("commission"):
                lines.append(f"Commission: {financials['commission']} ETB")

            lines.append("\nTIMELINE:")

            for event in timeline[:30]:
                ts = format_request_datetime(event.get("timestamp"))
                lines.append(f"\n{ts} - {event.get('title', 'Event')}")
                if event.get("type") == "requirement":
                    lines.append(f"  ✓ {event.get('description', '')}")
                elif event.get("type") == "ticketing":
                    lines.append(f"  Ticket: {event.get('ticket_number')}")
                    lines.append(f"  Route: {event.get('from_city')} → {event.get('to_city')}")
                    lines.append(f"  Buy: {event.get('buy_price')} | Sell: {event.get('sell_price')}")
                    if event.get("commission"):
                        lines.append(f"  Commission: {event.get('commission')}")
                elif event.get("type") == "payment":
                    lines.append(f"  {event.get('method', '').title()}: {event.get('amount')} ETB")
                    if event.get("reference"):
                        lines.append(f"  Ref: {event.get('reference')}")
                elif event.get("type") == "status_change":
                    lines.append(f"  By: {event.get('changed_by')}")
                    if event.get("note"):
                        lines.append(f"  Note: {event.get('note')}")
                elif event.get("type") == "income_entry":
                    lines.append(f"  Income: {event.get('amount')} ETB ({event.get('category')})")
                elif event.get("type") == "expense_entry":
                    lines.append(f"  Expense: {event.get('amount')} ETB ({event.get('category')})")

            await message.reply_text("\n".join(lines))
            await show_main_menu(update, context)
            return

        # ===== PAYMENT REQUEST ID FLOW =====

        if flow == "payment_request_id":
            try:
                request_id = int(value)
                if request_id <= 0:
                    raise ValueError
            except ValueError:
                await message.reply_text("Invalid request ID. Enter a valid number.")
                return

            profile = await load_context(update, context)
            if not profile or not has_permission(profile, "requests.manage_payments"):
                await message.reply_text("You do not have permission to record payments.")
                context.user_data.pop("flow", None)
                return

            # Verify request exists
            api = get_api(context)
            try:
                await api.get_service_request(telegram_id, request_id)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    await message.reply_text("Request not found.")
                    context.user_data.pop("flow", None)
                    return
                raise

            context.user_data["payment_request_id"] = request_id
            context.user_data["flow"] = "payment_amount"

            await message.reply_text(
                "RECORD PAYMENT\n\n"
                "Enter the payment amount (in ETB):",
                reply_markup=navigation_keyboard(),
            )
            return

    except ValueError:
        await message.reply_text("Invalid input. Please enter a valid number or value.")
    except httpx.HTTPStatusError as exc:
        context.user_data.pop("flow", None)
        status_code = exc.response.status_code
        if flow == "staff_edit_telegram_username":
            try:
                detail = exc.response.json().get(
                    "detail",
                    "Unable to update this staff invitation.",
                )
            except Exception:
                detail = "Unable to update this staff invitation."
        elif status_code == 404:
            detail = "The requested customer, service, or request was not found."
        elif status_code == 409:
            try:
                detail = exc.response.json().get(
                    "detail",
                    "This operation conflicts with an existing record.",
                )
            except Exception:
                detail = "This operation conflicts with an existing record."


        elif status_code == 403:
            detail = "You do not have permission to perform this operation."
        elif status_code == 422:
            try:
                detail = exc.response.json().get("detail", "The submitted data is invalid.")
            except Exception:
                detail = "The submitted data is invalid."
        else:
            detail = "The operation failed. Please try again."
        await message.reply_text(detail)
        await show_main_menu(update, context)
    except Exception:
        context.user_data.pop("flow", None)
        logger.exception("Telegram operation failed")
        await message.reply_text("Unable to complete the operation. Please try again.")
        await show_main_menu(update, context)


# ===== COMMAND HANDLERS FOR NEW FEATURES =====

async def progress_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Usage: /progress <request_id>"""
    message = update.effective_message
    if not message:
        return

    args = context.args
    if not args:
        await message.reply_text(
            "Usage: /progress <request_id>\n"
            "Example: /progress 123"
        )
        return

    try:
        request_id = int(args[0])
    except ValueError:
        await message.reply_text("Invalid request ID. Must be a number.")
        return

    telegram_id = get_telegram_id(update)
    if not telegram_id:
        return

    profile = await load_context(update, context)
    if not profile:
        return

    if not has_permission(profile, "requests.read"):
        await message.reply_text("You do not have permission to view progress.")
        return

    api = get_api(context)
    progress = await api.get_service_request_progress(telegram_id, request_id)

    # Format timeline for display
    timeline = progress.get("timeline", [])
    financials = progress.get("financials", {})

    lines = [
        f"PROGRESS TIMELINE - Request #{request_id}\n",
        f"Service: {progress.get('request', {}).get('service_name_snapshot', 'N/A')}",
        f"Category: {progress.get('service_category', 'N/A').title()}",
        f"Status: {progress.get('request', {}).get('status', 'N/A')}",
        f"Quoted: {financials.get('quoted_price', 0)} ETB",
        f"Paid: {financials.get('total_paid', 0)} ETB",
        f"Due: {financials.get('balance_due', 0)} ETB",
    ]

    if financials.get("commission"):
        lines.append(f"Commission: {financials['commission']} ETB")

    lines.append("\nTIMELINE:")

    for event in timeline[:30]:
        ts = format_request_datetime(event.get("timestamp"))
        lines.append(f"\n{ts} - {event.get('title', 'Event')}")
        if event.get("type") == "requirement":
            lines.append(f"  ✓ {event.get('description', '')}")
        elif event.get("type") == "ticketing":
            lines.append(f"  Ticket: {event.get('ticket_number')}")
            lines.append(f"  Route: {event.get('from_city')} → {event.get('to_city')}")
            lines.append(f"  Buy: {event.get('buy_price')} | Sell: {event.get('sell_price')}")
            if event.get("commission"):
                lines.append(f"  Commission: {event.get('commission')}")
        elif event.get("type") == "payment":
            lines.append(f"  {event.get('method', '').title()}: {event.get('amount')} ETB")
            if event.get("reference"):
                lines.append(f"  Ref: {event.get('reference')}")
        elif event.get("type") == "status_change":
            lines.append(f"  By: {event.get('changed_by')}")
            if event.get("note"):
                lines.append(f"  Note: {event.get('note')}")
        elif event.get("type") == "income_entry":
            lines.append(f"  Income: {event.get('amount')} ETB ({event.get('category')})")
        elif event.get("type") == "expense_entry":
            lines.append(f"  Expense: {event.get('amount')} ETB ({event.get('category')})")

    await message.reply_text("\n".join(lines))


async def ticket_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Usage: /ticket <request_id> - starts ticket details recording flow"""
    message = update.effective_message
    if not message:
        return

    args = context.args
    if not args:
        await message.reply_text(
            "Usage: /ticket <request_id>\n"
            "Example: /ticket 123"
        )
        return

    try:
        request_id = int(args[0])
    except ValueError:
        await message.reply_text("Invalid request ID. Must be a number.")
        return

    telegram_id = get_telegram_id(update)
    if not telegram_id:
        return

    profile = await load_context(update, context)
    if not profile:
        return

    if not has_permission(profile, "requests.manage_ticketing"):
        await message.reply_text("You do not have permission to record ticket details.")
        return

    context.user_data["ticket_request_id"] = request_id
    context.user_data["flow"] = "ticket_number"

    await message.reply_text(
        "RECORD TICKET DETAILS\n\n"
        "Enter the ticket number:",
        reply_markup=navigation_keyboard(),
    )


async def payments_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Usage: /payments <request_id> - shows payments for a request"""
    message = update.effective_message
    if not message:
        return

    args = context.args
    if not args:
        await message.reply_text(
            "Usage: /payments <request_id>\n"
            "Example: /payments 123"
        )
        return

    try:
        request_id = int(args[0])
    except ValueError:
        await message.reply_text("Invalid request ID. Must be a number.")
        return

    telegram_id = get_telegram_id(update)
    if not telegram_id:
        return

    profile = await load_context(update, context)
    if not profile:
        return

    if not has_permission(profile, "requests.read"):
        await message.reply_text("You do not have permission to view payments.")
        return

    api = get_api(context)
    payments = await api.get_service_request_payments(telegram_id, request_id)

    if not payments:
        await message.reply_text(f"No payments recorded for request #{request_id}.")
        return

    lines = [f"PAYMENTS FOR REQUEST #{request_id}\n"]
    for p in payments:
        lines.append(
            f"• {p.get('payment_type', '').title()}: {p.get('amount')} ETB "
            f"({p.get('payment_method', '').replace('_', ' ').title()})"
        )
        if p.get("reference"):
            lines.append(f"  Ref: {p['reference']}")
        if p.get("recorder_name"):
            lines.append(f"  By: {p['recorder_name']}")
        lines.append(f"  Date: {format_request_datetime(p.get('received_at'))}")

    await message.reply_text("\n".join(lines))
