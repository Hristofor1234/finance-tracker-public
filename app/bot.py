import asyncio
from contextlib import suppress
import logging
from datetime import date, datetime, timedelta
from typing import Any
from urllib import request

from telegram import BotCommand, BotCommandScopeChat, ReplyKeyboardMarkup, Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

from app.config import load_settings
from app.models import FinanceOperation
from app.services import FinanceService
from app.storage_factory import create_storage
from app.report_service import (
    MONTHS,
    ReportService,
    get_days_in_month,
    get_previous_month_name,
    normalize_month_name,
)
from app.telegram_log_handler import setup_telegram_logging


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

TELEGRAM_CONNECT_TIMEOUT = 30
TELEGRAM_READ_TIMEOUT = 60
TELEGRAM_WRITE_TIMEOUT = 60
TELEGRAM_POOL_TIMEOUT = 30

SHORTCUT_STATUS_HEADER = "Статус сервера"
SHORTCUT_PENDING_STATUS = "pending"
SHORTCUT_PENDING_STATUS_PREFIX = "pending"
SHORTCUT_SENDING_STATUS_PREFIX = "sending"
SHORTCUT_NOTIFIED_STATUS_PREFIX = "notified"
SHORTCUT_ERROR_STATUS_PREFIX = "error"
SHORTCUT_ATTENTION_STATUS_PREFIX = "attention"
SHORTCUT_STATUS_COLUMN_INDEX = 13
SHORTCUT_STATUS_COLUMN_LETTER = "N"
SHORTCUT_STUCK_SENDING_SECONDS = 600
SHORTCUT_STATUS_REQUIRED_FROM = date(2026, 6, 11)

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)


def get_allowed_user_ids() -> set[int]:
    settings = load_settings()
    return parse_allowed_user_ids(settings.allowed_telegram_user_ids)


def parse_allowed_user_ids(raw_value: str | None) -> set[int]:
    raw_value = (raw_value or "").strip()

    if not raw_value:
        return set()

    return {int(item.strip()) for item in raw_value.split(",") if item.strip()}


def is_user_allowed(user_id: int) -> bool:
    allowed_user_ids = get_allowed_user_ids()

    if not allowed_user_ids:
        return True

    return user_id in allowed_user_ids


def is_command_allowed_in_current_topic(update: Update, settings) -> bool:
    if update.effective_chat is None:
        return True

    if update.effective_chat.type == "private":
        return True

    request_thread_id = getattr(settings, "request_telegram_thread_id", None)
    if request_thread_id is None:
        return True

    return getattr(update.effective_message, "message_thread_id", None) == request_thread_id


def should_handle_command(update: Update) -> bool:
    settings = load_settings()
    return is_command_allowed_in_current_topic(update, settings)


def parse_key_value_message(text: str) -> dict[str, str]:
    lines = text.splitlines()

    if lines and lines[0].startswith("/add_operation"):
        lines = lines[1:]

    data = {}

    for line in lines:
        line = line.strip()

        if not line or "=" not in line:
            continue

        key, value = line.split("=", 1)
        data[key.strip()] = value.strip()

    return data


def parse_number(value: Any) -> float:
    if value is None:
        return 0

    cleaned_value = str(value).replace(" ", "").replace(",", ".").strip()

    if not cleaned_value:
        return 0

    return float(cleaned_value)


def build_operation(data: dict[str, str]) -> FinanceOperation:
    return FinanceOperation(
        operation_date=date.today(),
        operation_type=data.get("operation_type", "").strip(),
        category=data.get("category", "").strip(),
        name=data.get("name", "").strip(),
        plan=parse_number(data.get("plan", "0")),
        fact=parse_number(data.get("fact", "0")),
        required=data.get("required", "").strip(),
        recurring=data.get("recurring", "").strip(),
        paid=data.get("paid", "").strip(),
        payment_method=data.get("payment_method", "").strip(),
        comment=data.get("comment", "").strip(),
    )


def get_finance_service(sheet_name: str | None = None) -> FinanceService:
    settings = load_settings()
    storage = create_storage(settings)

    target_sheet_name = sheet_name or settings.default_sheet_name

    return FinanceService(
        storage=storage,
        sheet_name=target_sheet_name,
    )



MENU_BUTTONS = [
    ["📊 Финансовый пульс"],
    ["🧾 Шаблон операции", "🆔 Мой ID"],
    ["❓ Помощь"],
]
BUTTON_FINANCIAL_PULSE = "📊 Финансовый пульс"
BUTTON_OPERATION_TEMPLATE = "🧾 Шаблон операции"
BUTTON_MY_ID = "🆔 Мой ID"
BUTTON_HELP = "❓ Помощь"
LEGACY_FINANCE_BUTTONS = {
    "📊 Сводка за день",
    "📅 Сводка за месяц",
    "📊 Отчет за текущий месяц",
    "📆 Отчет за прошлый месяц",
}


def get_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        MENU_BUTTONS,
        resize_keyboard=True,
        one_time_keyboard=False,
    )


def get_current_month_name() -> str:
    from datetime import date
    from app.report_service import MONTHS

    return MONTHS[date.today().month - 1]


async def send_report_for_month(update: Update, sheet_name: str) -> None:
    if update.message is None:
        return

    if not should_handle_command(update):
        return

    settings = load_settings()
    storage = create_storage(settings)

    if not hasattr(storage, "read_operations") or not hasattr(storage, "write_monthly_report"):
        await update.message.reply_text(
            "Отчет доступен только для Google Sheets.",
            reply_markup=get_menu_keyboard(),
        )
        return

    report_service = ReportService(storage)
    report_data = report_service.build_monthly_report(sheet_name)
    report_service.save_monthly_report(sheet_name, report_data)

    message = report_service.format_report_message(sheet_name, report_data)
    await update.message.reply_text(message, reply_markup=get_menu_keyboard())


async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    if not is_user_allowed(update.effective_user.id):
        await update.message.reply_text("Доступ запрещен.")
        return

    await update.message.reply_text(
        "Выбери действие:",
        reply_markup=get_menu_keyboard(),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    if not is_user_allowed(update.effective_user.id):
        await update.message.reply_text("Доступ запрещен.")
        return

    await update.message.reply_text(
        "Доступные действия:\n\n"
        "📊 Финансовый пульс — кратко: статус, причина и действие.\n"
        "🧾 Шаблон операции — получить пример /add_operation.\n"
        "🆔 Мой ID — показать Telegram user_id.\n\n"
        "Основной режим: бот сам присылает пульс и предупреждает, когда нужно вмешаться.",
        reply_markup=get_menu_keyboard(),
    )


async def handle_menu_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    if not is_user_allowed(update.effective_user.id):
        await update.message.reply_text("Доступ запрещен.")
        return

    text = (update.message.text or "").strip()

    if text == BUTTON_FINANCIAL_PULSE:
        await analytics_command(update, context)
        return

    if text in LEGACY_FINANCE_BUTTONS:
        await update.message.reply_text(
            "Эти кнопки заменены на один Финансовый пульс.",
            reply_markup=get_menu_keyboard(),
        )
        await analytics_command(update, context)
        return

    if text == BUTTON_OPERATION_TEMPLATE:
        await update.message.reply_text(
            "/add_operation\n"
            "operation_type=Расход\n"
            "category=Еда\n"
            "name=Кофе\n"
            "plan=0\n"
            "fact=1200\n"
            "required=Нет\n"
            "recurring=Нет\n"
            "paid=Да\n"
            "payment_method=Kaspi\n"
            "comment=Тест",
            reply_markup=get_menu_keyboard(),
        )
        return

    if text == BUTTON_MY_ID:
        await update.message.reply_text(
            f"Ваш Telegram user_id: {update.effective_user.id}",
            reply_markup=get_menu_keyboard(),
        )
        return

    if text == BUTTON_HELP:
        await help_command(update, context)
        return

    if update.effective_chat is not None and update.effective_chat.type != "private":
        return

    await update.message.reply_text(
        "Не понял команду. Нажми кнопку меню или используй /help.",
        reply_markup=get_menu_keyboard(),
    )



def calculate_summary_totals(operations) -> dict[str, float]:
    income = 0.0
    required_expenses = 0.0
    optional_expenses = 0.0
    savings = 0.0

    for operation in operations:
        operation_type = str(operation.get("Тип операции", "")).strip()
        required = str(operation.get("Обязательный", "")).strip()
        fact = parse_number(operation.get("Факт", 0))

        if operation_type == "Доход":
            income += fact
        elif operation_type == "Расход" and required == "Да":
            required_expenses += fact
        elif operation_type == "Расход" and required == "Нет":
            optional_expenses += fact
        elif operation_type == "Накопление":
            savings += fact

    total_expenses = required_expenses + optional_expenses
    balance = income - total_expenses - savings
    required_balance = income - required_expenses

    return {
        "income": income,
        "required_expenses": required_expenses,
        "optional_expenses": optional_expenses,
        "total_expenses": total_expenses,
        "savings": savings,
        "required_balance": required_balance,
        "balance": balance,
    }


async def summary_day_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    if not is_user_allowed(update.effective_user.id):
        await update.message.reply_text("Доступ запрещен.")
        return

    today = date.today()
    sheet_name = get_current_month_name()

    settings = load_settings()
    storage = create_storage(settings)

    if not hasattr(storage, "read_operations"):
        await update.message.reply_text("Сводка доступна только для Google Sheets.")
        return

    message = build_daily_pulse_message(storage, sheet_name, today)

    await update.message.reply_text(message, reply_markup=get_menu_keyboard())


async def summary_month_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    if not is_user_allowed(update.effective_user.id):
        await update.message.reply_text("Доступ запрещен.")
        return

    sheet_name = get_current_month_name()

    settings = load_settings()
    storage = create_storage(settings)

    if not hasattr(storage, "read_operations"):
        await update.message.reply_text("Сводка доступна только для Google Sheets.")
        return

    message = build_financial_pulse_message(storage, sheet_name, date.today())

    await update.message.reply_text(message, reply_markup=get_menu_keyboard())


async def analytics_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    if not is_user_allowed(update.effective_user.id):
        await update.message.reply_text("Доступ запрещен.")
        return

    try:
        settings = load_settings()
        storage = create_storage(settings)

        if not hasattr(storage, "read_operations"):
            await update.message.reply_text("Аналитика доступна только для Google Sheets.")
            return

        sheet_name = resolve_analytics_sheet_name(context.args)
        message = build_financial_pulse_message(storage, sheet_name, date.today())
        await update.message.reply_text(message, reply_markup=get_menu_keyboard())
    except Exception as error:
        logger.exception("Failed to build analytics")
        await update.message.reply_text(f"Ошибка аналитики: {error}")


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    if not is_user_allowed(update.effective_user.id):
        await update.message.reply_text("Доступ запрещен.")
        return

    try:
        settings = load_settings()
        storage = create_storage(settings)
        message = build_status_message(storage, settings)
    except Exception as error:
        logger.exception("Failed to build status message")
        message = build_status_error_message(error)

    await update.message.reply_text(message, reply_markup=get_menu_keyboard())


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    user_id = update.effective_user.id

    if not is_user_allowed(user_id):
        await update.message.reply_text("Доступ запрещен.")
        return

    await update.message.reply_text(
        "Финансовый бот запущен.\n\n"
        "Команды:\n"
        "/whoami — узнать Telegram user_id\n"
        "/status — проверить систему\n"
        "/add_operation — добавить операцию\n\n"
        "Формат:\n"
        "/add_operation\n"
        "operation_type=Расход\n"
        "category=Еда\n"
        "name=Кофе\n"
        "plan=0\n"
        "fact=1200\n"
        "required=Нет\n"
        "recurring=Нет\n"
        "paid=Да\n"
        "payment_method=Kaspi\n"
        "comment=Тест"
    )


async def whoami_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    await update.message.reply_text(f"Ваш Telegram user_id: {update.effective_user.id}")


async def chatinfo_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None or update.effective_chat is None:
        return

    if not should_handle_command(update):
        return

    if not is_user_allowed(update.effective_user.id):
        await update.message.reply_text("Доступ запрещен.")
        return

    chat = update.effective_chat
    thread_id = getattr(update.message, "message_thread_id", None)
    chat_title = chat.title or chat.full_name or ""
    message = (
        "Данные чата:\n"
        f"chat_id: {chat.id}\n"
        f"message_thread_id: {thread_id or 'нет'}\n"
        f"title: {chat_title}\n"
        f"type: {chat.type}"
    )

    logger.info(
        "chatinfo requested: chat_id=%s thread_id=%s title=%s type=%s user_id=%s",
        chat.id,
        thread_id,
        chat_title,
        chat.type,
        update.effective_user.id,
    )
    await update.message.reply_text(message)


def format_money_for_bot(value: float) -> str:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        number = 0

    return f"{number:,}".replace(",", " ")


def calculate_available_balance(storage, sheet_name: str) -> float:
    if not hasattr(storage, "read_operations"):
        return 0.0

    operations = storage.read_operations(sheet_name)

    income = 0.0
    expenses = 0.0
    savings = 0.0

    for operation in operations:
        operation_type = str(operation.get("Тип операции", "")).strip()
        fact = parse_number(operation.get("Факт", 0))

        if operation_type == "Доход":
            income += fact
        elif operation_type == "Расход":
            expenses += fact
        elif operation_type == "Накопление":
            savings += fact

    return income - expenses - savings


def resolve_analytics_sheet_name(args: list[str] | tuple[str, ...] | None) -> str:
    if args:
        return normalize_month_name(" ".join(args))
    return get_current_month_name()


def build_financial_pulse_message(storage, sheet_name: str, today: date) -> str:
    operations = storage.read_operations(sheet_name)
    totals = calculate_analytics_totals(operations)
    days_in_month = get_days_in_month(sheet_name, today.year)
    month_number = MONTHS.index(sheet_name) + 1
    is_current_month = month_number == today.month

    if is_current_month:
        elapsed_days = max(min(today.day, days_in_month), 1)
        remaining_days_after_today = max(days_in_month - today.day, 0)
        daily_limit_days = max(days_in_month - today.day + 1, 1)
    else:
        elapsed_days = days_in_month
        remaining_days_after_today = 0
        daily_limit_days = days_in_month

    available_balance = totals["income"] - totals["expenses"] - totals["savings"]
    daily_limit = available_balance / daily_limit_days if daily_limit_days else 0
    average_optional_expenses = totals["optional_expenses"] / elapsed_days
    forecast_balance = available_balance - (average_optional_expenses * remaining_days_after_today)
    pulse_decision = build_financial_pulse_decision(
        available_balance=available_balance,
        daily_limit=daily_limit,
        forecast_balance=forecast_balance,
        remaining_days_after_today=remaining_days_after_today,
        average_optional_expenses=average_optional_expenses,
        is_current_month=is_current_month,
        operation_count=totals["operation_count"],
    )
    top_categories = format_top_expense_categories(totals["expense_categories"])
    forecast_label = "Прогноз" if is_current_month else "Итог"
    forecast_value = forecast_balance if is_current_month else available_balance
    totals_line = (
        f"Итого: доход {format_money_for_bot(totals['income'])} / "
        f"расход {format_money_for_bot(totals['expenses'])}"
    )
    if totals["savings"]:
        totals_line += f" / накопления {format_money_for_bot(totals['savings'])}"

    lines = [
        "Finance Tracker | Финансовый пульс",
        f"{sheet_name}: {pulse_decision['status']}",
        "",
        f"Причина: {pulse_decision['reason']}",
        f"Действие: {pulse_decision['action']}",
        "",
        f"Остаток: {format_money_for_bot(available_balance)}",
        f"{forecast_label}: {format_signed_money(forecast_value)}",
        f"Лимит: {format_money_for_bot(daily_limit)}/день",
        f"Свободные траты: {format_money_for_bot(average_optional_expenses)}/день",
    ]

    lines.extend(
        [
            "",
            totals_line,
            "",
            "Давит:",
            *top_categories,
        ],
    )

    return "\n".join(lines)


def build_daily_pulse_message(storage, sheet_name: str, target_date: date) -> str:
    operations = storage.read_operations(sheet_name)
    day_operations = [
        operation
        for operation in operations
        if is_operation_on_date(operation, target_date)
    ]
    day_totals = calculate_analytics_totals(day_operations)
    month_totals = calculate_analytics_totals(operations)
    days_in_month = get_days_in_month(sheet_name, target_date.year)
    daily_limit_days = max(days_in_month - target_date.day + 1, 1)
    available_balance = (
        month_totals["income"]
        - month_totals["expenses"]
        - month_totals["savings"]
    )
    daily_limit = available_balance / daily_limit_days
    status_text, attention = get_daily_pulse_status(
        daily_expenses=day_totals["expenses"],
        daily_limit=daily_limit,
        available_balance=available_balance,
    )

    lines = [
        f"{format_day_title(target_date)}: {status_text}",
        "",
        "Сегодня:",
        f"Доходы: {format_money_for_bot(day_totals['income'])}",
        f"Расходы: {format_money_for_bot(day_totals['expenses'])}",
        f"Накопления: {format_money_for_bot(day_totals['savings'])}",
        "",
        f"Остаток месяца: {format_money_for_bot(available_balance)}",
        f"Дневной лимит: {format_money_for_bot(daily_limit)}",
        "",
        "Топ расходов:",
        *format_top_expense_categories(day_totals["expense_categories"]),
    ]

    if attention:
        lines.extend(["", "Внимание:", attention])

    return "\n".join(lines)


def calculate_analytics_totals(operations: list[dict[str, Any]]) -> dict[str, Any]:
    totals: dict[str, Any] = {
        "income": 0.0,
        "required_expenses": 0.0,
        "optional_expenses": 0.0,
        "expenses": 0.0,
        "savings": 0.0,
        "expense_categories": {},
        "operation_count": 0,
    }

    for operation in operations:
        operation_type = str(operation.get("Тип операции", "")).strip()
        if not operation_type:
            continue

        totals["operation_count"] += 1
        fact = parse_number(operation.get("Факт", 0))
        required = str(operation.get("Обязательный", "")).strip()
        category = str(operation.get("Категория", "")).strip() or "Без категории"

        if operation_type == "Доход":
            totals["income"] += fact
        elif operation_type == "Расход":
            totals["expenses"] += fact
            if required == "Да":
                totals["required_expenses"] += fact
            else:
                totals["optional_expenses"] += fact
            totals["expense_categories"][category] = (
                totals["expense_categories"].get(category, 0.0) + fact
            )
        elif operation_type == "Накопление":
            totals["savings"] += fact

    return totals


def is_operation_on_date(operation: dict[str, Any], target_date: date) -> bool:
    value = str(operation.get("Дата", "")).strip()
    return value == target_date.strftime("%d.%m.%Y")


def format_day_title(target_date: date) -> str:
    month_names = {
        1: "января",
        2: "февраля",
        3: "марта",
        4: "апреля",
        5: "мая",
        6: "июня",
        7: "июля",
        8: "августа",
        9: "сентября",
        10: "октября",
        11: "ноября",
        12: "декабря",
    }
    return f"{target_date.day} {month_names[target_date.month]}"


def get_daily_pulse_status(
    *,
    daily_expenses: float,
    daily_limit: float,
    available_balance: float,
) -> tuple[str, str | None]:
    if available_balance < 0:
        return "плохо ❌", "Месячный остаток уже ниже нуля."

    if daily_expenses > daily_limit and daily_expenses > 0:
        return "обратить внимание ⚠️", "Сегодняшние расходы выше дневного лимита."

    if daily_expenses == 0:
        return "спокойно ✅", None

    return "хорошо ✅", None


def build_financial_pulse_decision(
    *,
    available_balance: float,
    daily_limit: float,
    forecast_balance: float,
    remaining_days_after_today: int,
    average_optional_expenses: float,
    is_current_month: bool,
    operation_count: int,
) -> dict[str, str]:
    if operation_count == 0:
        return {
            "status": "обратить внимание ⚠️",
            "reason": "пока нет операций за месяц.",
            "action": "добавить первые операции, чтобы пульс был точным.",
        }

    if available_balance < 0:
        return {
            "status": "плохо ❌",
            "reason": "расходы уже выше доступного остатка.",
            "action": "остановить свободные траты и проверить обязательные платежи.",
        }

    if not is_current_month:
        return {
            "status": "закрыт ✅",
            "reason": "месяц уже завершен.",
            "action": "использовать как базу для сравнения.",
        }

    if forecast_balance < 0:
        reduce_by = calculate_daily_reduction_needed(
            forecast_balance=forecast_balance,
            remaining_days_after_today=remaining_days_after_today,
            average_optional_expenses=average_optional_expenses,
            daily_limit=daily_limit,
        )
        return {
            "status": "плохо ❌",
            "reason": "при текущем темпе месяц уйдет в минус.",
            "action": f"снизить свободные траты на {format_money_for_bot(reduce_by)}/день.",
        }

    if average_optional_expenses > daily_limit:
        reduce_by = max(average_optional_expenses - daily_limit, 0)
        return {
            "status": "обратить внимание ⚠️",
            "reason": "свободные траты выше дневного лимита.",
            "action": f"снизить примерно на {format_money_for_bot(reduce_by)}/день.",
        }

    if forecast_balance < max(daily_limit * 3, 1):
        return {
            "status": "обратить внимание ⚠️",
            "reason": "запас на конец месяца небольшой.",
            "action": f"держать свободные траты до {format_money_for_bot(daily_limit)}/день.",
        }

    return {
        "status": "хорошо ✅",
        "reason": "свободные траты ниже лимита.",
        "action": f"держать темп до {format_money_for_bot(daily_limit)}/день.",
    }


def calculate_daily_reduction_needed(
    *,
    forecast_balance: float,
    remaining_days_after_today: int,
    average_optional_expenses: float,
    daily_limit: float,
) -> float:
    if remaining_days_after_today > 0:
        return max(abs(forecast_balance) / remaining_days_after_today, 0)

    return max(average_optional_expenses - daily_limit, 0)


def format_top_expense_categories(categories: dict[str, float]) -> list[str]:
    if not categories:
        return ["Нет расходов."]

    sorted_categories = sorted(
        categories.items(),
        key=lambda item: item[1],
        reverse=True,
    )
    return [
        f"{category}: {format_money_for_bot(amount)}"
        for category, amount in sorted_categories[:3]
    ]


def format_signed_money(value: float) -> str:
    rounded_value = int(round(float(value)))
    sign = "+" if rounded_value >= 0 else "-"
    return f"{sign}{format_money_for_bot(abs(rounded_value))}"


def format_operation_added_message(
    operation_number: int,
    operation: FinanceOperation,
    available_balance: float,
    review_reason: str | None = None,
) -> str:
    lines = []
    if review_reason:
        lines.extend([
            f"Нужно проверить операцию #{operation_number}.",
            f"Причина: {review_reason}",
        ])
        source_text = get_voice_source_text(operation)
        if source_text:
            lines.append(f"Фраза: {source_text}")
        lines.append("")
        lines.append("Записано:")
    else:
        lines.extend([
            f"Операция #{operation_number} добавлена.",
            "",
        ])

    lines.extend([
        f"Тип: {operation.operation_type}",
        f"Категория: {operation.category}",
        f"Название: {operation.name}",
        f"Факт: {operation.fact:g}",
        f"Оплата: {operation.payment_method}",
        f"Остаток средств: {format_money_for_bot(available_balance)}",
    ])
    return "\n".join(lines)


def get_voice_operation_review_reason(operation: FinanceOperation) -> str | None:
    if not is_voice_operation(operation):
        return None

    category = operation.category.strip().lower()
    name = operation.name.strip().lower()
    if category == "другое" and name in {"", "голосовая операция", "проверить операцию"}:
        return "Siri не передала назначение или программа не смогла его понять"
    if category == "другое":
        return "категория определена как Другое"
    return None


def is_voice_operation(operation: FinanceOperation) -> bool:
    return operation.comment.strip().lower().startswith("siri:")


def get_voice_source_text(operation: FinanceOperation) -> str:
    comment = operation.comment.strip()
    if comment.lower().startswith("siri:"):
        return comment.split(":", 1)[1].strip()
    return ""


def build_status_message(storage, settings) -> str:
    required_methods = ("list_sheet_titles", "read_values")
    if not all(hasattr(storage, method_name) for method_name in required_methods):
        return "\n".join(
            [
                "Статус: плохо",
                "Google Sheets сейчас не проверяется.",
            ],
        )

    sheet_titles = set(storage.list_sheet_titles())
    month_sheet_names = [sheet_name for sheet_name in MONTHS if sheet_name in sheet_titles]
    status_counts = {
        "pending": 0,
        "sending": 0,
        "notified": 0,
        "error": 0,
        "attention": 0,
        "new_empty": 0,
        "legacy": 0,
        "other": 0,
    }
    latest_operation = None
    latest_problem = None
    total_operations = 0

    for month_index, sheet_name in enumerate(month_sheet_names):
        rows = storage.read_values(sheet_name, "A:N")

        for row_number, row in enumerate(rows[1:], start=2):
            normalized_row = row + [""] * (SHORTCUT_STATUS_COLUMN_INDEX + 1 - len(row))
            if not any(str(cell).strip() for cell in normalized_row[:13]):
                continue

            total_operations += 1
            status = str(normalized_row[SHORTCUT_STATUS_COLUMN_INDEX]).strip()
            status_kind = classify_operation_status(normalized_row, row_number, status)
            status_counts[status_kind] += 1
            sort_key = build_operation_sort_key(normalized_row, month_index, row_number)

            if latest_operation is None or sort_key > latest_operation["sort_key"]:
                latest_operation = {
                    "sort_key": sort_key,
                    "sheet_name": sheet_name,
                    "row_number": row_number,
                    "row": normalized_row,
                    "status": status,
                }
            if status_kind in {"pending", "sending", "error", "attention", "new_empty", "other"}:
                problem = {
                    "sort_key": sort_key,
                    "sheet_name": sheet_name,
                    "row_number": row_number,
                    "row": normalized_row,
                    "status": status,
                    "status_kind": status_kind,
                }
                if latest_problem is None or sort_key > latest_problem["sort_key"]:
                    latest_problem = problem

    if not month_sheet_names:
        return "\n".join(
            [
                "Статус: обратить внимание",
                "Google Sheets доступен, но месячные листы не найдены.",
            ],
        )

    if not settings.shortcut_watcher_enabled:
        return "\n".join(
            [
                "Статус: обратить внимание",
                "Бот работает, но обработчик iPhone Shortcut выключен.",
            ],
        )

    if status_counts["error"]:
        return "\n".join(
            [
                "Статус: плохо",
                f"Есть ошибки обработки: {status_counts['error']}.",
                format_problem_hint(latest_problem),
            ],
        )

    attention_count = (
        status_counts["pending"]
        + status_counts["sending"]
        + status_counts["attention"]
        + status_counts["new_empty"]
        + status_counts["other"]
    )
    if attention_count:
        return "\n".join(
            [
                "Статус: обратить внимание",
                format_attention_summary(status_counts),
                format_problem_hint(latest_problem),
            ],
        )

    return "\n".join(
        [
            "Статус: хорошо",
            "Система работает, проблемных операций нет.",
        ],
    )


def build_status_error_message(error: Exception) -> str:
    return "\n".join(
        [
            "Статус: плохо",
            "Google Sheets не прошел проверку.",
            f"Ошибка: {error}",
        ],
    )


def classify_operation_status(row: list[Any], row_number: int, status: str) -> str:
    if status.strip():
        return classify_shortcut_status(status)

    try:
        operation_date = parse_sheet_date(row[1], row_number)
    except ValueError:
        return "new_empty"

    if operation_date < SHORTCUT_STATUS_REQUIRED_FROM:
        return "legacy"

    return "new_empty"


def classify_shortcut_status(status: str) -> str:
    normalized_status = status.strip().lower()
    if is_shortcut_pending_status(normalized_status):
        return "pending"
    if normalized_status.startswith(SHORTCUT_SENDING_STATUS_PREFIX):
        return "sending"
    if normalized_status.startswith(SHORTCUT_NOTIFIED_STATUS_PREFIX):
        return "notified"
    if normalized_status.startswith(SHORTCUT_ERROR_STATUS_PREFIX):
        return "error"
    if normalized_status.startswith(SHORTCUT_ATTENTION_STATUS_PREFIX):
        return "attention"
    if not normalized_status:
        return "new_empty"
    return "other"


def build_operation_sort_key(row: list[Any], month_index: int, row_number: int) -> tuple[int, int, int]:
    try:
        operation_date = parse_sheet_date(row[1], row_number)
        date_value = operation_date.toordinal()
    except ValueError:
        date_value = 0

    return date_value, month_index, row_number


def format_attention_summary(status_counts: dict[str, int]) -> str:
    parts = []
    labels = {
        "pending": "ожидает обработки",
        "sending": "зависло на отправке",
        "attention": "требует проверки",
        "new_empty": "без статуса",
        "other": "с неизвестным статусом",
    }
    for key, label in labels.items():
        count = status_counts[key]
        if count:
            parts.append(f"{label}: {count}")

    return "; ".join(parts) + "."


def format_problem_hint(problem) -> str:
    if problem is None:
        return "Проблемная строка не определена."

    row = problem["row"]
    operation_number = str(row[0]).strip() or "?"
    operation_name = str(row[5]).strip() or "без названия"
    status = problem["status"] or "без статуса"

    return (
        "Проверь: "
        f"{problem['sheet_name']}, строка {problem['row_number']}, "
        f"#{operation_number}, {operation_name}, статус: {status}."
    )


def format_latest_operation_short(latest_operation) -> str:
    if latest_operation is None:
        return "Последняя операция: не найдена"

    row = latest_operation["row"]
    operation_number = str(row[0]).strip() or "?"
    operation_date = str(row[1]).strip() or "без даты"
    operation_name = str(row[5]).strip() or "без названия"

    try:
        fact = format_money_for_bot(parse_number(row[7]))
    except (TypeError, ValueError):
        fact = str(row[7]).strip() or "0"

    return f"Последняя операция: #{operation_number}, {operation_date}, {operation_name}, {fact}."


async def health_monitor_loop(application) -> None:
    settings = application.bot_data["settings"]
    last_signature = None

    logger.info(
        "Health monitor started: interval_seconds=%s",
        settings.health_monitor_interval_seconds,
    )

    while True:
        try:
            health_state = await build_health_state(application)
            signature = build_health_signature(health_state)

            if signature != last_signature:
                if health_state["ok"]:
                    if last_signature is not None:
                        logger.info(
                            "Health check recovered: %s",
                            "все ключевые части системы снова работают",
                        )
                else:
                    logger.error(
                        "Health check failed: %s",
                        "; ".join(health_state["issues"]),
                    )
                last_signature = signature
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Health monitor failed")

        await asyncio.sleep(settings.health_monitor_interval_seconds)


async def build_health_state(application) -> dict[str, Any]:
    settings = application.bot_data["settings"]
    issues = []

    try:
        await application.bot.get_me()
    except Exception as error:
        issues.append(f"Telegram API недоступен: {error}")

    storage = application.bot_data.get("shortcut_storage")
    if storage is None:
        issues.append("хранилище Google Sheets не создано")
    elif not hasattr(storage, "list_sheet_titles"):
        issues.append("хранилище не умеет проверять Google Sheets")
    else:
        try:
            await asyncio.to_thread(storage.list_sheet_titles)
        except Exception as error:
            issues.append(f"Google Sheets недоступен: {error}")

    if settings.shortcut_watcher_enabled:
        shortcut_task = application.bot_data.get("shortcut_watcher_task")
        if shortcut_task is None:
            issues.append("обработчик iPhone Shortcut не запущен")
        elif shortcut_task.done():
            try:
                shortcut_task.result()
            except Exception as error:
                issues.append(f"обработчик iPhone Shortcut остановился: {error}")
            else:
                issues.append("обработчик iPhone Shortcut остановился")

    if settings.daily_pulse_enabled:
        daily_pulse_task = application.bot_data.get("daily_pulse_task")
        if daily_pulse_task is None:
            issues.append("ежедневный финансовый пульс не запущен")
        elif daily_pulse_task.done():
            try:
                daily_pulse_task.result()
            except Exception as error:
                issues.append(f"ежедневный финансовый пульс остановился: {error}")
            else:
                issues.append("ежедневный финансовый пульс остановился")

    if settings.health_monitor_api_url:
        try:
            await asyncio.to_thread(check_http_url, settings.health_monitor_api_url)
        except Exception as error:
            issues.append(f"серверный API недоступен: {error}")

    return {
        "ok": not issues,
        "issues": issues,
    }


def build_health_signature(health_state: dict[str, Any]) -> tuple[bool, tuple[str, ...]]:
    return bool(health_state["ok"]), tuple(sorted(health_state["issues"]))


def check_http_url(url: str) -> None:
    health_request = request.Request(url, method="GET")
    with request.urlopen(health_request, timeout=8) as response:
        if response.status >= 400:
            raise RuntimeError(f"HTTP {response.status}")


async def monthly_report_loop(application) -> None:
    settings = application.bot_data["settings"]
    logger.info(
        "Monthly analytics report scheduler started: hour=%s minute=%s",
        settings.monthly_report_hour,
        settings.monthly_report_minute,
    )

    while True:
        now = datetime.now()
        next_run = get_next_monthly_report_time(now, settings)
        await asyncio.sleep(max((next_run - now).total_seconds(), 0))

        try:
            await send_monthly_report_to_analytics(application)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Monthly analytics report failed")


async def daily_financial_pulse_loop(application) -> None:
    settings = application.bot_data["settings"]
    logger.info(
        "Daily financial pulse scheduler started: hour=%s minute=%s",
        settings.daily_pulse_hour,
        settings.daily_pulse_minute,
    )

    while True:
        now = datetime.now()
        next_run = get_next_daily_pulse_time(now, settings)
        await asyncio.sleep(max((next_run - now).total_seconds(), 0))

        try:
            await send_daily_financial_pulse_to_analytics(application)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Daily financial pulse failed")


def get_next_daily_pulse_time(now: datetime, settings) -> datetime:
    candidate = datetime(
        now.year,
        now.month,
        now.day,
        settings.daily_pulse_hour,
        settings.daily_pulse_minute,
    )
    if now < candidate:
        return candidate

    return candidate + timedelta(days=1)


def get_next_monthly_report_time(now: datetime, settings) -> datetime:
    candidate = datetime(
        now.year,
        now.month,
        1,
        settings.monthly_report_hour,
        settings.monthly_report_minute,
    )
    if now < candidate:
        return candidate

    next_month = now.month + 1
    year = now.year
    if next_month == 13:
        next_month = 1
        year += 1

    return datetime(
        year,
        next_month,
        1,
        settings.monthly_report_hour,
        settings.monthly_report_minute,
    )


async def send_monthly_report_to_analytics(application) -> None:
    settings = application.bot_data["settings"]

    if settings.analytics_telegram_chat_id is None or settings.analytics_telegram_thread_id is None:
        logger.warning("Monthly analytics report skipped: analytics Telegram topic is not configured")
        return

    storage = create_storage(settings)
    if not hasattr(storage, "read_operations"):
        logger.warning("Monthly analytics report skipped: storage does not support reports")
        return

    sheet_name = get_previous_month_name()
    message = build_financial_pulse_message(storage, sheet_name, date.today())

    await application.bot.send_message(
        chat_id=settings.analytics_telegram_chat_id,
        message_thread_id=settings.analytics_telegram_thread_id,
        text=message,
    )
    logger.info("Monthly analytics report sent: sheet_name=%s", sheet_name)


async def send_daily_financial_pulse_to_analytics(application) -> None:
    settings = application.bot_data["settings"]

    if settings.analytics_telegram_chat_id is None or settings.analytics_telegram_thread_id is None:
        logger.warning("Daily financial pulse skipped: analytics Telegram topic is not configured")
        return

    storage = create_storage(settings)
    if not hasattr(storage, "read_operations"):
        logger.warning("Daily financial pulse skipped: storage does not support reports")
        return

    sheet_name = get_current_month_name()
    message = build_financial_pulse_message(storage, sheet_name, date.today())

    await application.bot.send_message(
        chat_id=settings.analytics_telegram_chat_id,
        message_thread_id=settings.analytics_telegram_thread_id,
        text=message,
    )
    logger.info("Daily financial pulse sent: sheet_name=%s", sheet_name)


async def shortcut_watcher_loop(application) -> None:
    while True:
        try:
            await process_pending_shortcut_operations(application)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Unexpected error while processing Shortcut operations")

        settings = application.bot_data["settings"]
        await asyncio.sleep(settings.shortcut_watcher_interval_seconds)


async def process_pending_shortcut_operations(application) -> None:
    settings = application.bot_data["settings"]
    recipients = sorted(parse_allowed_user_ids(settings.allowed_telegram_user_ids))

    if not recipients and get_shortcut_notification_topic(settings) is None:
        logger.info("Shortcut watcher skipped: no Telegram notification target configured")
        return

    storage = application.bot_data["shortcut_storage"]
    required_methods = ("list_sheet_titles", "read_values", "update_values")
    if not all(hasattr(storage, method_name) for method_name in required_methods):
        logger.info("Shortcut watcher skipped: storage does not support Google Sheets status updates")
        return

    sheet_titles = set(storage.list_sheet_titles())
    month_sheet_names = [
        sheet_name
        for sheet_name in MONTHS
        if sheet_name in sheet_titles
    ]

    for sheet_name in month_sheet_names:
        ensure_shortcut_status_header(storage, sheet_name)
        apply_shortcut_sheet_template(storage, sheet_name)
        rows = storage.read_values(sheet_name, "A:N")

        for row_number, row in enumerate(rows[1:], start=2):
            normalized_row = row + [""] * (SHORTCUT_STATUS_COLUMN_INDEX + 1 - len(row))
            status = str(normalized_row[SHORTCUT_STATUS_COLUMN_INDEX]).strip()

            if is_shortcut_pending_status(status):
                await handle_pending_shortcut_operation(
                    application=application,
                    storage=storage,
                    sheet_name=sheet_name,
                    row_number=row_number,
                    row=normalized_row,
                    recipients=recipients,
                )
                continue

            if is_shortcut_attention_status(status):
                clear_resolved_shortcut_attention_status(
                    storage=storage,
                    sheet_name=sheet_name,
                    row_number=row_number,
                    row=normalized_row,
                )
                continue

            if is_stale_shortcut_sending_status(status):
                await handle_stale_shortcut_sending_status(
                    application=application,
                    storage=storage,
                    sheet_name=sheet_name,
                    row_number=row_number,
                    status=status,
                    recipients=recipients,
                )


async def handle_pending_shortcut_operation(
    application,
    storage,
    sheet_name: str,
    row_number: int,
    row: list[Any],
    recipients: list[int],
) -> None:
    try:
        operation_number = parse_operation_number(row[0], row_number)
        operation = build_operation_from_sheet_row(row, row_number)
        FinanceService._validate_operation(operation)
        available_balance = calculate_available_balance(storage, sheet_name)
        review_reason = get_voice_operation_review_reason(operation)
        message = format_operation_added_message(
            operation_number=operation_number,
            operation=operation,
            available_balance=available_balance,
            review_reason=review_reason,
        )
    except ValueError as error:
        logger.warning(
            "Shortcut operation validation failed: sheet_name=%s row_number=%s error=%s",
            sheet_name,
            row_number,
            error,
        )
        update_shortcut_status(
            storage,
            sheet_name,
            row_number,
            f"{SHORTCUT_ERROR_STATUS_PREFIX}:{format_status_timestamp()}",
        )
        await send_shortcut_error_notification(
            application=application,
            recipients=recipients,
            sheet_name=sheet_name,
            row_number=row_number,
            error=error,
        )
        return

    update_shortcut_status(
        storage,
        sheet_name,
        row_number,
        f"{SHORTCUT_SENDING_STATUS_PREFIX}:{format_status_timestamp()}",
    )

    sent_count = await send_shortcut_notification(
        application=application,
        text=message,
        recipients=recipients,
        purpose="operation notification",
    )

    if sent_count == 0:
        logger.warning(
            "Shortcut operation notification was not sent; keeping row pending: "
            "sheet_name=%s row_number=%s",
            sheet_name,
            row_number,
        )
        update_shortcut_status(
            storage,
            sheet_name,
            row_number,
            f"{SHORTCUT_PENDING_STATUS_PREFIX}:{format_status_timestamp()}",
        )
        return

    status_prefix = (
        SHORTCUT_ATTENTION_STATUS_PREFIX
        if review_reason
        else SHORTCUT_NOTIFIED_STATUS_PREFIX
    )
    notified_status = f"{status_prefix}:{format_status_timestamp()}"
    update_shortcut_status(
        storage,
        sheet_name,
        row_number,
        notified_status,
    )
    format_shortcut_operation_row(
        storage=storage,
        sheet_name=sheet_name,
        row_number=row_number,
        operation_type=operation.operation_type,
        status=notified_status,
    )
    logger.info(
        "Shortcut operation processed: sheet_name=%s row_number=%s "
        "operation_number=%s sent=%s",
        sheet_name,
        row_number,
        operation_number,
        sent_count,
    )


async def handle_stale_shortcut_sending_status(
    application,
    storage,
    sheet_name: str,
    row_number: int,
    status: str,
    recipients: list[int],
) -> None:
    logger.warning(
        "Shortcut operation stuck in sending status: sheet_name=%s row_number=%s status=%s",
        sheet_name,
        row_number,
        status,
    )

    message = (
        "Операция из iPhone Shortcut зависла в статусе отправки.\n\n"
        f"Лист: {sheet_name}\n"
        f"Строка: {row_number}\n"
        f"Статус: {status}\n\n"
        "Проверь таблицу вручную: подтверждение в Telegram могло уже уйти, "
        "поэтому бот не отправляет его повторно автоматически."
    )

    await send_shortcut_notification(
        application=application,
        text=message,
        recipients=recipients,
        purpose="stale status notification",
    )

    update_shortcut_status(
        storage,
        sheet_name,
        row_number,
        f"{SHORTCUT_ATTENTION_STATUS_PREFIX}:{format_status_timestamp()}",
    )


async def send_shortcut_error_notification(
    application,
    recipients: list[int],
    sheet_name: str,
    row_number: int,
    error: Exception,
) -> None:
    message = (
        "Ошибка обработки операции из iPhone Shortcut.\n\n"
        f"Лист: {sheet_name}\n"
        f"Строка: {row_number}\n"
        f"Ошибка: {error}"
    )

    await send_shortcut_notification(
        application=application,
        text=message,
        recipients=recipients,
        purpose="error notification",
    )


async def send_shortcut_notification(
    application,
    text: str,
    recipients: list[int],
    purpose: str,
) -> int:
    settings = application.bot_data["settings"]
    topic = get_shortcut_notification_topic(settings)
    if topic is not None:
        chat_id, thread_id = topic
        try:
            await application.bot.send_message(
                chat_id=chat_id,
                message_thread_id=thread_id,
                text=text,
            )
            return 1
        except Exception:
            logger.exception(
                "Failed to send Shortcut %s to request topic: chat_id=%s thread_id=%s",
                purpose,
                chat_id,
                thread_id,
            )
            return 0

    sent_count = 0
    for user_id in recipients:
        try:
            await application.bot.send_message(chat_id=user_id, text=text)
            sent_count += 1
        except Exception:
            logger.exception(
                "Failed to send Shortcut %s: user_id=%s",
                purpose,
                user_id,
            )
    return sent_count


def get_shortcut_notification_topic(settings) -> tuple[int, int] | None:
    chat_id = settings.log_telegram_chat_id or settings.analytics_telegram_chat_id
    thread_id = settings.request_telegram_thread_id
    if chat_id is None or thread_id is None:
        return None
    return chat_id, thread_id


def ensure_shortcut_status_header(storage, sheet_name: str) -> None:
    rows = storage.read_values(
        sheet_name,
        f"{SHORTCUT_STATUS_COLUMN_LETTER}1:{SHORTCUT_STATUS_COLUMN_LETTER}1",
    )
    current_header = rows[0][0] if rows and rows[0] else ""
    if str(current_header).strip() == SHORTCUT_STATUS_HEADER:
        return

    storage.update_values(
        sheet_name,
        f"{SHORTCUT_STATUS_COLUMN_LETTER}1:{SHORTCUT_STATUS_COLUMN_LETTER}1",
        [[SHORTCUT_STATUS_HEADER]],
    )


def apply_shortcut_sheet_template(storage, sheet_name: str) -> None:
    if not hasattr(storage, "apply_sheet_template"):
        return

    try:
        storage.apply_sheet_template(sheet_name)
        if hasattr(storage, "format_existing_operation_rows"):
            formatted_sheets = getattr(
                storage,
                "_shortcut_existing_rows_formatted_sheets",
                set(),
            )
            if sheet_name not in formatted_sheets:
                storage.format_existing_operation_rows(sheet_name)
                formatted_sheets.add(sheet_name)
                setattr(
                    storage,
                    "_shortcut_existing_rows_formatted_sheets",
                    formatted_sheets,
                )
    except Exception:
        logger.exception("Failed to apply Google Sheets template: sheet_name=%s", sheet_name)


def update_shortcut_status(
    storage,
    sheet_name: str,
    row_number: int,
    status: str,
) -> None:
    cell_range = (
        f"{SHORTCUT_STATUS_COLUMN_LETTER}{row_number}:"
        f"{SHORTCUT_STATUS_COLUMN_LETTER}{row_number}"
    )
    storage.update_values(sheet_name, cell_range, [[status]])
    format_shortcut_status_cell(storage, sheet_name, row_number, status)


def format_shortcut_status_cell(
    storage,
    sheet_name: str,
    row_number: int,
    status: str,
) -> None:
    if not hasattr(storage, "format_status_cell"):
        return

    try:
        storage.format_status_cell(sheet_name, row_number, status)
    except Exception:
        logger.exception(
            "Failed to format Shortcut status cell: sheet_name=%s row_number=%s",
            sheet_name,
            row_number,
        )


def format_shortcut_operation_row(
    storage,
    sheet_name: str,
    row_number: int,
    operation_type: str,
    status: str,
) -> None:
    if not hasattr(storage, "format_operation_row"):
        return

    try:
        storage.format_operation_row(
            sheet_name=sheet_name,
            row_number=row_number,
            operation_type=operation_type,
            status=status,
        )
    except Exception:
        logger.exception(
            "Failed to format Shortcut operation row: sheet_name=%s row_number=%s",
            sheet_name,
            row_number,
        )


def clear_resolved_shortcut_attention_status(
    storage,
    sheet_name: str,
    row_number: int,
    row: list[Any],
) -> None:
    try:
        operation = build_operation_from_sheet_row(row, row_number)
    except ValueError:
        return

    if get_voice_operation_review_reason(operation):
        return

    notified_status = f"{SHORTCUT_NOTIFIED_STATUS_PREFIX}:{format_status_timestamp()}"
    update_shortcut_status(storage, sheet_name, row_number, notified_status)
    format_shortcut_operation_row(
        storage=storage,
        sheet_name=sheet_name,
        row_number=row_number,
        operation_type=operation.operation_type,
        status=notified_status,
    )
    logger.info(
        "Shortcut attention status resolved: sheet_name=%s row_number=%s",
        sheet_name,
        row_number,
    )


def is_shortcut_pending_status(status: str) -> bool:
    return (
        status == SHORTCUT_PENDING_STATUS
        or status.startswith(f"{SHORTCUT_PENDING_STATUS_PREFIX}:")
    )


def is_shortcut_attention_status(status: str) -> bool:
    return status.strip().lower().startswith(SHORTCUT_ATTENTION_STATUS_PREFIX)


def is_stale_shortcut_sending_status(status: str) -> bool:
    if not status.startswith(f"{SHORTCUT_SENDING_STATUS_PREFIX}:"):
        return False

    status_time = parse_status_timestamp(status)
    if status_time is None:
        return True

    age_seconds = (datetime.now() - status_time).total_seconds()
    return age_seconds >= SHORTCUT_STUCK_SENDING_SECONDS


def parse_status_timestamp(status: str) -> datetime | None:
    _, _, timestamp = status.partition(":")
    if not timestamp:
        return None

    try:
        return datetime.strptime(timestamp.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def build_operation_from_sheet_row(
    row: list[Any],
    row_number: int,
) -> FinanceOperation:
    return FinanceOperation(
        operation_date=parse_sheet_date(row[1], row_number),
        operation_type=str(row[3]).strip(),
        category=str(row[4]).strip(),
        name=str(row[5]).strip(),
        plan=parse_sheet_amount(row[6], "План", row_number),
        fact=parse_sheet_amount(row[7], "Факт", row_number),
        required=str(row[8]).strip(),
        recurring=str(row[9]).strip(),
        paid=str(row[10]).strip(),
        payment_method=str(row[11]).strip(),
        comment=str(row[12]).strip(),
    )


def parse_operation_number(value: Any, row_number: int) -> int:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as error:
        raise ValueError(f"Некорректный номер операции в строке {row_number}: {value}") from error

    if not number.is_integer():
        raise ValueError(f"Некорректный номер операции в строке {row_number}: {value}")

    return int(number)


def parse_sheet_amount(value: Any, field_name: str, row_number: int) -> float:
    normalized_value = (
        str(value)
        .replace("\u00a0", "")
        .replace(" ", "")
        .replace(",", ".")
        .strip()
    )
    if not normalized_value:
        raise ValueError(f"{field_name} пустой в строке {row_number}")

    try:
        return float(normalized_value)
    except ValueError as error:
        raise ValueError(
            f"{field_name} должен быть числом в строке {row_number}: {value}",
        ) from error


def parse_sheet_date(value: Any, row_number: int) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, int | float):
        return date(1899, 12, 30) + timedelta(days=int(value))

    text = str(value).strip()
    for date_format in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            pass

    try:
        return datetime.fromisoformat(text).date()
    except ValueError as error:
        raise ValueError(f"Некорректная дата в строке {row_number}: {value}") from error


def format_status_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


async def bot_post_init(application) -> None:
    settings = application.bot_data["settings"]
    await setup_bot_command_menu(application, settings)

    if not settings.shortcut_watcher_enabled:
        logger.info("Shortcut watcher disabled")
    else:
        task = asyncio.create_task(shortcut_watcher_loop(application))
        application.bot_data["shortcut_watcher_task"] = task
        logger.info(
            "Shortcut watcher started: interval_seconds=%s",
            settings.shortcut_watcher_interval_seconds,
        )

    if settings.health_monitor_enabled:
        health_task = asyncio.create_task(health_monitor_loop(application))
        application.bot_data["health_monitor_task"] = health_task

    if settings.monthly_report_enabled:
        monthly_report_task = asyncio.create_task(monthly_report_loop(application))
        application.bot_data["monthly_report_task"] = monthly_report_task

    if settings.daily_pulse_enabled:
        daily_pulse_task = asyncio.create_task(daily_financial_pulse_loop(application))
        application.bot_data["daily_pulse_task"] = daily_pulse_task

    logger.info(
        "Bot services ready: storage_type=%s shortcut=%s shortcut_interval=%s "
        "health=%s health_interval=%s monthly=%s monthly_time=%02d:%02d "
        "daily_pulse=%s daily_pulse_time=%02d:%02d",
        settings.storage_type,
        int(settings.shortcut_watcher_enabled),
        settings.shortcut_watcher_interval_seconds,
        int(settings.health_monitor_enabled),
        settings.health_monitor_interval_seconds,
        int(settings.monthly_report_enabled),
        settings.monthly_report_hour,
        settings.monthly_report_minute,
        int(settings.daily_pulse_enabled),
        settings.daily_pulse_hour,
        settings.daily_pulse_minute,
    )


async def setup_bot_command_menu(application, settings) -> None:
    commands = [
        BotCommand("analytics", "финансовый пульс"),
        BotCommand("status", "краткий статус системы"),
        BotCommand("add_operation", "добавить операцию текстом"),
        BotCommand("chatinfo", "ID текущего чата и темы"),
        BotCommand("whoami", "мой Telegram ID"),
        BotCommand("help", "помощь"),
        BotCommand("menu", "меню"),
    ]
    target_chat_id = settings.log_telegram_chat_id or settings.analytics_telegram_chat_id

    try:
        if target_chat_id is not None:
            await application.bot.set_my_commands(
                commands,
                scope=BotCommandScopeChat(chat_id=target_chat_id),
            )
            logger.info("Bot command menu updated: chat_id=%s", target_chat_id)
        else:
            await application.bot.set_my_commands(commands)
            logger.info("Bot command menu updated: default scope")
    except Exception:
        logger.exception("Failed to update bot command menu")


async def bot_post_shutdown(application) -> None:
    for task_name in (
        "shortcut_watcher_task",
        "health_monitor_task",
        "monthly_report_task",
        "daily_pulse_task",
    ):
        task = application.bot_data.get(task_name)
        if task is None:
            continue

        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


async def report_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    user_id = update.effective_user.id

    if not is_user_allowed(user_id):
        await update.message.reply_text("Доступ запрещен.")
        return

    try:
        settings = load_settings()
        storage = create_storage(settings)

        if not hasattr(storage, "read_operations"):
            await update.message.reply_text("Отчет доступен только для Google Sheets.")
            return

        if context.args:
            sheet_name = normalize_month_name(context.args[0])
        else:
            sheet_name = get_previous_month_name()

        if hasattr(storage, "write_monthly_report"):
            report_service = ReportService(storage)
            report_data = report_service.build_monthly_report(sheet_name)
            report_service.save_monthly_report(sheet_name, report_data)

        message = build_financial_pulse_message(storage, sheet_name, date.today())
        await update.message.reply_text(message)

    except Exception as error:
        logger.exception("Failed to build monthly report")
        await update.message.reply_text(f"Ошибка при формировании отчета: {error}")


async def add_operation_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    if not should_handle_command(update):
        return

    user_id = update.effective_user.id

    if not is_user_allowed(user_id):
        logger.warning("Unauthorized Telegram user: %s", user_id)
        await update.message.reply_text("Доступ запрещен.")
        return

    try:
        logger.info("Received /add_operation from user_id=%s", user_id)

        data = parse_key_value_message(update.message.text or "")
        operation = build_operation(data)

        finance_service = get_finance_service(sheet_name=operation.month_name)
        operation_number = finance_service.add_operation(operation)

        logger.info("Operation added successfully: operation_number=%s", operation_number)

        storage = create_storage(load_settings())
        available_balance = calculate_available_balance(storage, operation.month_name)

        await update.message.reply_text(
            format_operation_added_message(
                operation_number=operation_number,
                operation=operation,
                available_balance=available_balance,
            )
        )

    except Exception as error:
        logger.exception("Failed to add operation")
        await update.message.reply_text(f"Ошибка при добавлении операции: {error}")


def run_bot() -> None:
    settings = load_settings()
    setup_telegram_logging(settings)

    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set in .env")

    application = (
        ApplicationBuilder()
        .token(settings.telegram_bot_token)
        .connect_timeout(TELEGRAM_CONNECT_TIMEOUT)
        .read_timeout(TELEGRAM_READ_TIMEOUT)
        .write_timeout(TELEGRAM_WRITE_TIMEOUT)
        .pool_timeout(TELEGRAM_POOL_TIMEOUT)
        .get_updates_connect_timeout(TELEGRAM_CONNECT_TIMEOUT)
        .get_updates_read_timeout(TELEGRAM_READ_TIMEOUT)
        .get_updates_write_timeout(TELEGRAM_WRITE_TIMEOUT)
        .get_updates_pool_timeout(TELEGRAM_POOL_TIMEOUT)
        .post_init(bot_post_init)
        .post_shutdown(bot_post_shutdown)
        .build()
    )
    application.bot_data["settings"] = settings
    application.bot_data["shortcut_storage"] = create_storage(settings)

    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("whoami", whoami_command))
    application.add_handler(CommandHandler("chatinfo", chatinfo_command))
    application.add_handler(CommandHandler("status", status_command))
    application.add_handler(CommandHandler("analytics", analytics_command))
    application.add_handler(CommandHandler("report", report_command))
    application.add_handler(CommandHandler("summary_day", summary_day_command))
    application.add_handler(CommandHandler("summary_month", summary_month_command))
    application.add_handler(CommandHandler("add_operation", add_operation_command))
    application.add_handler(CommandHandler("menu", menu_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_menu_text))


    logger.info("Telegram bot started")
    logger.info("Storage type: %s", settings.storage_type)

    application.run_polling(timeout=30, bootstrap_retries=-1)


if __name__ == "__main__":
    run_bot()
