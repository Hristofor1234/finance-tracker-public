import logging
from pathlib import Path
import socket
import time
from typing import Any

import gspread
from gspread.exceptions import APIError, WorksheetNotFound
from requests.exceptions import RequestException

from app.excel_client import OPERATION_HEADERS
from app.models import FinanceOperation


logger = logging.getLogger(__name__)

GOOGLE_SOCKET_TIMEOUT_SECONDS = 20
GOOGLE_RETRY_ATTEMPTS = 4
GOOGLE_RETRY_BASE_DELAY_SECONDS = 2
SHORTCUT_STATUS_HEADER = "Статус сервера"

socket.setdefaulttimeout(GOOGLE_SOCKET_TIMEOUT_SECONDS)


class GoogleSheetsClient:
    def __init__(self, sheet_id: str, credentials_path: Path) -> None:
        if not sheet_id:
            raise ValueError("GOOGLE_SHEET_ID is not set")

        if not credentials_path:
            raise ValueError("GOOGLE_CREDENTIALS_PATH is not set")

        if not credentials_path.exists():
            raise FileNotFoundError(f"Google credentials file not found: {credentials_path}")

        self.sheet_id = sheet_id
        self.credentials_path = credentials_path
        self._client = None
        self._spreadsheet = None
        self._formatted_sheet_titles: set[str] = set()

    def add_operation(self, sheet_name: str, operation: FinanceOperation) -> int:
        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)

        self._ensure_operation_headers(worksheet)
        self.apply_sheet_template(sheet_name)

        next_number = self._get_next_operation_number(worksheet)
        next_row = self._get_next_operation_row(worksheet)

        values = [
            next_number,
            operation.operation_date.strftime("%d.%m.%Y"),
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

        self._with_google_retry(
            "update operation row",
            lambda: worksheet.update(
                values=[values],
                range_name=f"A{next_row}:M{next_row}",
                value_input_option="USER_ENTERED",
            ),
        )

        self._format_operation_row(
            worksheet=worksheet,
            row_number=next_row,
            operation_type=operation.operation_type,
        )

        return next_number

    def read_operations(self, sheet_name: str) -> list[dict[str, Any]]:
        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)

        rows = self._with_google_retry(
            "read operations",
            lambda: worksheet.get("A:M"),
        )

        if not rows or len(rows) < 2:
            return []

        headers = rows[0]
        operations = []

        for row in rows[1:]:
            if not any(str(cell).strip() for cell in row):
                continue

            normalized_row = row + [""] * (len(headers) - len(row))
            operations.append(dict(zip(headers, normalized_row)))

        return operations

    def list_sheet_titles(self) -> list[str]:
        spreadsheet = self._open_spreadsheet()
        worksheets = self._with_google_retry(
            "list worksheets",
            spreadsheet.worksheets,
        )
        return [worksheet.title for worksheet in worksheets]

    def read_values(self, sheet_name: str, cell_range: str) -> list[list[Any]]:
        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)
        return self._with_google_retry(
            f"read values {cell_range}",
            lambda: worksheet.get(cell_range),
        )

    def update_values(
        self,
        sheet_name: str,
        cell_range: str,
        values: list[list[Any]],
    ) -> None:
        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)
        self._with_google_retry(
            f"update values {cell_range}",
            lambda: worksheet.update(
                values=values,
                range_name=cell_range,
                value_input_option="USER_ENTERED",
            ),
        )

    def write_monthly_report(self, sheet_name: str, report_data: dict[str, float]) -> None:
        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)

        values = [
            ["Показатель", "Значение"],
            ["Фактический доход", self._format_money(report_data.get("Фактический доход", 0))],
            ["Обязательные расходы", self._format_money(report_data.get("Обязательные расходы", 0))],
            ["Необязательные расходы", self._format_money(report_data.get("Необязательные расходы", 0))],
            ["Накопления", self._format_money(report_data.get("Накопления", 0))],
            ["Остаток после обязательных", self._format_money(report_data.get("Остаток после обязательных", 0))],
            ["Дневной лимит", self._format_money(report_data.get("Дневной лимит", 0))],
        ]

        self._with_google_retry(
            "write monthly report",
            lambda: worksheet.update(
                values=values,
                range_name="O1:P7",
                value_input_option="USER_ENTERED",
            ),
        )

    def apply_sheet_template(self, sheet_name: str) -> None:
        if sheet_name in self._formatted_sheet_titles:
            return

        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)
        headers = OPERATION_HEADERS + [SHORTCUT_STATUS_HEADER]

        self._with_google_retry(
            "write full operation headers",
            lambda: worksheet.update(
                values=[headers],
                range_name="A1:N1",
                value_input_option="USER_ENTERED",
            ),
        )

        self._with_google_retry(
            "format operation header",
            lambda: worksheet.format(
                "A1:N1",
                {
                    "backgroundColor": _hex_color("1F2937"),
                    "horizontalAlignment": "CENTER",
                    "verticalAlignment": "MIDDLE",
                    "textFormat": {
                        "bold": True,
                        "foregroundColor": _hex_color("FFFFFF"),
                        "fontSize": 10,
                    },
                    "wrapStrategy": "WRAP",
                },
            ),
        )

        self._with_google_retry(
            "format operation body",
            lambda: worksheet.format(
                "A2:N1000",
                {
                    "verticalAlignment": "MIDDLE",
                    "textFormat": {
                        "fontSize": 10,
                        "foregroundColor": _hex_color("111827"),
                    },
                    "wrapStrategy": "WRAP",
                },
            ),
        )

        requests = [
            {
                "updateSheetProperties": {
                    "properties": {
                        "sheetId": worksheet.id,
                        "gridProperties": {
                            "frozenRowCount": 1,
                            "hideGridlines": False,
                        },
                    },
                    "fields": "gridProperties(frozenRowCount,hideGridlines)",
                },
            },
            {
                "setBasicFilter": {
                    "filter": {
                        "range": {
                            "sheetId": worksheet.id,
                            "startRowIndex": 0,
                            "startColumnIndex": 0,
                            "endColumnIndex": 14,
                        },
                    },
                },
            },
        ]
        requests.extend(_build_row_height_requests(worksheet.id))
        requests.extend(_build_column_width_requests(worksheet.id))
        requests.extend(_build_table_polish_requests(worksheet.id))

        self._with_google_retry(
            "apply sheet template",
            lambda: spreadsheet.batch_update({"requests": requests}),
        )
        self._formatted_sheet_titles.add(sheet_name)

    def format_operation_row(
        self,
        sheet_name: str,
        row_number: int,
        operation_type: str,
        status: str | None = None,
    ) -> None:
        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)
        self._format_operation_row(
            worksheet=worksheet,
            row_number=row_number,
            operation_type=operation_type,
        )
        if status is not None:
            self.format_status_cell(sheet_name, row_number, status)

    def format_status_cell(
        self,
        sheet_name: str,
        row_number: int,
        status: str,
    ) -> None:
        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)
        background_color, foreground_color = _get_status_colors(status)

        self._with_google_retry(
            "format status cell",
            lambda: worksheet.format(
                f"N{row_number}:N{row_number}",
                {
                    "backgroundColor": background_color,
                    "horizontalAlignment": "CENTER",
                    "verticalAlignment": "MIDDLE",
                    "textFormat": {
                        "bold": True,
                        "foregroundColor": foreground_color,
                        "fontSize": 9,
                    },
                    "wrapStrategy": "WRAP",
                },
            ),
        )

    def delete_rows(self, sheet_name: str, row_numbers: list[int]) -> None:
        if not row_numbers:
            return

        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)
        requests = [
            {
                "deleteDimension": {
                    "range": {
                        "sheetId": worksheet.id,
                        "dimension": "ROWS",
                        "startIndex": row_number - 1,
                        "endIndex": row_number,
                    },
                },
            }
            for row_number in sorted(set(row_numbers), reverse=True)
        ]

        self._with_google_retry(
            "delete rows",
            lambda: spreadsheet.batch_update({"requests": requests}),
        )

    def format_existing_operation_rows(self, sheet_name: str) -> None:
        self.apply_sheet_template(sheet_name)
        spreadsheet = self._open_spreadsheet()
        worksheet = self._get_or_create_worksheet(spreadsheet, sheet_name)
        rows = self.read_values(sheet_name, "A:N")
        requests = []

        for row_number, row in enumerate(rows[1:], start=2):
            normalized_row = row + [""] * (14 - len(row))
            if not any(str(cell).strip() for cell in normalized_row[:13]):
                continue

            operation_type = str(normalized_row[3]).strip()
            status = str(normalized_row[13]).strip()
            requests.extend(
                _build_operation_row_format_requests(
                    sheet_id=worksheet.id,
                    row_number=row_number,
                    operation_type=operation_type,
                    status=status,
                )
            )

        if not requests:
            return

        self._with_google_retry(
            "format existing operation rows",
            lambda: spreadsheet.batch_update({"requests": requests}),
        )


    def _format_operation_row(self, worksheet, row_number: int, operation_type: str) -> None:
        operation_type = operation_type.strip()

        row_format, type_format = _get_operation_row_formats(operation_type)

        self._with_google_retry(
            "format operation row",
            lambda: worksheet.format(
                f"A{row_number}:M{row_number}",
                row_format,
            ),
        )
        self._with_google_retry(
            "format operation type cell",
            lambda: worksheet.format(
                f"D{row_number}:D{row_number}",
                type_format,
            ),
        )

    def _open_spreadsheet(self):
        if self._spreadsheet is None:
            self._spreadsheet = self._with_google_retry(
                "open spreadsheet",
                lambda: self._get_client().open_by_key(self.sheet_id),
            )
        return self._spreadsheet

    def _get_client(self):
        if self._client is None:
            self._client = gspread.service_account(filename=str(self.credentials_path))
        return self._client

    def _get_or_create_worksheet(self, spreadsheet, sheet_name: str):
        try:
            return self._with_google_retry(
                f"open worksheet {sheet_name}",
                lambda: spreadsheet.worksheet(sheet_name),
            )
        except WorksheetNotFound:
            return self._with_google_retry(
                f"create worksheet {sheet_name}",
                lambda: spreadsheet.add_worksheet(
                    title=sheet_name,
                    rows=1000,
                    cols=16,
                ),
            )

    def _ensure_operation_headers(self, worksheet) -> None:
        existing_headers = self._with_google_retry(
            "read operation headers",
            lambda: worksheet.get("A1:M1"),
        )

        if existing_headers and any(existing_headers[0]):
            return

        self._with_google_retry(
            "write operation headers",
            lambda: worksheet.update(
                values=[OPERATION_HEADERS],
                range_name="A1:M1",
                value_input_option="USER_ENTERED",
            ),
        )

    def _get_next_operation_number(self, worksheet) -> int:
        values = self._with_google_retry(
            "read operation numbers",
            lambda: worksheet.col_values(1),
        )

        numbers = []

        for value in values[1:]:
            try:
                numbers.append(int(value))
            except (TypeError, ValueError):
                continue

        if not numbers:
            return 1

        return max(numbers) + 1

    def _get_next_operation_row(self, worksheet) -> int:
        values = self._with_google_retry(
            "read operation rows",
            lambda: worksheet.col_values(1),
        )

        if not values:
            return 2

        return len(values) + 1

    @staticmethod
    def _with_google_retry(operation_name: str, operation):
        last_error = None

        for attempt in range(1, GOOGLE_RETRY_ATTEMPTS + 1):
            try:
                return operation()
            except (APIError, RequestException, TimeoutError, ConnectionError) as error:
                last_error = error
                if attempt == GOOGLE_RETRY_ATTEMPTS:
                    raise

                delay = GOOGLE_RETRY_BASE_DELAY_SECONDS * attempt
                logger.warning(
                    "Google Sheets request failed; retrying: operation=%s attempt=%s/%s error=%s",
                    operation_name,
                    attempt,
                    GOOGLE_RETRY_ATTEMPTS,
                    error,
                )
                time.sleep(delay)

        raise RuntimeError(f"Google Sheets request failed: {operation_name}") from last_error

    @staticmethod
    def _format_money(value: float) -> str:
        try:
            number = int(round(float(value)))
        except (TypeError, ValueError):
            number = 0

        return f"{number:,}".replace(",", " ")


def _hex_color(hex_value: str) -> dict[str, float]:
    normalized_value = hex_value.strip().lstrip("#")
    red = int(normalized_value[0:2], 16) / 255
    green = int(normalized_value[2:4], 16) / 255
    blue = int(normalized_value[4:6], 16) / 255
    return {
        "red": red,
        "green": green,
        "blue": blue,
    }


def _build_column_width_requests(sheet_id: int) -> list[dict[str, Any]]:
    widths = [
        54,
        104,
        104,
        138,
        156,
        230,
        92,
        92,
        120,
        120,
        112,
        138,
        280,
        210,
    ]
    return [
        {
            "updateDimensionProperties": {
                "range": {
                    "sheetId": sheet_id,
                    "dimension": "COLUMNS",
                    "startIndex": index,
                    "endIndex": index + 1,
                },
                "properties": {
                    "pixelSize": width,
                },
                "fields": "pixelSize",
            },
        }
        for index, width in enumerate(widths)
    ]


def _build_row_height_requests(sheet_id: int) -> list[dict[str, Any]]:
    return [
        {
            "updateDimensionProperties": {
                "range": {
                    "sheetId": sheet_id,
                    "dimension": "ROWS",
                    "startIndex": 0,
                    "endIndex": 1,
                },
                "properties": {
                    "pixelSize": 34,
                },
                "fields": "pixelSize",
            },
        },
        {
            "updateDimensionProperties": {
                "range": {
                    "sheetId": sheet_id,
                    "dimension": "ROWS",
                    "startIndex": 1,
                    "endIndex": 1000,
                },
                "properties": {
                    "pixelSize": 28,
                },
                "fields": "pixelSize",
            },
        },
    ]


def _build_table_polish_requests(sheet_id: int) -> list[dict[str, Any]]:
    return [
        _build_repeat_cell_format_request(
            sheet_id=sheet_id,
            start_row_index=1,
            end_row_index=1000,
            start_column_index=0,
            end_column_index=3,
            cell_format={
                "horizontalAlignment": "CENTER",
                "verticalAlignment": "MIDDLE",
            },
            fields="userEnteredFormat(horizontalAlignment,verticalAlignment)",
        ),
        _build_repeat_cell_format_request(
            sheet_id=sheet_id,
            start_row_index=1,
            end_row_index=1000,
            start_column_index=6,
            end_column_index=8,
            cell_format={
                "horizontalAlignment": "RIGHT",
                "verticalAlignment": "MIDDLE",
                "numberFormat": {
                    "type": "NUMBER",
                    "pattern": "# ##0",
                },
            },
            fields=(
                "userEnteredFormat(horizontalAlignment,verticalAlignment,"
                "numberFormat)"
            ),
        ),
        _build_repeat_cell_format_request(
            sheet_id=sheet_id,
            start_row_index=1,
            end_row_index=1000,
            start_column_index=8,
            end_column_index=12,
            cell_format={
                "horizontalAlignment": "CENTER",
                "verticalAlignment": "MIDDLE",
            },
            fields="userEnteredFormat(horizontalAlignment,verticalAlignment)",
        ),
        _build_repeat_cell_format_request(
            sheet_id=sheet_id,
            start_row_index=0,
            end_row_index=1,
            start_column_index=14,
            end_column_index=16,
            cell_format={
                "backgroundColor": _hex_color("111827"),
                "horizontalAlignment": "CENTER",
                "verticalAlignment": "MIDDLE",
                "textFormat": {
                    "bold": True,
                    "foregroundColor": _hex_color("FFFFFF"),
                    "fontSize": 10,
                },
                "wrapStrategy": "WRAP",
            },
            fields=(
                "userEnteredFormat(backgroundColor,horizontalAlignment,verticalAlignment,"
                "textFormat.bold,textFormat.foregroundColor,textFormat.fontSize,wrapStrategy)"
            ),
        ),
        _build_repeat_cell_format_request(
            sheet_id=sheet_id,
            start_row_index=1,
            end_row_index=7,
            start_column_index=14,
            end_column_index=16,
            cell_format={
                "backgroundColor": _hex_color("F8FAFC"),
                "verticalAlignment": "MIDDLE",
                "textFormat": {
                    "foregroundColor": _hex_color("111827"),
                    "fontSize": 10,
                },
            },
            fields=(
                "userEnteredFormat(backgroundColor,verticalAlignment,"
                "textFormat.foregroundColor,textFormat.fontSize)"
            ),
        ),
        _build_repeat_cell_format_request(
            sheet_id=sheet_id,
            start_row_index=1,
            end_row_index=7,
            start_column_index=15,
            end_column_index=16,
            cell_format={
                "horizontalAlignment": "RIGHT",
                "numberFormat": {
                    "type": "NUMBER",
                    "pattern": "# ##0",
                },
                "textFormat": {
                    "bold": True,
                    "foregroundColor": _hex_color("111827"),
                    "fontSize": 10,
                },
            },
            fields=(
                "userEnteredFormat(horizontalAlignment,numberFormat,"
                "textFormat.bold,textFormat.foregroundColor,textFormat.fontSize)"
            ),
        ),
    ]


def _get_operation_row_formats(operation_type: str) -> tuple[dict[str, Any], dict[str, Any]]:
    operation_type = operation_type.strip()
    colors = {
        "Доход": _hex_color("E6F4EA"),
        "Расход": _hex_color("FCE8E6"),
        "Накопление": _hex_color("FEF7E0"),
    }
    accent_colors = {
        "Доход": _hex_color("188038"),
        "Расход": _hex_color("B3261E"),
        "Накопление": _hex_color("B06000"),
    }

    row_format = {
        "backgroundColor": colors.get(operation_type, _hex_color("FFFFFF")),
        "verticalAlignment": "MIDDLE",
        "textFormat": {
            "foregroundColor": _hex_color("111827"),
            "fontSize": 10,
        },
        "wrapStrategy": "WRAP",
    }
    type_format = {
        "backgroundColor": accent_colors.get(operation_type, _hex_color("111827")),
        "horizontalAlignment": "CENTER",
        "verticalAlignment": "MIDDLE",
        "textFormat": {
            "bold": True,
            "foregroundColor": _hex_color("FFFFFF"),
            "fontSize": 10,
        },
    }
    return row_format, type_format


def _build_operation_row_format_requests(
    sheet_id: int,
    row_number: int,
    operation_type: str,
    status: str,
) -> list[dict[str, Any]]:
    row_index = row_number - 1
    row_format, type_format = _get_operation_row_formats(operation_type)
    status_background_color, status_foreground_color = _get_status_colors(status)
    status_format = {
        "backgroundColor": status_background_color,
        "horizontalAlignment": "CENTER",
        "verticalAlignment": "MIDDLE",
        "textFormat": {
            "bold": True,
            "foregroundColor": status_foreground_color,
            "fontSize": 9,
        },
        "wrapStrategy": "WRAP",
    }

    return [
        _build_repeat_cell_format_request(
            sheet_id=sheet_id,
            start_row_index=row_index,
            end_row_index=row_index + 1,
            start_column_index=0,
            end_column_index=13,
            cell_format=row_format,
            fields=(
                "userEnteredFormat(backgroundColor,verticalAlignment,"
                "textFormat.foregroundColor,textFormat.fontSize,wrapStrategy)"
            ),
        ),
        _build_repeat_cell_format_request(
            sheet_id=sheet_id,
            start_row_index=row_index,
            end_row_index=row_index + 1,
            start_column_index=3,
            end_column_index=4,
            cell_format=type_format,
            fields=(
                "userEnteredFormat(backgroundColor,horizontalAlignment,verticalAlignment,"
                "textFormat.bold,textFormat.foregroundColor,textFormat.fontSize)"
            ),
        ),
        _build_repeat_cell_format_request(
            sheet_id=sheet_id,
            start_row_index=row_index,
            end_row_index=row_index + 1,
            start_column_index=13,
            end_column_index=14,
            cell_format=status_format,
            fields=(
                "userEnteredFormat(backgroundColor,horizontalAlignment,verticalAlignment,"
                "textFormat.bold,textFormat.foregroundColor,textFormat.fontSize,wrapStrategy)"
            ),
        ),
    ]


def _build_repeat_cell_format_request(
    sheet_id: int,
    start_row_index: int,
    end_row_index: int,
    start_column_index: int,
    end_column_index: int,
    cell_format: dict[str, Any],
    fields: str,
) -> dict[str, Any]:
    return {
        "repeatCell": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": start_row_index,
                "endRowIndex": end_row_index,
                "startColumnIndex": start_column_index,
                "endColumnIndex": end_column_index,
            },
            "cell": {
                "userEnteredFormat": cell_format,
            },
            "fields": fields,
        },
    }


def _get_status_colors(status: str) -> tuple[dict[str, float], dict[str, float]]:
    normalized_status = status.strip().lower()
    if normalized_status.startswith("notified"):
        return _hex_color("DFF3E4"), _hex_color("137333")
    if normalized_status.startswith("sending"):
        return _hex_color("E8F0FE"), _hex_color("1A73E8")
    if normalized_status.startswith("pending"):
        return _hex_color("FEF7E0"), _hex_color("B06000")
    if normalized_status.startswith("attention"):
        return _hex_color("FEEFC3"), _hex_color("A14200")
    if normalized_status.startswith("error"):
        return _hex_color("FCE8E6"), _hex_color("B3261E")
    if not normalized_status:
        return _hex_color("F8FAFC"), _hex_color("64748B")
    return _hex_color("F1F5F9"), _hex_color("334155")
