from app.config import Settings
from app.excel_client import LocalExcelClient
from app.google_sheets_client import GoogleSheetsClient
from app.services import OperationStorage


def create_storage(settings: Settings) -> OperationStorage:
    if settings.storage_type == "google_sheets":
        if not settings.google_sheet_id:
            raise ValueError("GOOGLE_SHEET_ID is not set in .env")

        if not settings.google_credentials_path:
            raise ValueError("GOOGLE_CREDENTIALS_PATH is not set in .env")

        return GoogleSheetsClient(
            sheet_id=settings.google_sheet_id,
            credentials_path=settings.google_credentials_path,
        )

    if settings.storage_type == "local_excel":
        return LocalExcelClient(settings.excel_file_path)

    raise ValueError(
        "Unsupported STORAGE_TYPE. Use 'local_excel' or 'google_sheets'."
    )
