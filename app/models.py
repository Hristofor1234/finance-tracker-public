from dataclasses import dataclass
from datetime import date


MONTHS_RU = {
    1: "Январь",
    2: "Февраль",
    3: "Март",
    4: "Апрель",
    5: "Май",
    6: "Июнь",
    7: "Июль",
    8: "Август",
    9: "Сентябрь",
    10: "Октябрь",
    11: "Ноябрь",
    12: "Декабрь",
}

OPERATION_TYPES = {"Доход", "Расход", "Накопление"}
YES_NO_VALUES = {"Да", "Нет"}
PAYMENT_METHODS = {"Kaspi", "Наличка", "Карта", "Другое"}


@dataclass(frozen=True)
class FinanceOperation:
    operation_date: date
    operation_type: str
    category: str
    name: str
    plan: int | float
    fact: int | float
    required: str
    recurring: str
    paid: str
    payment_method: str
    comment: str

    @property
    def month_name(self) -> str:
        return MONTHS_RU[self.operation_date.month]
