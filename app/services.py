import logging
from typing import Protocol

from app.models import (
    FinanceOperation,
    OPERATION_TYPES,
    PAYMENT_METHODS,
    YES_NO_VALUES,
)


logger = logging.getLogger(__name__)


class OperationStorage(Protocol):
    def add_operation(self, sheet_name: str, operation: FinanceOperation) -> int:
        ...


class FinanceService:
    def __init__(self, storage: OperationStorage, sheet_name: str) -> None:
        self.storage = storage
        self.sheet_name = sheet_name

    def add_operation(self, operation: FinanceOperation) -> int:
        return self.add_operation_to_sheet(self.sheet_name, operation)

    def add_operation_to_month_sheet(self, operation: FinanceOperation) -> int:
        return self.add_operation_to_sheet(operation.month_name, operation)

    def add_operation_to_sheet(
        self,
        sheet_name: str,
        operation: FinanceOperation,
    ) -> int:
        logger.info("Validating operation")
        try:
            self._validate_operation(operation)
        except ValueError as error:
            logger.warning("Operation validation failed: %s", error)
            raise
        logger.info("Operation validation passed")
        return self.storage.add_operation(sheet_name, operation)

    @staticmethod
    def _validate_operation(operation: FinanceOperation) -> None:
        if operation.operation_type not in OPERATION_TYPES:
            allowed = ", ".join(sorted(OPERATION_TYPES))
            raise ValueError(f"Тип операции должен быть одним из: {allowed}")
        if not operation.category.strip():
            raise ValueError("Категория не должна быть пустой")
        if not operation.name.strip():
            raise ValueError("Название не должно быть пустым")
        if not FinanceService._is_number(operation.plan):
            raise ValueError("План должен быть числом")
        if not FinanceService._is_number(operation.fact):
            raise ValueError("Факт должен быть числом")
        if operation.fact < 0:
            raise ValueError("Факт не должен быть отрицательным")
        if operation.required not in YES_NO_VALUES:
            raise ValueError("Обязательный должен быть Да или Нет")
        if operation.recurring not in YES_NO_VALUES:
            raise ValueError("Постоянный должен быть Да или Нет")
        if operation.paid not in YES_NO_VALUES:
            raise ValueError("Оплачено должно быть Да или Нет")
        if operation.payment_method not in PAYMENT_METHODS:
            allowed = ", ".join(sorted(PAYMENT_METHODS))
            raise ValueError(f"Способ оплаты должен быть одним из: {allowed}")

    @staticmethod
    def _is_number(value: object) -> bool:
        return isinstance(value, int | float) and not isinstance(value, bool)
