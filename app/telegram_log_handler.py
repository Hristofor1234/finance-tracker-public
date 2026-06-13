import json
import logging
from urllib import request


TELEGRAM_MESSAGE_LIMIT = 3900
SUPPRESSED_INFO_MESSAGE_PREFIXES = (
    "Telegram bot started",
    "Storage type:",
    "Bot command menu updated:",
    "Shortcut watcher started:",
    "Health monitor started:",
    "Monthly analytics report scheduler started:",
    "Daily financial pulse scheduler started:",
    "Monthly analytics report sent:",
    "Daily financial pulse sent:",
    "Shortcut operation processed:",
    "Shortcut watcher skipped:",
    "Received /add_operation",
    "Operation added successfully:",
    "chatinfo requested:",
    "message received:",
    "operation parsed",
    "operation added successfully:",
    "day summary created:",
    "month summary created:",
    "monthly report created:",
)


class HumanReadableTelegramFormatter(logging.Formatter):
    def __init__(self, project_name: str) -> None:
        super().__init__()
        self.project_name = _format_project_title(project_name)

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        title, details = self._humanize_message(record, message)
        lines = [
            self._format_title(title),
            *details,
        ]

        if record.exc_info and not _details_include_error_summary(details):
            error_type, error, _ = record.exc_info
            lines.extend(
                [
                    "",
                    f"Ошибка: {error_type.__name__}",
                    f"Детали: {error}",
                ],
            )

        return "\n".join(lines)

    def _format_title(self, title: str) -> str:
        icon, separator, text = title.partition(" ")
        if separator and text:
            return f"{icon} {self.project_name} | {text}"
        return f"{self.project_name} | {title}"

    def _humanize_message(self, record: logging.LogRecord, message: str) -> tuple[str, list[str]]:
        if message.startswith("Bot services ready:"):
            storage_type = _extract_value(message, "storage_type") or "unknown"
            shortcut_enabled = _extract_value(message, "shortcut") == "1"
            health_enabled = _extract_value(message, "health") == "1"
            monthly_enabled = _extract_value(message, "monthly") == "1"
            daily_pulse_enabled = _extract_value(message, "daily_pulse") == "1"
            active_services = []

            if shortcut_enabled:
                interval = _extract_value(message, "shortcut_interval") or "?"
                active_services.append(f"Shortcut {interval} сек.")
            if health_enabled:
                interval = _extract_value(message, "health_interval") or "?"
                active_services.append(f"мониторинг {interval} сек.")
            if monthly_enabled:
                active_services.append(f"месячный отчет {_extract_value(message, 'monthly_time') or '?'}")
            if daily_pulse_enabled:
                active_services.append(f"пульс {_extract_value(message, 'daily_pulse_time') or '?'}")

            return "✅ Бот готов", [
                f"Хранилище: {_readable_storage_type(storage_type)}",
                f"Активно: {', '.join(active_services) if active_services else 'нет фоновых сервисов'}",
            ]

        if message == "Telegram bot started":
            return "✅ Бот запущен", ["Статус: работает"]

        if message.startswith("Storage type:"):
            storage_type = message.partition(":")[2].strip()
            return "✅ Хранилище подключено", [f"Тип: {_readable_storage_type(storage_type)}"]

        if message.startswith("Shortcut watcher started:"):
            interval = _extract_value(message, "interval_seconds") or "?"
            return "✅ iPhone Shortcut активен", [f"Новые операции: каждые {interval} сек."]

        if message == "Shortcut watcher disabled":
            return "⚠️ iPhone Shortcut выключен", ["Новые операции с телефона не обрабатываются."]

        if message.startswith("Health monitor started:"):
            interval = _extract_value(message, "interval_seconds") or "?"
            return "✅ Мониторинг запущен", [f"Проверка системы: каждые {interval} сек."]

        if message.startswith("Bot command menu updated:"):
            chat_id = _extract_value(message, "chat_id") or "не указан"
            return "✅ Команды обновлены", [f"Чат: {chat_id}"]

        if message.startswith("Monthly analytics report scheduler started:"):
            hour = _extract_value(message, "hour") or "?"
            minute = _extract_value(message, "minute") or "0"
            return "✅ Месячный отчет включен", [f"Время: {_format_time(hour, minute)}"]

        if message.startswith("Daily financial pulse scheduler started:"):
            hour = _extract_value(message, "hour") or "?"
            minute = _extract_value(message, "minute") or "0"
            return "✅ Финансовый пульс включен", [f"Время: {_format_time(hour, minute)}"]

        if message.startswith("Monthly analytics report sent:"):
            sheet_name = _extract_value(message, "sheet_name") or "месяц не указан"
            return "📊 Месячный отчет отправлен", [f"Период: {sheet_name}"]

        if message.startswith("Daily financial pulse sent:"):
            sheet_name = _extract_value(message, "sheet_name") or "месяц не указан"
            return "📊 Финансовый пульс отправлен", [f"Период: {sheet_name}"]

        if message.startswith("Health check failed:"):
            details = message.partition(":")[2].strip()
            return "❌ Система требует внимания", [f"Проблема: {details}"]

        if message.startswith("Health check recovered:"):
            details = message.partition(":")[2].strip()
            return "✅ Система восстановилась", [f"Детали: {details}"]

        if message.startswith("Shortcut operation processed:"):
            return "✅ Операция обработана", [f"Детали: {_humanize_key_values(message)}"]

        if message.startswith("Shortcut operation validation failed:"):
            return "❌ Операция не прошла проверку", [f"Детали: {_humanize_key_values(message)}"]

        if message.startswith("Google Sheets request failed; retrying:"):
            operation = (
                _extract_between(message, "operation=", " attempt=")
                or _extract_value(message, "operation")
                or "неизвестная операция"
            )
            attempt = _extract_value(message, "attempt") or "?"
            error = _extract_tail_value(message, "error") or "нет деталей"
            return "⚠️ Google Sheets временно недоступен", [
                "Что сломалось: Google Sheets не ответил.",
                f"Где: {_readable_google_operation(operation)}",
                f"Попытка: {attempt}",
                "Что делает бот: повторит запрос сам.",
                "Что делать тебе: ничего, если это единичное сообщение.",
                f"Техдетали: {_shorten_text(error, 220)}",
            ]

        if message.startswith("Google Sheets request failed:"):
            operation = message.rsplit(":", 1)[-1].strip() or "неизвестная операция"
            return "❌ Google Sheets не ответил", [
                "Что сломалось: бот не смог выполнить запрос к таблице.",
                f"Где: {_readable_google_operation(operation)}",
                "Что делать: если повторяется, проверить доступ к Google Sheets и интернет на сервере.",
            ]

        if message.startswith("No error handlers are registered"):
            if _is_network_exception(record):
                return "❌ Telegram временно не ответил", [
                    "Что сломалось: бот не смог завершить сетевой запрос к Telegram.",
                    "Где: отправка или получение сообщения Telegram.",
                    "Что делать: обычно проходит само; если повторяется, проверить интернет сервера и доступ к Telegram.",
                    f"Техдетали: {_format_exception_summary(record)}",
                ]
            return "❌ Ошибка Telegram-бота", [
                "Что сломалось: Telegram-библиотека поймала исключение без отдельного обработчика.",
                "Что делать: посмотри техдетали ниже или пришли скрин.",
                f"Техдетали: {_format_exception_summary(record)}",
            ]

        if record.levelno >= logging.ERROR:
            return "❌ Ошибка", [f"Событие: {message}"]

        if record.levelno >= logging.WARNING:
            return "⚠️ Обратить внимание", [f"Событие: {message}"]

        return "ℹ️ Событие", [message]


class MaxLevelFilter(logging.Filter):
    def __init__(self, max_level: int) -> None:
        super().__init__()
        self.max_level = max_level

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno <= self.max_level


class RoutineInfoFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno != logging.INFO:
            return True

        message = record.getMessage()
        return not any(
            message == prefix or message.startswith(prefix)
            for prefix in SUPPRESSED_INFO_MESSAGE_PREFIXES
        )


class TelegramLogHandler(logging.Handler):
    def __init__(
        self,
        bot_token: str,
        chat_id: int,
        project_name: str,
        message_thread_id: int | None = None,
    ) -> None:
        super().__init__()
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.project_name = project_name
        self.message_thread_id = message_thread_id

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record)
            if len(text) > TELEGRAM_MESSAGE_LIMIT:
                text = text[: TELEGRAM_MESSAGE_LIMIT - 3] + "..."

            payload = {
                "chat_id": self.chat_id,
                "text": text,
                "disable_web_page_preview": True,
            }
            if self.message_thread_id is not None:
                payload["message_thread_id"] = self.message_thread_id

            data = json.dumps(payload).encode("utf-8")
            telegram_request = request.Request(
                f"https://api.telegram.org/bot{self.bot_token}/sendMessage",
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            request.urlopen(telegram_request, timeout=8).read()
        except Exception:
            # Logging must never break the bot itself.
            pass


def setup_telegram_logging(settings) -> None:
    if not getattr(settings, "log_telegram_enabled", False):
        return

    bot_token = settings.log_telegram_bot_token or settings.telegram_bot_token
    chat_id = settings.log_telegram_chat_id
    if not bot_token or chat_id is None:
        return

    root_logger = logging.getLogger()
    if any(getattr(handler, "_telegram_project_logs", False) for handler in root_logger.handlers):
        return

    project_name = getattr(settings, "project_name", "project")
    formatter = HumanReadableTelegramFormatter(project_name)

    if settings.log_telegram_bot_thread_id is not None:
        bot_handler = TelegramLogHandler(
            bot_token=bot_token,
            chat_id=chat_id,
            project_name=project_name,
            message_thread_id=settings.log_telegram_bot_thread_id,
        )
        bot_handler.setLevel(logging.INFO)
        bot_handler.addFilter(MaxLevelFilter(logging.WARNING))
        bot_handler.addFilter(RoutineInfoFilter())
        bot_handler.setFormatter(formatter)
        bot_handler._telegram_project_logs = True
        root_logger.addHandler(bot_handler)

    if settings.log_telegram_error_thread_id is not None:
        error_handler = TelegramLogHandler(
            bot_token=bot_token,
            chat_id=chat_id,
            project_name=project_name,
            message_thread_id=settings.log_telegram_error_thread_id,
        )
        error_handler.setLevel(logging.ERROR)
        error_handler.setFormatter(formatter)
        error_handler._telegram_project_logs = True
        root_logger.addHandler(error_handler)


def _extract_value(message: str, key: str) -> str | None:
    marker = f"{key}="
    if marker not in message:
        return None

    value = message.split(marker, 1)[1].split()[0].strip(",")
    return value or None


def _extract_tail_value(message: str, key: str) -> str | None:
    marker = f"{key}="
    if marker not in message:
        return None
    return message.split(marker, 1)[1].strip() or None


def _extract_between(message: str, start: str, end: str) -> str | None:
    if start not in message:
        return None
    value = message.split(start, 1)[1]
    if end in value:
        value = value.split(end, 1)[0]
    value = value.strip()
    return value or None


def _details_include_error_summary(details: list[str]) -> bool:
    return any(
        line.startswith("Техдетали:")
        or line.startswith("Ошибка:")
        or line.startswith("Детали:")
        for line in details
    )


def _is_network_exception(record: logging.LogRecord) -> bool:
    exc_info = _get_exc_info_tuple(record)
    if exc_info is None:
        return False
    error_type, error, _ = exc_info
    combined = f"{error_type.__name__} {error} {type(getattr(error, '__cause__', None)).__name__}"
    return any(
        marker in combined
        for marker in (
            "NetworkError",
            "ReadError",
            "ConnectError",
            "Timeout",
            "TimedOut",
        )
    )


def _format_exception_summary(record: logging.LogRecord) -> str:
    exc_info = _get_exc_info_tuple(record)
    if exc_info is None:
        return "нет деталей"

    error_type, error, _ = exc_info
    text = str(error).strip()
    cause = getattr(error, "__cause__", None)
    if cause is not None:
        cause_text = str(cause).strip()
        cause_type = type(cause).__name__
        if cause_text:
            text = f"{text}; причина: {cause_type}: {cause_text}" if text else f"{cause_type}: {cause_text}"
        elif not text:
            text = cause_type
    return _shorten_text(f"{error_type.__name__}: {text}" if text else error_type.__name__, 260)


def _get_exc_info_tuple(record: logging.LogRecord):
    exc_info = record.exc_info
    if not isinstance(exc_info, tuple) or len(exc_info) != 3:
        return None
    return exc_info


def _readable_google_operation(operation: str) -> str:
    return {
        "list worksheets": "получение списка листов Google Sheets",
        "read operations": "чтение операций из таблицы",
        "read values": "чтение данных из таблицы",
        "update values": "запись данных в таблицу",
        "update operation row": "запись новой операции",
        "apply sheet template": "оформление таблицы",
        "format operation row": "окраска строки операции",
        "format status cell": "обновление статуса строки",
    }.get(operation, operation)


def _shorten_text(text: str, limit: int) -> str:
    normalized = " ".join(str(text).split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3] + "..."


def _format_time(hour: str, minute: str) -> str:
    try:
        return f"{int(hour):02d}:{int(minute):02d}"
    except ValueError:
        return f"{hour}:{minute}"


def _readable_storage_type(storage_type: str) -> str:
    return {
        "google_sheets": "Google Sheets",
        "local_excel": "локальный Excel",
        "excel": "локальный Excel",
    }.get(storage_type, storage_type)


def _format_project_title(project_name: str) -> str:
    raw_name = (project_name or "project").strip()
    if not raw_name:
        return "Project"

    if " " in raw_name or any(character.isupper() for character in raw_name):
        return raw_name

    words = raw_name.replace("_", "-").split("-")
    return " ".join(word.capitalize() for word in words if word)


def _humanize_key_values(message: str) -> str:
    _, _, payload = message.partition(":")
    replacements = {
        "sheet_name": "лист",
        "row_number": "строка",
        "operation_number": "операция",
        "sent": "уведомлений",
        "error": "ошибка",
        "status": "статус",
    }
    for raw_key, readable_key in replacements.items():
        payload = payload.replace(f"{raw_key}=", f"{readable_key}=")
    return payload.strip() or message
