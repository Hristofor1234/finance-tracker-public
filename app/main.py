from datetime import date

from app.config import load_settings
from app.excel_client import LocalExcelClient
from app.models import FinanceOperation
from app.services import FinanceService


def main() -> None:
    settings = load_settings()

    operation = FinanceOperation(
        operation_date=date.today(),
        operation_type="Расход",
        category="Еда",
        name="Кофе",
        plan=0,
        fact=1200,
        required="Нет",
        recurring="Нет",
        paid="Да",
        payment_method="Kaspi",
        comment="Тестовая операция",
    )

    excel_client = LocalExcelClient(settings.excel_file_path)
    finance_service = FinanceService(excel_client, settings.default_sheet_name)
    operation_number = finance_service.add_operation(operation)

    print(
        f"Операция #{operation_number} добавлена на лист "
        f"'{settings.default_sheet_name}' в файл {settings.excel_file_path}"
    )


if __name__ == "__main__":
    main()
