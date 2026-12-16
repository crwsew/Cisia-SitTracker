import os
import re
import json
import hashlib
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

URL = "https://testcisia.it/calendario.php?tolc=cents&lingua=inglese"
TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
STATE_FILE = "cisia_state.json"
DAYS_AHEAD = int(os.getenv("DAYS_AHEAD", "60"))

def normalize(s):
    return re.sub(r"\s+", " ", (s or "").strip()).casefold()

def parse_date(text):
    text = (text or "").strip()
    patterns = ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y")
    for p in patterns:
        try:
            return datetime.strptime(text, p).date()
        except ValueError:
            pass
    return None

def fetch_sessions():
    headers = {"User-Agent": "Mozilla/5.0 (compatible; CEnT-S-availability-check/1.0)"}
    response = requests.get(URL, headers=headers, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    today = datetime.now(ZoneInfo("Europe/Rome")).date()
    end = today + timedelta(days=DAYS_AHEAD)
    sessions = []

    # Parse table rows conservatively: keep complete row text and inspect every cell,
    # rather than assuming a fixed column order that may change on CISIA.
    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if not cells or all(not c for c in cells):
                continue
            row_text = " | ".join(cells)
            n = normalize(row_text)
            if not any(x in n for x in ("cent@casa", "cent@uni", "cent @ casa", "cent @ uni")):
                continue

            is_home = "cent@casa" in n or "cent @ casa" in n
            is_in_person = "cent@uni" in n or "cent @ uni" in n

            # Find a date-like cell and only keep sessions in the requested date window.
            found_date = None
            date_cell = None
            for cell in cells:
                candidate = parse_date(cell)
                if candidate:
                    found_date, date_cell = candidate, cell
                    break
            if not found_date or not (today <= found_date <= end):
                continue

            if is_home:
                mode = "CENT@CASA (Home)"
            elif is_in_person and any(country in n for country in ("turchia", "turkey", "armenia", "armenia", "ermenistan")):
                mode = "CENT@UNI (Turkey/Armenia)"
            else:
                continue

            # Keep full row details for a useful Telegram alert and stable change detection.
            record = {
                "mode": mode,
                "date": found_date.isoformat(),
                "details": row_text
            }
            key = hashlib.sha256((mode + "|" + found_date.isoformat() + "|" + row_text).encode("utf-8")).hexdigest()
            sessions.append({"key": key, **record})

    # Deduplicate identical rows.
    unique = {item["key"]: item for item in sessions}
    return list(unique.values())

def telegram_send(message):
    api = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    response = requests.post(api, data={"chat_id": CHAT_ID, "text": message}, timeout=30)
    response.raise_for_status()

def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

def main():
    current = fetch_sessions()
    previous = load_state()
    current_by_key = {x["key"]: x for x in current}

    # First run: save baseline and send a startup report, not a flood of old alerts.
    if not previous:
        save_state(current_by_key)
        telegram_send(
            "✅ CEnT-S Sentinel started.\\n"
            f"Current matching sessions found: {len(current)}\\n"
            "Monitoring Home sessions and in-person Turkey/Armenia sessions."
        )
        return

    new_items = [x for k, x in current_by_key.items() if k not in previous]
    if new_items:
        for item in new_items:
            telegram_send(
                "🚨 New CEnT-S session detected\\n"
                f"Mode: {item['mode']}\\n"
                f"Date: {item['date']}\\n"
                f"Details: {item['details']}\\n"
                f"Calendar: {URL}"
            )
    else:
        print(f"No new matching sessions. Current: {len(current)}")

    save_state(current_by_key)

if __name__ == "__main__":
    main()
