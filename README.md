# Finance Tracker

Personal finance tracker for Google Sheets, Telegram and iPhone Shortcuts.

Main stable flow:

```text
iPhone Shortcut -> Google Apps Script -> Google Sheets -> bot watcher -> Telegram / analytics
```

Optional flows:

```text
Telegram bot -> Google Sheets
FastAPI -> Google Sheets
```

## Features

- Add operations from iPhone/Siri without exposing your server to the internet.
- Store operations in Google Sheets.
- Telegram bot commands for status, analytics and manual operations.
- Daily financial pulse and monthly report.
- Human-readable logs in Telegram topics.
- Local Excel fallback for simple/offline testing.
- Docker Compose setup for bot + API.

## What You Need

- Docker and Docker Compose.
- A Google Sheets spreadsheet.
- A Google Cloud service account JSON key.
- A Telegram bot token from BotFather.
- An iPhone with Shortcuts if you want Siri input.

## Quick Start

Clone the repo:

```bash
git clone <YOUR_REPO_URL>
cd finance-tracker
```

Create local folders:

```bash
mkdir -p credentials data
cp .env.example .env
```

Put your Google service account file here:

```text
credentials/google-service-account.json
```

Edit `.env` and fill at least:

```env
API_TOKEN=your_long_random_secret
GOOGLE_SHEET_ID=your_google_sheet_id
GOOGLE_CREDENTIALS_PATH=./credentials/google-service-account.json
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
ALLOWED_TELEGRAM_USER_IDS=your_telegram_user_id
```

Start:

```bash
docker compose up -d --build
docker compose ps
docker compose logs --tail=100
```

API docs should be available locally:

```text
http://127.0.0.1:8000/docs
```

## Google Sheets Setup

1. Create a Google Sheets spreadsheet.
2. Create a Google Cloud project.
3. Enable Google Sheets API.
4. Create a service account.
5. Download the service account JSON key.
6. Save it as `credentials/google-service-account.json`.
7. Open the spreadsheet and share it with the service account email from `client_email`.
8. Give it Editor access.
9. Copy the spreadsheet ID from the URL:

```text
https://docs.google.com/spreadsheets/d/<GOOGLE_SHEET_ID>/edit
```

Put that value into `.env`:

```env
GOOGLE_SHEET_ID=<GOOGLE_SHEET_ID>
```

## Telegram Setup

Create a bot via BotFather and put the token into `.env`:

```env
TELEGRAM_BOT_TOKEN=123456:ABC...
```

Start the bot, send it:

```text
/whoami
```

Put your user ID into `.env`:

```env
ALLOWED_TELEGRAM_USER_IDS=123456789
```

Restart:

```bash
docker compose restart finance-tracker-bot
```

## Telegram Topics, Optional

If you use a Telegram group with topics:

1. Add the bot to the group.
2. Make it admin.
3. Send `/chatinfo` in each topic.
4. Fill these values in `.env`:

```env
LOG_TELEGRAM_ENABLED=true
LOG_TELEGRAM_CHAT_ID=-100xxxxxxxxxx
LOG_TELEGRAM_ERROR_THREAD_ID=2
LOG_TELEGRAM_BOT_THREAD_ID=3
ANALYTICS_TELEGRAM_CHAT_ID=-100xxxxxxxxxx
ANALYTICS_TELEGRAM_THREAD_ID=4
REQUEST_TELEGRAM_THREAD_ID=5
```

Commands and operation review notifications are intended to live in the request topic.

## iPhone Shortcut / Siri

The recommended mobile flow is Google Apps Script Web App. This gives you a public HTTPS URL from Google without a domain, VPN or port forwarding.

Apps Script source:

```text
google_apps_script/Code.gs
```

Full setup guide:

```text
docs/apps-script-shortcut.md
```

Short version:

1. Create a Google Apps Script project.
2. Paste `google_apps_script/Code.gs`.
3. Set Script Properties:

```text
SPREADSHEET_ID=<your Google Sheet ID>
API_TOKEN=<same API_TOKEN from .env>
TIMEZONE=Asia/Almaty
```

4. Deploy as Web App:

```text
Run as: Me
Who has access: Anyone
```

5. In iPhone Shortcuts create a command that sends JSON:

```json
{
  "api_token": "same API_TOKEN",
  "voice_text": "Dictated text"
}
```

to your Apps Script Web App URL using POST.

Example Siri phrases:

```text
потратил 100 тенге на шоколадку
купил самсу 1100
продал шоколадку за 100 тенге
вернули деньги за заправку автомобиля 5000 тенге
закинул в копилку 10 тысяч
```

## API Example

```bash
curl -X POST http://127.0.0.1:8000/operations \
  -H "Authorization: Bearer your_long_random_secret" \
  -H "Content-Type: application/json" \
  -d '{
    "operation_type": "Расход",
    "category": "Еда",
    "name": "Кофе",
    "plan": 0,
    "fact": 1200,
    "required": "Нет",
    "recurring": "Нет",
    "paid": "Да",
    "payment_method": "Наличка",
    "comment": "API test"
  }'
```

## Security

Never commit:

- `.env`
- `credentials/*.json`
- Google service account private keys
- Telegram bot tokens
- Apps Script deployment URLs if you consider them private
- real Google Sheet IDs
- real Telegram chat IDs/thread IDs if you do not want them public

This repository includes only examples and placeholders.
