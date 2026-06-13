from dataclasses import dataclass
from pathlib import Path
import os

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    excel_file_path: Path
    default_sheet_name: str
    api_token: str | None = None
    shortcut_watcher_enabled: bool = True
    shortcut_watcher_interval_seconds: int = 30

    storage_type: str = "local_excel"
    google_sheet_id: str | None = None
    google_credentials_path: Path | None = None

    telegram_bot_token: str | None = None
    allowed_telegram_user_ids: str | None = None
    project_name: str = "finance-tracker"
    log_telegram_enabled: bool = False
    log_telegram_bot_token: str | None = None
    log_telegram_chat_id: int | None = None
    log_telegram_error_thread_id: int | None = None
    log_telegram_bot_thread_id: int | None = None
    health_monitor_enabled: bool = True
    health_monitor_interval_seconds: int = 300
    health_monitor_api_url: str | None = "http://finance-tracker-api:8000/docs"
    monthly_report_enabled: bool = True
    monthly_report_hour: int = 9
    monthly_report_minute: int = 0
    daily_pulse_enabled: bool = True
    daily_pulse_hour: int = 10
    daily_pulse_minute: int = 0
    analytics_telegram_chat_id: int | None = None
    analytics_telegram_thread_id: int | None = None
    request_telegram_thread_id: int | None = None


def _resolve_path(value: str | None) -> Path | None:
    if not value:
        return None

    path = Path(value)

    if path.is_absolute():
        return path

    return PROJECT_ROOT / path


def load_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env")

    excel_file_path = os.getenv("EXCEL_FILE_PATH")
    default_sheet_name = os.getenv("DEFAULT_SHEET_NAME")
    api_token = os.getenv("API_TOKEN")
    shortcut_watcher_enabled = os.getenv("SHORTCUT_WATCHER_ENABLED", "true")
    shortcut_watcher_interval_seconds = os.getenv(
        "SHORTCUT_WATCHER_INTERVAL_SECONDS",
        "30",
    )

    storage_type = os.getenv("STORAGE_TYPE", "local_excel").strip().lower()
    google_sheet_id = os.getenv("GOOGLE_SHEET_ID")
    google_credentials_path = os.getenv("GOOGLE_CREDENTIALS_PATH")

    telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    allowed_telegram_user_ids = os.getenv("ALLOWED_TELEGRAM_USER_IDS")
    project_name = os.getenv("PROJECT_NAME", "finance-tracker").strip() or "finance-tracker"
    log_telegram_enabled = os.getenv("LOG_TELEGRAM_ENABLED", "false")
    log_telegram_bot_token = os.getenv("LOG_TELEGRAM_BOT_TOKEN")
    log_telegram_chat_id = os.getenv("LOG_TELEGRAM_CHAT_ID")
    log_telegram_error_thread_id = os.getenv("LOG_TELEGRAM_ERROR_THREAD_ID")
    log_telegram_bot_thread_id = os.getenv("LOG_TELEGRAM_BOT_THREAD_ID")
    health_monitor_enabled = os.getenv("HEALTH_MONITOR_ENABLED", "true")
    health_monitor_interval_seconds = os.getenv("HEALTH_MONITOR_INTERVAL_SECONDS", "300")
    health_monitor_api_url = os.getenv(
        "HEALTH_MONITOR_API_URL",
        "http://finance-tracker-api:8000/docs",
    ).strip()
    monthly_report_enabled = os.getenv("MONTHLY_REPORT_ENABLED", "true")
    monthly_report_hour = os.getenv("MONTHLY_REPORT_HOUR", "9")
    monthly_report_minute = os.getenv("MONTHLY_REPORT_MINUTE", "0")
    daily_pulse_enabled = os.getenv("DAILY_PULSE_ENABLED", "true")
    daily_pulse_hour = os.getenv("DAILY_PULSE_HOUR", "10")
    daily_pulse_minute = os.getenv("DAILY_PULSE_MINUTE", "0")
    analytics_telegram_chat_id = os.getenv("ANALYTICS_TELEGRAM_CHAT_ID")
    analytics_telegram_thread_id = os.getenv("ANALYTICS_TELEGRAM_THREAD_ID")
    request_telegram_thread_id = os.getenv("REQUEST_TELEGRAM_THREAD_ID")

    if not excel_file_path:
        raise ValueError("EXCEL_FILE_PATH is not set in .env")

    if not default_sheet_name:
        raise ValueError("DEFAULT_SHEET_NAME is not set in .env")

    return Settings(
        excel_file_path=_resolve_path(excel_file_path),
        default_sheet_name=default_sheet_name,
        api_token=api_token,
        shortcut_watcher_enabled=_parse_bool(
            shortcut_watcher_enabled,
            "SHORTCUT_WATCHER_ENABLED",
        ),
        shortcut_watcher_interval_seconds=_parse_positive_int(
            shortcut_watcher_interval_seconds,
            "SHORTCUT_WATCHER_INTERVAL_SECONDS",
        ),
        storage_type=storage_type,
        google_sheet_id=google_sheet_id,
        google_credentials_path=_resolve_path(google_credentials_path),
        telegram_bot_token=telegram_bot_token,
        allowed_telegram_user_ids=allowed_telegram_user_ids,
        project_name=project_name,
        log_telegram_enabled=_parse_bool(
            log_telegram_enabled,
            "LOG_TELEGRAM_ENABLED",
        ),
        log_telegram_bot_token=log_telegram_bot_token,
        log_telegram_chat_id=_parse_optional_int(
            log_telegram_chat_id,
            "LOG_TELEGRAM_CHAT_ID",
        ),
        log_telegram_error_thread_id=_parse_optional_int(
            log_telegram_error_thread_id,
            "LOG_TELEGRAM_ERROR_THREAD_ID",
        ),
        log_telegram_bot_thread_id=_parse_optional_int(
            log_telegram_bot_thread_id,
            "LOG_TELEGRAM_BOT_THREAD_ID",
        ),
        health_monitor_enabled=_parse_bool(
            health_monitor_enabled,
            "HEALTH_MONITOR_ENABLED",
        ),
        health_monitor_interval_seconds=_parse_positive_int(
            health_monitor_interval_seconds,
            "HEALTH_MONITOR_INTERVAL_SECONDS",
        ),
        health_monitor_api_url=health_monitor_api_url or None,
        monthly_report_enabled=_parse_bool(
            monthly_report_enabled,
            "MONTHLY_REPORT_ENABLED",
        ),
        monthly_report_hour=_parse_hour(monthly_report_hour, "MONTHLY_REPORT_HOUR"),
        monthly_report_minute=_parse_minute(monthly_report_minute, "MONTHLY_REPORT_MINUTE"),
        daily_pulse_enabled=_parse_bool(
            daily_pulse_enabled,
            "DAILY_PULSE_ENABLED",
        ),
        daily_pulse_hour=_parse_hour(daily_pulse_hour, "DAILY_PULSE_HOUR"),
        daily_pulse_minute=_parse_minute(daily_pulse_minute, "DAILY_PULSE_MINUTE"),
        analytics_telegram_chat_id=_parse_optional_int(
            analytics_telegram_chat_id,
            "ANALYTICS_TELEGRAM_CHAT_ID",
        ),
        analytics_telegram_thread_id=_parse_optional_int(
            analytics_telegram_thread_id,
            "ANALYTICS_TELEGRAM_THREAD_ID",
        ),
        request_telegram_thread_id=_parse_optional_int(
            request_telegram_thread_id,
            "REQUEST_TELEGRAM_THREAD_ID",
        ),
    )


def _parse_bool(value: str, field_name: str) -> bool:
    normalized_value = value.strip().lower()
    if normalized_value in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized_value in {"0", "false", "no", "n", "off"}:
        return False
    raise ValueError(f"{field_name} must be a boolean value")


def _parse_positive_int(value: str, field_name: str) -> int:
    try:
        number = int(value.strip())
    except ValueError as error:
        raise ValueError(f"{field_name} must be a positive integer") from error

    if number <= 0:
        raise ValueError(f"{field_name} must be a positive integer")
    return number


def _parse_optional_int(value: str | None, field_name: str) -> int | None:
    if value is None or not value.strip():
        return None

    try:
        return int(value.strip())
    except ValueError as error:
        raise ValueError(f"{field_name} must be an integer") from error


def _parse_hour(value: str, field_name: str) -> int:
    number = _parse_int(value, field_name)
    if not 0 <= number <= 23:
        raise ValueError(f"{field_name} must be between 0 and 23")
    return number


def _parse_minute(value: str, field_name: str) -> int:
    number = _parse_int(value, field_name)
    if not 0 <= number <= 59:
        raise ValueError(f"{field_name} must be between 0 and 59")
    return number


def _parse_int(value: str, field_name: str) -> int:
    try:
        return int(value.strip())
    except ValueError as error:
        raise ValueError(f"{field_name} must be an integer") from error
