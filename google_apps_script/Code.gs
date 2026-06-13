const SETTINGS = {
  spreadsheetIdProperty: 'SPREADSHEET_ID',
  apiTokenProperty: 'API_TOKEN',
  timezoneProperty: 'TIMEZONE',
  defaultTimezone: 'Asia/Almaty',
  pendingStatus: 'pending',
  headers: [
    '№',
    'Дата',
    'Месяц',
    'Тип операции',
    'Категория',
    'Название',
    'План',
    'Факт',
    'Обязательный',
    'Постоянный',
    'Оплачено',
    'Способ оплаты',
    'Комментарий',
    'Статус сервера',
  ],
  requiredKeys: [
    'operation_type',
    'category',
    'name',
    'plan',
    'fact',
    'required',
    'recurring',
    'paid',
    'payment_method',
  ],
  optionalKeys: ['comment'],
  metaKeys: ['api_token', 'token'],
  voiceKeys: ['voice_text', 'text', 'phrase', 'default_payment_method'],
  operationTypes: ['Доход', 'Расход', 'Накопление'],
  yesNoValues: ['Да', 'Нет'],
  paymentMethods: ['Kaspi', 'Наличка', 'Карта', 'Другое'],
  monthNames: [
    'Январь',
    'Февраль',
    'Март',
    'Апрель',
    'Май',
    'Июнь',
    'Июль',
    'Август',
    'Сентябрь',
    'Октябрь',
    'Ноябрь',
    'Декабрь',
  ],
};

function doGet() {
  return jsonResponse_({
    status: 'ok',
    message: 'Finance Tracker Apps Script webhook is running',
  });
}

function doPost(e) {
  try {
    return jsonResponse_(handlePost_(e));
  } catch (error) {
    return jsonResponse_({
      status: 'error',
      message: String(error && error.message ? error.message : error),
    });
  }
}

function handlePost_(e) {
  const payload = parsePayload_(e);
  verifyToken_(e, payload);
  const operationPayload = buildOperationPayload_(payload);
  const operation = normalizeOperation_(operationPayload);
  const timezone = getTimezone_();
  const now = new Date();
  const monthName = getMonthName_(now, timezone);
  const formattedDate = Utilities.formatDate(now, timezone, 'dd.MM.yyyy');

  const lock = LockService.getScriptLock();
  lock.waitLock(10000);

  try {
    const spreadsheet = SpreadsheetApp.openById(
      getRequiredProperty_(SETTINGS.spreadsheetIdProperty),
    );
    const sheet = getOrCreateSheet_(spreadsheet, monthName);
    ensureHeaders_(sheet);

    const operationNumber = getNextOperationNumber_(sheet);
    const nextRow = getNextOperationRow_(sheet);
    const row = [
      operationNumber,
      formattedDate,
      monthName,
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
      SETTINGS.pendingStatus,
    ];

    sheet.getRange(nextRow, 1, 1, row.length).setValues([row]);

    return {
      status: 'success',
      operation_number: operationNumber,
      message: 'Операция добавлена',
      parsed_operation: operation,
    };
  } finally {
    lock.releaseLock();
  }
}

function parsePayload_(e) {
  if (!e || !e.postData || !e.postData.contents) {
    throw new Error('Request body must be JSON');
  }

  try {
    const payload = JSON.parse(e.postData.contents);
    if (!payload || Array.isArray(payload) || typeof payload !== 'object') {
      throw new Error('Request body must be a JSON object');
    }
    return payload;
  } catch (error) {
    throw new Error('Request body must be valid JSON');
  }
}

function verifyToken_(e, payload) {
  const expectedToken = getRequiredProperty_(SETTINGS.apiTokenProperty);
  const bodyToken = String(payload.api_token || payload.token || '').trim();
  const queryToken = String(
    (e && e.parameter && (e.parameter.api_token || e.parameter.token)) || '',
  ).trim();
  const receivedToken = bodyToken || queryToken;

  if (!receivedToken || receivedToken !== expectedToken) {
    throw new Error('Invalid API token');
  }
}

function buildOperationPayload_(payload) {
  const voiceText = getVoiceText_(payload);
  if (!voiceText) {
    return payload;
  }

  const operation = parseVoiceOperation_(voiceText);
  const paymentMethod = normalizeText_(payload.default_payment_method || payload.payment_method);
  if (paymentMethod && SETTINGS.paymentMethods.indexOf(paymentMethod) !== -1) {
    operation.payment_method = paymentMethod;
  }

  operation.api_token = payload.api_token || payload.token || '';
  return operation;
}

function getVoiceText_(payload) {
  const rawText = payload.voice_text || payload.text || payload.phrase || '';
  return normalizeText_(rawText);
}

function normalizeOperation_(payload) {
  const allowedKeys = SETTINGS.requiredKeys
    .concat(SETTINGS.optionalKeys)
    .concat(SETTINGS.metaKeys)
    .concat(SETTINGS.voiceKeys);

  const unknownKeys = Object.keys(payload).filter(function (key) {
    return allowedKeys.indexOf(key) === -1;
  });
  if (unknownKeys.length > 0) {
    throw new Error('Unknown fields: ' + unknownKeys.join(', '));
  }

  const missingKeys = SETTINGS.requiredKeys.filter(function (key) {
    return payload[key] === undefined || payload[key] === null || payload[key] === '';
  });
  if (missingKeys.length > 0) {
    throw new Error('Missing fields: ' + missingKeys.join(', '));
  }

  const operation = {
    operation_type: normalizeText_(payload.operation_type),
    category: normalizeText_(payload.category),
    name: normalizeText_(payload.name),
    plan: parseAmount_(payload.plan, 'plan'),
    fact: parseAmount_(payload.fact, 'fact'),
    required: normalizeText_(payload.required),
    recurring: normalizeText_(payload.recurring),
    paid: normalizeText_(payload.paid),
    payment_method: normalizeText_(payload.payment_method),
    comment: normalizeText_(payload.comment || ''),
  };

  if (SETTINGS.operationTypes.indexOf(operation.operation_type) === -1) {
    throw new Error('Invalid operation_type');
  }
  if (!operation.category) {
    throw new Error('category must not be empty');
  }
  if (!operation.name) {
    throw new Error('name must not be empty');
  }
  if (operation.fact < 0) {
    throw new Error('fact must not be negative');
  }
  if (SETTINGS.yesNoValues.indexOf(operation.required) === -1) {
    throw new Error('required must be Да or Нет');
  }
  if (SETTINGS.yesNoValues.indexOf(operation.recurring) === -1) {
    throw new Error('recurring must be Да or Нет');
  }
  if (SETTINGS.yesNoValues.indexOf(operation.paid) === -1) {
    throw new Error('paid must be Да or Нет');
  }
  if (SETTINGS.paymentMethods.indexOf(operation.payment_method) === -1) {
    throw new Error('Invalid payment_method');
  }

  return operation;
}

function parseVoiceOperation_(voiceText) {
  const amount = extractVoiceAmount_(voiceText);
  if (!amount || amount <= 0) {
    throw new Error('Не нашел сумму в голосовой фразе');
  }

  const normalizedText = normalizeVoiceText_(voiceText);
  const operationType = inferOperationType_(normalizedText);
  const categoryName = inferCategoryAndName_(normalizedText, operationType);
  const required = inferRequired_(normalizedText, categoryName.category);
  const recurring = inferRecurring_(normalizedText, categoryName.category);
  const paymentMethod = inferPaymentMethod_(normalizedText);

  return {
    operation_type: operationType,
    category: categoryName.category,
    name: categoryName.name,
    plan: 0,
    fact: amount,
    required: required,
    recurring: recurring,
    paid: 'Да',
    payment_method: paymentMethod,
    comment: 'Siri: ' + voiceText,
  };
}

function extractVoiceAmount_(voiceText) {
  const normalizedText = normalizeVoiceText_(voiceText);

  const digitThousandsMatch = normalizedText.match(
    /(\d+(?:[.,]\d+)?)\s*(к|k|тыс|тысяч|тысяча|тысячи)(?:$|\s|[,.!?])/,
  );
  if (digitThousandsMatch) {
    return parseFloat(digitThousandsMatch[1].replace(',', '.')) * 1000;
  }

  const digitMatch = normalizedText.match(/\b\d[\d\s]*(?:[.,]\d+)?\b/);
  if (digitMatch) {
    return parseFloat(digitMatch[0].replace(/\s/g, '').replace(',', '.'));
  }

  if (/полтор[аы]\s+(тысяч|тысяча|тысячи)(?:$|\s|[,.!?])/.test(normalizedText)) {
    return 1500;
  }

  const wordThousandsMatch = normalizedText.match(
    /((?:один|одна|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять|одиннадцать|двенадцать|тринадцать|четырнадцать|пятнадцать|шестнадцать|семнадцать|восемнадцать|девятнадцать|двадцать|тридцать|сорок|пятьдесят|шестьдесят|семьдесят|восемьдесят|девяносто|сто|двести|триста|четыреста|пятьсот|шестьсот|семьсот|восемьсот|девятьсот|\s)+)\s+(?:тысяч|тысяча|тысячи)(?:$|\s|[,.!?])/,
  );
  if (wordThousandsMatch) {
    return parseRussianNumberWords_(wordThousandsMatch[1]) * 1000;
  }

  return parseRussianNumberWords_(normalizedText);
}

function parseRussianNumberWords_(text) {
  const values = {
    один: 1,
    одна: 1,
    два: 2,
    две: 2,
    три: 3,
    четыре: 4,
    пять: 5,
    шесть: 6,
    семь: 7,
    восемь: 8,
    девять: 9,
    десять: 10,
    одиннадцать: 11,
    двенадцать: 12,
    тринадцать: 13,
    четырнадцать: 14,
    пятнадцать: 15,
    шестнадцать: 16,
    семнадцать: 17,
    восемнадцать: 18,
    девятнадцать: 19,
    двадцать: 20,
    тридцать: 30,
    сорок: 40,
    пятьдесят: 50,
    шестьдесят: 60,
    семьдесят: 70,
    восемьдесят: 80,
    девяносто: 90,
    сто: 100,
    двести: 200,
    триста: 300,
    четыреста: 400,
    пятьсот: 500,
    шестьсот: 600,
    семьсот: 700,
    восемьсот: 800,
    девятьсот: 900,
  };

  return normalizeVoiceText_(text).split(/\s+/).reduce(function (sum, word) {
    return sum + (values[word] || 0);
  }, 0);
}

function inferOperationType_(text) {
  if (isRefundText_(text)) {
    return 'Доход';
  }
  if (isSaleText_(text)) {
    return 'Доход';
  }
  if (isSavingsText_(text)) {
    return 'Накопление';
  }
  if (isIncomeText_(text)) {
    return 'Доход';
  }
  return 'Расход';
}

function inferCategoryAndName_(text, operationType) {
  if (operationType === 'Доход') {
    if (isRefundText_(text)) {
      return inferRefundCategoryAndName_(text);
    }
    if (isSaleText_(text)) {
      return inferSaleCategoryAndName_(text);
    }
    return inferIncomeCategoryAndName_(text);
  }

  if (operationType === 'Накопление') {
    return { category: 'Накопления', name: 'Накопление' };
  }

  return inferExpenseCategoryAndName_(text);
}

function inferIncomeCategoryAndName_(text) {
  if (containsAny_(text, ['зарплат'])) {
    return { category: 'Доход', name: 'Зарплата' };
  }
  if (containsAny_(text, ['аванс'])) {
    return { category: 'Доход', name: 'Аванс' };
  }
  if (containsAny_(text, ['преми', 'бонус'])) {
    return { category: 'Доход', name: 'Премия' };
  }
  if (containsAny_(text, ['перевод', 'перевели', 'скинул', 'скинули'])) {
    return { category: 'Доход', name: 'Перевод' };
  }
  return { category: 'Доход', name: 'Доход' };
}

function inferExpenseCategoryAndName_(text) {
  const rules = [
    { keywords: ['заправ', 'бензин', 'топлив', 'азс'], category: 'Авто', name: 'Заправка' },
    { keywords: ['машин', 'авто', 'парков', 'штраф', 'мойк', 'шиномонтаж'], category: 'Авто', name: 'Авто' },
    { keywords: ['такси'], category: 'Транспорт', name: 'Такси' },
    { keywords: ['метро', 'автобус', 'транспорт', 'проезд', 'поездк'], category: 'Транспорт', name: 'Транспорт' },
    { keywords: ['кофе'], category: 'Еда', name: 'Кофе' },
    { keywords: ['самс'], category: 'Еда', name: 'Самса' },
    { keywords: ['донер', 'донар', 'донно'], category: 'Еда', name: 'Донер' },
    { keywords: ['печень'], category: 'Еда', name: 'Печеньки' },
    { keywords: ['шоколад', 'сникерс', 'батончик'], category: 'Еда', name: 'Шоколадка' },
    { keywords: ['конфет', 'сладост', 'мармелад'], category: 'Еда', name: 'Сладости' },
    { keywords: ['еда', 'продукт', 'магазин', 'супермаркет', 'обед', 'ужин', 'завтрак', 'кафе', 'ресторан'], category: 'Еда', name: 'Еда' },
    { keywords: ['подписк', 'netflix', 'youtube', 'spotify', 'chatgpt', 'gpt'], category: 'Подписки', name: 'Подписка' },
    { keywords: ['кредит', 'ипотек', 'заем'], category: 'Кредит', name: 'Кредит' },
    { keywords: ['коммун', 'квартплат', 'свет', 'вода', 'газ', 'интернет', 'аренд'], category: 'Коммуналка', name: 'Коммунальные услуги' },
    { keywords: ['аптек', 'лекарств', 'врач', 'клиник', 'стоматолог', 'зуб', 'анализ'], category: 'Здоровье', name: 'Здоровье' },
    { keywords: ['одежд', 'обув'], category: 'Одежда', name: 'Одежда' },
    { keywords: ['дом', 'ремонт', 'быт'], category: 'Дом', name: 'Дом' },
    { keywords: ['подар'], category: 'Подарки', name: 'Подарок' },
    { keywords: ['кино', 'развлеч'], category: 'Развлечения', name: 'Развлечения' },
  ];

  for (let index = 0; index < rules.length; index += 1) {
    if (containsAny_(text, rules[index].keywords)) {
      return {
        category: rules[index].category,
        name: rules[index].name,
      };
    }
  }

  return { category: 'Другое', name: buildFallbackVoiceName_(text) };
}

function inferRefundCategoryAndName_(text) {
  const source = inferExpenseCategoryAndName_(text);
  if (source.category === 'Другое') {
    return { category: 'Доход', name: 'Возврат' };
  }
  return { category: source.category, name: buildRefundName_(source.name) };
}

function inferSaleCategoryAndName_(text) {
  const source = inferExpenseCategoryAndName_(text);
  if (source.category === 'Другое') {
    return { category: 'Доход', name: 'Продажа' };
  }
  return { category: source.category, name: 'Продажа: ' + source.name };
}

function buildRefundName_(sourceName) {
  if (sourceName === 'Заправка') {
    return 'Возврат за заправку';
  }
  return 'Возврат: ' + sourceName;
}

function isRefundText_(text) {
  if (containsAny_(text, ['скинул', 'скинули', 'перевел', 'перевели']) && hasRefundContext_(text)) {
    return true;
  }
  return containsAny_(text, [
    'вернул',
    'возврат',
    'возмест',
    'компенс',
    'кэшбек',
    'кешбек',
    'отмена покупки',
  ]);
}

function hasRefundContext_(text) {
  const paddedText = ' ' + text + ' ';
  return paddedText.indexOf(' за ') !== -1 || paddedText.indexOf(' вместо ') !== -1;
}

function isSaleText_(text) {
  return containsAny_(text, [
    'продал',
    'продала',
    'продали',
    'продано',
    'продажа',
    'с продажи',
  ]);
}

function isSavingsText_(text) {
  return containsAny_(text, [
    'отложил',
    'отложила',
    'накопил',
    'накопила',
    'накоплен',
    'копилка',
    'сбереж',
    'депозит',
    'инвест',
    'закинул в копилку',
    'перевел в копилку',
    'перевела в копилку',
  ]);
}

function isIncomeText_(text) {
  return containsAny_(text, [
    'зарплат',
    'аванс',
    'преми',
    'бонус',
    'доход',
    'получил',
    'получила',
    'пришла',
    'пришли',
    'поступил',
    'поступили',
    'перевод',
    'перевели',
    'скинул',
    'скинули',
    'начислили',
    'заработал',
    'заработала',
  ]);
}

function inferRequired_(text, category) {
  if (['Кредит', 'Коммуналка'].indexOf(category) !== -1) {
    return 'Да';
  }
  if (containsAny_(text, ['обязател', 'аренд', 'ипотек'])) {
    return 'Да';
  }
  return 'Нет';
}

function inferRecurring_(text, category) {
  if (['Кредит', 'Коммуналка', 'Подписки'].indexOf(category) !== -1) {
    return 'Да';
  }
  if (containsAny_(text, ['постоян', 'ежемесяч', 'подписк'])) {
    return 'Да';
  }
  return 'Нет';
}

function inferPaymentMethod_(text) {
  if (containsAny_(text, ['налич', 'кэш', 'cash'])) {
    return 'Наличка';
  }
  if (containsAny_(text, ['каспи', 'kaspi'])) {
    return 'Kaspi';
  }
  if (containsAny_(text, ['карт'])) {
    return 'Карта';
  }
  return 'Наличка';
}

function buildFallbackVoiceName_(text) {
  const stopWords = [
    'на',
    'за',
    'в',
    'из',
    'купил',
    'купила',
    'взял',
    'взяла',
    'оплатил',
    'оплатила',
    'заплатил',
    'заплатила',
    'потратил',
    'потратила',
    'списали',
    'списалось',
    'ушло',
    'сняли',
    'тенге',
    'теньге',
    'тг',
    'тысяч',
    'тысяча',
    'тысячи',
    'к',
    'k',
  ];
  const cleanedText = text
    .replace(/\b\d[\d\s]*(?:[.,]\d+)?\b/g, '')
    .replace(/[,.!?;:]+/g, ' ')
    .split(/\s+/)
    .filter(function (word) {
      return word && stopWords.indexOf(word) === -1;
    })
    .join(' ')
    .trim();

  if (!cleanedText) {
    return 'Проверить операцию';
  }

  return capitalizeFirst_(cleanedText).slice(0, 80);
}

function containsAny_(text, keywords) {
  return keywords.some(function (keyword) {
    return text.indexOf(keyword) !== -1;
  });
}

function normalizeVoiceText_(value) {
  return normalizeText_(value).toLowerCase().replace(/ё/g, 'е');
}

function capitalizeFirst_(text) {
  if (!text) {
    return text;
  }
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function parseAmount_(value, fieldName) {
  if (typeof value === 'number' && isFinite(value)) {
    return value;
  }

  const normalizedValue = String(value)
    .replace(/\u00a0/g, '')
    .replace(/\s/g, '')
    .replace(',', '.');
  const number = Number(normalizedValue);
  if (!isFinite(number)) {
    throw new Error(fieldName + ' must be a number');
  }
  return number;
}

function normalizeText_(value) {
  if (value === undefined || value === null) {
    return '';
  }
  return String(value).trim();
}

function getOrCreateSheet_(spreadsheet, sheetName) {
  const sheet = spreadsheet.getSheetByName(sheetName);
  if (sheet) {
    return sheet;
  }
  return spreadsheet.insertSheet(sheetName);
}

function ensureHeaders_(sheet) {
  sheet.getRange(1, 1, 1, SETTINGS.headers.length).setValues([SETTINGS.headers]);
  sheet.setFrozenRows(1);
}

function getNextOperationNumber_(sheet) {
  const lastRow = sheet.getLastRow();
  if (lastRow < 2) {
    return 1;
  }

  const values = sheet.getRange(2, 1, lastRow - 1, 1).getValues();
  let maxNumber = 0;
  values.forEach(function (row) {
    const value = row[0];
    const number = Number(value);
    if (isFinite(number) && number > maxNumber) {
      maxNumber = number;
    }
  });
  return Math.floor(maxNumber) + 1;
}

function getNextOperationRow_(sheet) {
  const lastRow = sheet.getLastRow();
  if (lastRow < 2) {
    return 2;
  }

  const values = sheet.getRange(2, 1, lastRow - 1, 13).getValues();
  let lastOperationRow = 1;
  values.forEach(function (row, index) {
    const hasOperationData = row.some(function (value) {
      return value !== '' && value !== null;
    });
    if (hasOperationData) {
      lastOperationRow = index + 2;
    }
  });
  return lastOperationRow + 1;
}

function getMonthName_(date, timezone) {
  const monthNumber = Number(Utilities.formatDate(date, timezone, 'M'));
  return SETTINGS.monthNames[monthNumber - 1];
}

function getTimezone_() {
  return (
    PropertiesService.getScriptProperties().getProperty(SETTINGS.timezoneProperty)
    || SETTINGS.defaultTimezone
  );
}

function getRequiredProperty_(name) {
  const value = PropertiesService.getScriptProperties().getProperty(name);
  if (!value) {
    throw new Error(name + ' script property is not set');
  }
  return value;
}

function jsonResponse_(data) {
  return ContentService
    .createTextOutput(JSON.stringify(data))
    .setMimeType(ContentService.MimeType.JSON);
}
