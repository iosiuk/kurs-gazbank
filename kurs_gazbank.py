import json
import os
import re

import requests

DB_FILE = "db.txt"

def extract_main_rates(data):
    """Повертає валідні main-дані або None."""
    if not data or not data.get("main"):
        return None

    main = data["main"]
    buy = main.get("buy")
    sell = main.get("sell")
    date = main.get("date")

    if not all([buy, sell, date]):
        return None

    return {"buy": buy, "sell": sell, "date": date}


def make_message(main):
    return f"{main['buy']/100:.2f} / {main['sell']/100:.2f} станом на {main['date']}"


def telegram_bot_sendmessage(bot_message, bot_chatID):
    bot_token = os.environ["TELEGRAM_BOT_TOKEN"]
    response = requests.get(
        f"https://api.telegram.org/bot{bot_token}/sendMessage",
        params={"chat_id": bot_chatID, "parse_mode": "Markdown", "text": bot_message},
        timeout=30,
    )
    if response.status_code != 200:
        print("Telegram error:", response.json())
    return response.json()


def get_usd_kurs_from_ukrgasbank():
    """Тягне курс USD (у відділеннях) з ugb.ua.

    Курси вшиті в Next.js-розмітку сторінки як JSON:
    "code":"USD" ... "rates":[{"type":"cash","buyRate":"45.0000",...}],"date":"2026-11-30"
    """
    try:
        response = requests.get(
            "https://ugb.ua/",
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "uk-UA,uk;q=0.9",
            },
            timeout=30,
        )
        response.raise_for_status()
        text = response.text.replace('\\"', '"')

        match = re.search(
            r'"code":"USD"[^\[]*?"rates":(\[[^\]]*\]),"date":"(\d{4})-(\d{2})-(\d{2})"',
            text,
        )
        if not match:
            return {"error": "USD rates block not found on ugb.ua"}

        rates = json.loads(match.group(1))
        cash = next((r for r in rates if r.get("type") == "cash"), None)
        if not cash:
            return {"error": "cash rate not found"}

        year, month, day = match.group(2), match.group(3), match.group(4)
        return {
            "main": {
                # У копійках, як і раніше (make_message ділить на 100).
                "buy": int(round(float(cash["buyRate"]) * 100)),
                "sell": int(round(float(cash["sellRate"]) * 100)),
                "date": f"{day}.{month}.{year}",
            }
        }

    except Exception as e:
        return {"error": str(e)}


def read_db():
    """Зчитує попередній валідний стан з db.txt (якщо є)."""
    if not os.path.exists(DB_FILE):
        return None

    with open(DB_FILE, "r", encoding="utf-8") as f:
        content = f.read().strip()

    if not content:
        return None

    # Новий формат: JSON з полями buy/sell/date.
    try:
        data = json.loads(content)
        if all(k in data for k in ("buy", "sell", "date")):
            return {"buy": data["buy"], "sell": data["sell"], "date": data["date"]}
    except json.JSONDecodeError:
        pass

    # Старий формат: "42.95 / 43.45 станом на 02.03.2026".
    try:
        rates, date = content.split(" станом на ")
        buy_str, sell_str = [x.strip() for x in rates.split("/")]
        return {"buy": int(round(float(buy_str) * 100)), "sell": int(round(float(sell_str) * 100)), "date": date.strip()}
    except Exception:
        return None


def write_db(value):
    """Записує новий валідний стан в db.txt у форматі JSON."""
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)


if __name__ == "__main__":
    result = get_usd_kurs_from_ukrgasbank()
    main = extract_main_rates(result)
    if not main:
        print("Помилка: не вдалося отримати валідні дані. Нічого не надсилаю.", (result or {}).get("error"))
        raise SystemExit(0)

    message = make_message(main)
    print(message)

    old_main = read_db()

    # Надсилаємо тільки якщо змінився курс або дата.
    if (
        old_main is None
        or main["buy"] != old_main["buy"]
        or main["sell"] != old_main["sell"]
        or main["date"] != old_main["date"]
    ):
        print("Нові дані, надсилаю повідомлення…")
        for chat_id in os.environ["TELEGRAM_CHAT_IDS"].split(","):
            if chat_id.strip():
                telegram_bot_sendmessage(message, chat_id.strip())
        write_db(main)
    else:
        print("Дані не змінились — нічого не надсилаю.")
