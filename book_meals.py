import os
import re
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

URL = "https://nestora.rathinam.in/"
TOMORROW = (datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(days=1)).date()
DRY_RUN = os.getenv("DRY_RUN") == "true"
QUIET = os.getenv("QUIET") == "true"  # backup run: no mail if already booked
BOOK = re.compile("book meal", re.I)


def send_mail(subject, body, screenshot=None):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = os.environ["MAIL_TO"]
    msg.set_content(body)
    if screenshot:
        msg.add_attachment(screenshot, maintype="image", subtype="png",
                           filename="page.png")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        s.send_message(msg)


def open_tomorrow(page):
    page.get_by_role("button", name=re.compile("tomorrow", re.I)).click()
    page.wait_for_timeout(3000)


def meal_row(page, start, other):
    # The meal row is found by its serving time
    row = page.locator(
        f'xpath=//div[contains(., "{start}") and not(contains(., "{other}"))'
        ' and .//button]').first
    row.wait_for()
    return row


def book(page, name, start, other):
    row = meal_row(page, start, other)
    button = row.get_by_role("button", name=BOOK)
    if button.count() == 0:
        if "pass available" in row.inner_text().lower():
            return "already booked"
        raise RuntimeError(f"{name}: no Book Meal button and not booked")
    if DRY_RUN:
        return "not booked (test run, nothing clicked)"

    button.click()
    if name == "Dinner":
        popup = page.locator(
            'xpath=//div[contains(., "Preference Toggle") and .//button'
            '[contains(translate(., "confirm", "CONFIRM"), "CONFIRM")]]').last
        popup.wait_for()
        # Popup opens on VEG, so click the switch once for NON-VEG
        popup.locator(
            'xpath=.//*[normalize-space()="VEG" or normalize-space()="Veg"]'
            '/following-sibling::*[1]').click()
        page.wait_for_timeout(500)
        popup.get_by_role("button", name=re.compile("confirm", re.I)).click()
    page.wait_for_timeout(4000)

    # Reload and check that the booking was really saved
    page.reload()
    open_tomorrow(page)
    row = meal_row(page, start, other)
    text = row.inner_text().lower()
    if row.get_by_role("button", name=BOOK).count() or "pass available" not in text:
        raise RuntimeError(f"{name}: clicked, but booking is not showing")
    if name == "Dinner" and "non-veg" not in text:
        raise RuntimeError("Dinner booked, but NOT as non-veg. Please change it.")
    return "booked now"


def main():
    skip = [d.strip() for d in os.getenv("SKIP_DATES", "").split(",")]
    if TOMORROW.isoformat() in skip:
        print("Skipped date:", TOMORROW)
        return
    if TOMORROW.weekday() > 4 and not DRY_RUN:
        print("Tomorrow is a weekend, nothing to book")
        return

    results, failed, shot = [], False, None
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1400, "height": 900},
                                timezone_id="Asia/Kolkata")
        try:
            page.goto(URL)
            page.get_by_placeholder("Email").fill(os.environ["FOOD_EMAIL"])
            page.get_by_placeholder("Password").fill(os.environ["FOOD_PASSWORD"])
            page.get_by_role("button", name="Login", exact=True).click()
            open_tomorrow(page)
            for meal in (("Lunch", "12:30 PM", "07:30 PM"),
                         ("Dinner", "07:30 PM", "12:30 PM")):
                try:
                    results.append(f"{meal[0]}: {book(page, *meal)}")
                except Exception as e:
                    failed = True
                    results.append(f"{meal[0]}: FAILED - {e}")
                    shot = page.screenshot()
                    page.reload()
                    open_tomorrow(page)
        except Exception as e:
            failed = True
            results.append(f"FAILED - {e}")
            shot = page.screenshot()
        browser.close()

    body = f"Date: {TOMORROW:%a %d %b %Y}\n\n" + "\n".join(results)
    if failed:
        body += f"\n\nPlease book yourself before 9 PM: {URL}"
    print(body)
    if failed or not (QUIET and "booked now" not in body):
        status = "FAILED" if failed else "OK"
        send_mail(f"Food booking {status} - {TOMORROW:%d %b}", body, shot)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()