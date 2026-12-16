
import os
import re
import json
import hashlib
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

URL = "https://testcisia.it/calendario.php?tolc=cents&lingua=inglese"
TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
STATE_FILE = "cisia_state.json"
DAYS_AHEAD = int(os.getenv("DAYS_AHEAD", "60"))

def clean(text):
    return re.sub(r"\s+", " ", text or "").strip()

def norm(text):
    return clean(text).casefold()

def parse_date(text):
    text = clean(text)
    formats = [
        "%d/%m/%Y", "%d-%m-%Y",
        "%Y-%m-%d", "%d/%m/%y"
    ]
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None

def send_telegram(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    response = requests.post(
        url,
        data={"chat_id": CHAT_ID, "text": message},
        timeout=30
    )
    response.raise_for_status()

def fetch_sessions():
    response = requests.get(
        URL,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    today = datetime.now(ZoneInfo("Europe/Rome")).date()
    end_date = today + timedelta(days=DAYS_AHEAD)

    sessions = {}

    for table in soup.find_all("table"):
        rows = table.find_all("tr")

        for row in rows:
            cells = [
                clean(cell.get_text(" ", strip=True))
                for cell in row.find_all(["td", "th"])
            ]

            
            if len(cells) == 9:
                mode, university, region, country, city, deadline, seats, status, test_date = cells

            elif len(cells) == 8:
                mode, university, region, city, deadline, seats, status, test_date = cells
                country = ""

            else:
                continue


            mode, university, region, country, city, deadline, seats, status, test_date = cells

            mode_n = norm(mode)
            location = norm(" ".join([region, country, city]))

            if "cent@casa" in mode_n:
                selected_mode = "CENT@CASA (Home)"

            elif "cent@uni" in mode_n:
                if not any(x in location for x in [
                    "turchia", "turkey", "turkiye",
                    "armenia", "ermenistan"
                ]):
                    continue

                selected_mode = "CENT@UNI (Turkey/Armenia)"

            else:
                continue

            exam_date = parse_date(test_date)

            if not exam_date:
                continue

            if not today <= exam_date <= end_date:
                continue

            seat_match = re.search(r"\d+", seats)
            seat_count = int(seat_match.group()) if seat_match else None

            status_n = norm(status)

            available = (
                (seat_count is not None and seat_count > 0)
                or any(word in status_n for word in [
                    "open", "available",
                    "disponibile", "aperto",
                    "iscrizioni aperte"
                ])
            )

            identity = "|".join([
                selected_mode,
                norm(university),
                norm(city),
                exam_date.isoformat()
            ])

            sessions[identity] = {
                "mode": selected_mode,
                "university": university,
                "region": region,
                "country": country,
                "city": city,
                "deadline": deadline,
                "seats": seats,
                "status": status,
                "available": available,
                "date": exam_date.isoformat()
            }

    if not sessions:
        print("No matching sessions found. Check calendar structure.")
    else:
        print(f"Found {len(sessions)} matching sessions.")

    return sessions

def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None

def save_state(data):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def describe(item):
    return (
        f"Mode: {item['mode']}\n"
        f"University: {item['university']}\n"
        f"Country: {item['country']}\n"
        f"City: {item['city']}\n"
        f"Exam date: {item['date']}\n"
        f"Seats: {item['seats']}\n"
        f"Status: {item['status']}\n"
        f"Registration deadline: {item['deadline']}\n"
        f"Calendar: {URL}"
    )

def main():
    current = fetch_sessions()
    previous = load_state()

    if previous is None:
        save_state(current)

        available = [
            item for item in current.values()
            if item["available"]
        ]

        send_telegram(
            "CEnT-S Sentinel started!\n"
            f"Matching sessions: {len(current)}\n"
            f"Available sessions: {len(available)}"
        )

        for item in available[:10]:
            send_telegram(
                "OPEN SESSION FOUND\n\n" + describe(item)
            )

        return

    for key, item in current.items():
        old = previous.get(key)

        if old is None:
            send_telegram(
                "NEW CEnT-S SESSION\n\n" + describe(item)
            )

        elif (
            old.get("seats") != item["seats"]
            or old.get("status") != item["status"]
            or old.get("available") != item["available"]
        ):
            if not old.get("available") and item["available"]:
                title = "CAPACITY REOPENED"
            else:
                title = "CAPACITY OR STATUS CHANGED"

            send_telegram(title + "\n\n" + describe(item))

    save_state(current)

    print(
        f"Check complete: {len(current)} sessions monitored."
    )

if __name__ == "__main__":
    main()
