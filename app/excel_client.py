import logging
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from app.models import FinanceOperation


logger = logging.getLogger(__name__)


OPERATION_HEADERS = [
    "№",
    "Дата",
    "Месяц",
    "Тип операции",
    "Категория",
    "Название",
    "План",
    "Факт",
    "Обязательный",
    "Постоянный",
    "Оплачено",
    "Способ оплаты",
    "Комментарий",
]

SUMMARY_HEADERS = {
    "O1": "Показатель",
    "P1": "Значение",
}

DATE_FORMAT = "DD.MM.YYYY"
NUMBER_FORMAT = "# ##0"
TEMPLATE_MAX_ROW = 1000

HEADER_FILL = PatternFill("solid", fgColor="FF9900")
GREEN_FILL = PatternFill("solid", fgColor="22E600")
RED_FILL = PatternFill("solid", fgColor="C00000")
BLACK_FILL = PatternFill("solid", fgColor="000000")
WHITE_FONT = Font(color="FFFFFF")
HEADER_FONT = Font(bold=False, color="000000")
THIN_GRAY_SIDE = Side(style="thin", color="D9D9D9")
GRID_BORDER = Border(
    left=THIN_GRAY_SIDE,
    right=THIN_GRAY_SIDE,
    top=THIN_GRAY_SIDE,
    bottom=THIN_GRAY_SIDE,
)

COLUMN_WIDTHS = {
    "A": 5,
    "B": 13,
    "C": 12,
    "D": 16,
    "E": 17,
    "F": 22,
    "G": 14,
    "H": 14,
    "I": 15,
    "J": 15,
    "K": 15,
    "L": 17,
    "M": 32,
    "N": 4,
    "O": 16,
    "P": 16,
}


class LocalExcelClient:
    def __init__(self, file_path: Path) -> None:
        self.file_path = file_path

    def prepare_sheet(self, sheet_name: str) -> None:
        workbook = self._load_or_create_workbook()
        sheet = self._get_or_create_sheet(workbook, sheet_name)
        logger.info("Excel sheet selected: %s", sheet.title)

        self._ensure_operation_headers(sheet)
        self._ensure_summary_headers(sheet)
        self._apply_sheet_template(sheet)

        workbook.save(self.file_path)
        logger.info("Workbook saved successfully: %s", self.file_path)

    def add_operation(self, sheet_name: str, operation: FinanceOperation) -> int:
        workbook = self._load_or_create_workbook()
        sheet = self._get_or_create_sheet(workbook, sheet_name)
        logger.info("Excel sheet selected: %s", sheet.title)

        self._ensure_operation_headers(sheet)
        self._ensure_summary_headers(sheet)
        self._apply_sheet_template(sheet)

        next_number = self._get_next_operation_number(sheet)
        next_row = self._get_next_operation_row(sheet)
        logger.info("Next operation number determined: next_number=%s", next_number)
        logger.info("Next operation row determined: next_row=%s", next_row)

        values = [
            next_number,
            operation.operation_date,
            operation.month_name,
            operation.operation_type,
            operation.category,
            operation.name,
            operation.plan,
            operation.fact,
            operation.required,
            operation.recurring,
            operation.paid,
            operation.payment_method,
            operation.comment,
        ]

        for column_index, value in enumerate(values, start=1):
            sheet.cell(row=next_row, column=column_index, value=value)

        sheet.cell(row=next_row, column=2).number_format = DATE_FORMAT
        sheet.cell(row=next_row, column=7).number_format = NUMBER_FORMAT
        sheet.cell(row=next_row, column=8).number_format = NUMBER_FORMAT
        self._apply_operation_row_style(sheet, next_row)

        workbook.save(self.file_path)
        logger.info("Workbook saved successfully: %s", self.file_path)
        return next_number

    def _load_or_create_workbook(self) -> Workbook:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)

        if self.file_path.exists():
            logger.info("Opening existing workbook: %s", self.file_path)
            return load_workbook(self.file_path)

        logger.info("Creating new workbook: %s", self.file_path)
        workbook = Workbook()
        default_sheet = workbook.active
        workbook.remove(default_sheet)
        return workbook

    @staticmethod
    def _get_or_create_sheet(workbook: Workbook, sheet_name: str) -> Worksheet:
        if sheet_name in workbook.sheetnames:
            return workbook[sheet_name]
        return workbook.create_sheet(title=sheet_name)

    @staticmethod
    def _ensure_operation_headers(sheet: Worksheet) -> None:
        for column_index, header in enumerate(OPERATION_HEADERS, start=1):
            sheet.cell(row=1, column=column_index, value=header)

    @staticmethod
    def _ensure_summary_headers(sheet: Worksheet) -> None:
        for cell_address, header in SUMMARY_HEADERS.items():
            if sheet[cell_address].value is None:
                sheet[cell_address] = header

    @staticmethod
    def _apply_sheet_template(sheet: Worksheet) -> None:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = "A1:M1"

        for column_letter, width in COLUMN_WIDTHS.items():
            sheet.column_dimensions[column_letter].width = width

        for column_index in range(1, len(OPERATION_HEADERS) + 1):
            cell = sheet.cell(row=1, column=column_index)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = Alignment(horizontal="left", vertical="center")
            cell.border = GRID_BORDER

        for row in range(2, max(sheet.max_row, 2) + 1):
            LocalExcelClient._apply_operation_row_style(sheet, row)

        for column_index in range(1, len(OPERATION_HEADERS) + 1):
            for row in range(2, min(max(sheet.max_row, 20), TEMPLATE_MAX_ROW) + 1):
                sheet.cell(row=row, column=column_index).border = GRID_BORDER

        LocalExcelClient._apply_data_validations(sheet)

    @staticmethod
    def _apply_operation_row_style(sheet: Worksheet, row: int) -> None:
        for column_index in range(1, len(OPERATION_HEADERS) + 1):
            cell = sheet.cell(row=row, column=column_index)
            cell.border = GRID_BORDER
            cell.alignment = Alignment(horizontal="left", vertical="center")

        sheet.cell(row=row, column=1).alignment = Alignment(horizontal="right")
        sheet.cell(row=row, column=2).number_format = DATE_FORMAT
        sheet.cell(row=row, column=7).number_format = NUMBER_FORMAT
        sheet.cell(row=row, column=8).number_format = NUMBER_FORMAT
        LocalExcelClient._apply_value_styles(sheet, row)

    @staticmethod
    def _apply_value_styles(sheet: Worksheet, row: int) -> None:
        operation_type_cell = sheet.cell(row=row, column=4)
        if operation_type_cell.value == "Доход":
            operation_type_cell.fill = GREEN_FILL
            operation_type_cell.font = Font(color="000000")
        elif operation_type_cell.value == "Накопление":
            operation_type_cell.fill = GREEN_FILL
            operation_type_cell.font = Font(color="000000")
        elif operation_type_cell.value == "Расход":
            operation_type_cell.fill = RED_FILL
            operation_type_cell.font = WHITE_FONT

        for column_index in (9, 10, 11):
            cell = sheet.cell(row=row, column=column_index)
            if cell.value == "Да":
                cell.fill = GREEN_FILL
                cell.font = Font(color="000000")
            elif cell.value == "Нет":
                cell.fill = RED_FILL
                cell.font = WHITE_FONT

        payment_method_cell = sheet.cell(row=row, column=12)
        if payment_method_cell.value == "Наличка":
            payment_method_cell.fill = BLACK_FILL
            payment_method_cell.font = WHITE_FONT

    @staticmethod
    def _apply_data_validations(sheet: Worksheet) -> None:
        LocalExcelClient._replace_list_validation(
            sheet,
            '"Доход,Расход,Накопление"',
            f"D2:D{TEMPLATE_MAX_ROW}",
        )
        LocalExcelClient._replace_list_validation(
            sheet,
            '"Да,Нет"',
            f"I2:K{TEMPLATE_MAX_ROW}",
        )
        LocalExcelClient._replace_list_validation(
            sheet,
            '"Kaspi,Наличка,Карта,Другое"',
            f"L2:L{TEMPLATE_MAX_ROW}",
        )

    @staticmethod
    def _replace_list_validation(sheet: Worksheet, formula: str, cell_range: str) -> None:
        existing_validations = list(sheet.data_validations.dataValidation)
        sheet.data_validations.dataValidation = [
            validation
            for validation in existing_validations
            if not (
                validation.type == "list"
                and cell_range in str(validation.sqref)
            )
        ]

        validation = DataValidation(type="list", formula1=formula, allow_blank=True)
        sheet.add_data_validation(validation)
        validation.add(cell_range)

    @staticmethod
    def _get_next_operation_number(sheet: Worksheet) -> int:
        max_number = 0

        for row in range(2, sheet.max_row + 1):
            value = sheet.cell(row=row, column=1).value
            if isinstance(value, int):
                max_number = max(max_number, value)
            elif isinstance(value, float) and value.is_integer():
                max_number = max(max_number, int(value))
            elif isinstance(value, str) and value.strip().isdigit():
                max_number = max(max_number, int(value.strip()))

        return max_number + 1

    @staticmethod
    def _get_next_operation_row(sheet: Worksheet) -> int:
        last_filled_row = 1

        for row in range(2, sheet.max_row + 1):
            has_operation_data = any(
                sheet.cell(row=row, column=column_index).value is not None
                for column_index in range(1, len(OPERATION_HEADERS) + 1)
            )
            if has_operation_data:
                last_filled_row = row

        return last_filled_row + 1
