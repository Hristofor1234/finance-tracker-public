import calendar
from datetime import date


MONTHS = [
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
]


def get_previous_month_name(today: date | None = None) -> str:
    current_date = today or date.today()
    previous_month_index = current_date.month - 2

    if previous_month_index < 0:
        previous_month_index = 11

    return MONTHS[previous_month_index]


def normalize_month_name(value: str) -> str:
    cleaned_value = value.strip().lower()

    for month in MONTHS:
        if month.lower() == cleaned_value:
            return month

    raise ValueError(f"Неизвестный месяц: {value}")


def get_month_number(sheet_name: str) -> int:
    normalized_month = normalize_month_name(sheet_name)
    return MONTHS.index(normalized_month) + 1


def get_days_in_month(sheet_name: str, year: int | None = None) -> int:
    report_year = year or date.today().year
    month_number = get_month_number(sheet_name)
    return calendar.monthrange(report_year, month_number)[1]


def format_report_month_for_hashtag(sheet_name: str) -> str:
    return sheet_name.strip().lower()


def format_money(value: float) -> str:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        number = 0

    return f"{number:,}".replace(",", " ")


class ReportService:
    def __init__(self, storage) -> None:
        self.storage = storage

    def build_monthly_report(self, sheet_name: str) -> dict[str, float]:
        operations = self.storage.read_operations(sheet_name)

        report = {
            "Фактический доход": 0.0,
            "Обязательные расходы": 0.0,
            "Необязательные расходы": 0.0,
            "Накопления": 0.0,
            "Остаток после обязательных": 0.0,
            "Дневной лимит": 0.0,
        }

        for operation in operations:
            operation_type = str(operation.get("Тип операции", "")).strip()
            required = str(operation.get("Обязательный", "")).strip()
            fact = self._parse_number(operation.get("Факт", 0))

            if operation_type == "Доход":
                report["Фактический доход"] += fact
            elif operation_type == "Расход" and required == "Да":
                report["Обязательные расходы"] += fact
            elif operation_type == "Расход" and required == "Нет":
                report["Необязательные расходы"] += fact
            elif operation_type == "Накопление":
                report["Накопления"] += fact

        report["Остаток после обязательных"] = (
            report["Фактический доход"] - report["Обязательные расходы"]
        )

        days_in_month = get_days_in_month(sheet_name)
        report["Дневной лимит"] = (
            report["Остаток после обязательных"] - report["Накопления"]
        ) / days_in_month

        return report

    def save_monthly_report(self, sheet_name: str, report_data: dict[str, float]) -> None:
        self.storage.write_monthly_report(sheet_name, report_data)

    @staticmethod
    def format_report_message(sheet_name: str, report_data: dict[str, float]) -> str:
        month_for_hashtag = format_report_month_for_hashtag(sheet_name)

        return (
            f"#отчет за {month_for_hashtag}\n\n"
            f"Фактический доход: {format_money(report_data.get('Фактический доход', 0))}\n"
            f"Обязательные расходы: {format_money(report_data.get('Обязательные расходы', 0))}\n"
            f"Необязательные расходы: {format_money(report_data.get('Необязательные расходы', 0))}\n"
            f"Накопления: {format_money(report_data.get('Накопления', 0))}\n"
            f"Остаток после обязательных: {format_money(report_data.get('Остаток после обязательных', 0))}\n"
            f"Дневной лимит: {format_money(report_data.get('Дневной лимит', 0))}"
        )

    @staticmethod
    def _parse_number(value) -> float:
        if value is None:
            return 0.0

        cleaned_value = str(value)
        cleaned_value = cleaned_value.replace("\u00a0", "")
        cleaned_value = cleaned_value.replace(" ", "")
        cleaned_value = cleaned_value.replace(",", ".")
        cleaned_value = cleaned_value.strip()

        if not cleaned_value:
            return 0.0

        try:
            return float(cleaned_value)
        except ValueError:
            return 0.0
