from datetime import date
import json
import logging
from secrets import compare_digest
from urllib.parse import urlencode
from urllib.request import Request as UrlRequest, urlopen

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictFloat, StrictInt, ValidationError

from app.config import load_settings
from app.logging_config import setup_logging
from app.models import FinanceOperation
from app.services import FinanceService
from app.storage_factory import create_storage


setup_logging()
logger = logging.getLogger(__name__)

app = FastAPI(title="Finance Tracker API")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    _request: Request,
    error: RequestValidationError,
) -> JSONResponse:
    logger.warning("Validation error: %s", error)
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=jsonable_encoder({"detail": error.errors()}),
    )


class OperationRequest(BaseModel):
    operation_type: str
    category: str
    name: str
    plan: StrictInt | StrictFloat
    fact: StrictInt | StrictFloat
    required: str
    recurring: str
    paid: str
    payment_method: str
    comment: str = ""


def get_finance_service(sheet_name: str) -> FinanceService:
    settings = load_settings()
    storage = create_storage(settings)
    return FinanceService(storage, sheet_name)


def log_operation_request() -> None:
    logger.info("Received operation request")


def verify_api_token(authorization: str | None = Header(default=None)) -> None:
    settings = load_settings()
    expected_token = settings.api_token
    logger.info("Authorization header present: %s", authorization is not None)

    if not expected_token:
        logger.error("Authorization failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="API_TOKEN is not set in .env",
        )

    bearer_prefix = "Bearer "
    if not authorization or not authorization.startswith(bearer_prefix):
        logger.warning("Authorization failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header must be Bearer token",
        )

    received_token = authorization.removeprefix(bearer_prefix).strip()
    if not compare_digest(received_token, expected_token):
        logger.warning("Authorization failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API token",
        )

    logger.info("Authorization passed")


def parse_number(value) -> float:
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


def format_money(value: float) -> str:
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


def get_allowed_user_ids(raw_value: str | None) -> list[str]:
    if not raw_value:
        return []

    return [
        user_id.strip()
        for user_id in raw_value.split(",")
        if user_id.strip()
    ]


def send_telegram_message(text: str) -> None:
    settings = load_settings()

    if not settings.telegram_bot_token:
        logger.warning("Telegram notification skipped: TELEGRAM_BOT_TOKEN is not set")
        return

    user_ids = get_allowed_user_ids(settings.allowed_telegram_user_ids)

    if not user_ids:
        logger.warning("Telegram notification skipped: ALLOWED_TELEGRAM_USER_IDS is empty")
        return

    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"

    for user_id in user_ids:
        payload = urlencode(
            {
                "chat_id": user_id,
                "text": text,
            }
        ).encode("utf-8")

        request = UrlRequest(
            url,
            data=payload,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=10) as response:
                response.read()
        except Exception:
            logger.exception("Failed to send Telegram notification")


def send_operation_confirmation(
    operation_number: int,
    operation: FinanceOperation,
    available_balance: float,
) -> None:
    message = (
        f"Операция #{operation_number} добавлена.\n\n"
        f"Тип: {operation.operation_type}\n"
        f"Категория: {operation.category}\n"
        f"Название: {operation.name}\n"
        f"Факт: {format_money(operation.fact)}\n"
        f"Оплата: {operation.payment_method}\n"
        f"Остаток средств: {format_money(available_balance)}"
    )

    send_telegram_message(message)


@app.post("/operations", dependencies=[Depends(log_operation_request)])
async def create_operation(
    request: Request,
    _: None = Depends(verify_api_token),
) -> dict[str, int | str]:
    raw_body = await request.body()
    logger.info("Content-Type: %s", request.headers.get("content-type"))
    logger.info("Raw body size: %s bytes", len(raw_body))

    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        try:
            decoded_body = raw_body.decode("utf-8")
            data = json.loads(decoded_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as parse_error:
            logger.warning("JSON payload parsing failed: %s", parse_error)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Request body must be valid JSON",
            ) from parse_error
        logger.info("JSON payload parsed successfully")
    else:
        logger.info("JSON payload parsed successfully")

    if not isinstance(data, dict):
        logger.warning("Validation error: Request body must be a JSON object")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Request body must be a JSON object",
        )

    try:
        payload = OperationRequest.model_validate(data)
    except ValidationError as error:
        logger.warning("Validation error: %s", error)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=jsonable_encoder(error.errors()),
        ) from error

    logger.info("Incoming payload: %s", payload.model_dump())

    operation = FinanceOperation(
        operation_date=date.today(),
        operation_type=payload.operation_type,
        category=payload.category,
        name=payload.name,
        plan=payload.plan,
        fact=payload.fact,
        required=payload.required,
        recurring=payload.recurring,
        paid=payload.paid,
        payment_method=payload.payment_method,
        comment=payload.comment,
    )

    try:
        settings = load_settings()
        storage = create_storage(settings)
        finance_service = FinanceService(storage, operation.month_name)

        operation_number = finance_service.add_operation(operation)
        available_balance = calculate_available_balance(storage, operation.month_name)

        send_operation_confirmation(
            operation_number=operation_number,
            operation=operation,
            available_balance=available_balance,
        )

    except ValueError as error:
        logger.warning("Validation error: %s", error)
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as error:
        logger.exception("Unexpected error while adding operation")
        raise HTTPException(
            status_code=500,
            detail="Unexpected error while adding operation",
        ) from error

    logger.info("Operation added successfully: operation_number=%s", operation_number)

    return {
        "status": "success",
        "operation_number": operation_number,
        "available_balance": format_money(available_balance),
        "message": "Операция добавлена",
    }
