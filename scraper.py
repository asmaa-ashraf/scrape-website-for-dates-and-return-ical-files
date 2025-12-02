#!/usr/bin/env python3
# scrape_fuerth_playwright.py
# Usage: python scrape_fuerth_playwright.py --street "Musterstraße" --number "12"

import argparse
import json
import re
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from time import sleep
SEARCH_BUTTON_TEXTS = ["Suchen", "Suche", "Search", "Finden", "Anzeigen", "Absenden", "Suchen/Anzeigen", "Suchen & Anzeigen"]
STREET_HINTS = ["input-strasse","straße", "strasse", "street", "str", "straße"]
NUMBER_HINTS = ["nummer","haus", "hausnummer", "nr",  "no", "n."]

def find_input_by_hints(page, hints):
    sleep(5)
    for inp in page.query_selector_all("input"):
        for attr in ("id", "name", "placeholder", "aria-label", "title", "class"):
            val = inp.get_attribute(attr)
            if not val:
                continue
            low = val.lower()
            for h in hints:
                if h in low:
                    print('input is ',h)
                    return inp
    return None


import csv

def save_table_as_dicts(page, selector="xpath=//table"):
    """
    Extract the first matching HTML table from the Playwright page and write it to CSV.
    selector: a Playwright selector (e.g. "xpath=//table[@class='table rest']" or "table.someClass" or "//table" which will be treated as XPath).
    out_path: output CSV path (Windows paths accepted).
    Returns out_path on success, raises on failure.
    """
    # normalize simple xpath shorthand
    sels = page.query_selector_all(selector)
    # evaluate in browser to produce array of rows -> array of cell strings
    dicts={}
    for sel in sels:
        head= sel.query_selector("thead").text_content().strip()
        print('head:  ',head)
        rows = sel.evaluate("""
            el => Array.from(el.querySelectorAll('tr'))
                .map(tr => Array.from(tr.querySelectorAll('th,td'))
                                    .map(td => td.innerText.replace(/\\u00A0/g,' ').trim()))
                .filter(r => r.length > 0)
        """)
        if not rows:
            print("No table rows found for selector: " + selector)
            continue

        dicts[head]=rows

    
    
    return dicts

# iCal export functions
import uuid
from datetime import datetime, date, timezone, timedelta

def _escape_ical_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")

def _format_ical_dt(value):
    # Accepts date/datetime or ISO strings "YYYY-MM-DD" or "YYYY-MM-DDTHH:MM:SS" (optionally ending 'Z')
    if isinstance(value, date) and not isinstance(value, datetime):
        return ("DATE", value.strftime("%Y%m%d"))
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            return ("DATETIME", dt.strftime("%Y%m%dT%H%M%S"))
        # convert to UTC
        utc = dt.astimezone(timezone.utc)
        return ("DATETIME", utc.strftime("%Y%m%dT%H%M%SZ"))
    if isinstance(value, str):
        if "T" in value:
            if value.endswith("Z"):
                parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                return ("DATETIME", parsed.strftime("%Y%m%dT%H%M%SZ"))
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is not None:
                return ("DATETIME", parsed.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
            return ("DATETIME", parsed.strftime("%Y%m%dT%H%M%S"))
        else:
            parsed = datetime.strptime(value, "%Y-%m-%d").date()
            return ("DATE", parsed.strftime("%Y%m%d"))
    raise ValueError("Unsupported date/time value: " + repr(value))

def dict_to_ical_event(ev: dict) -> str:
    uid = ev.get("uid") or str(uuid.uuid4())
    summary = ev.get("summary") or ev.get("title") or "Event"
    description = ev.get("description", "")
    location = ev.get("location", "")
    url = ev.get("url", "")
    dtstamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")

    # DTSTART / DTEND
    start = ev.get("start")
    end = ev.get("end")
    if not start:
        raise ValueError("event dict must include 'start'")

    s_type, s_val = _format_ical_dt(start)
    if end:
        e_type, e_val = _format_ical_dt(end)
    else:
        # for date-only events without end, set DTEND to next day (exclusive)
        if s_type == "DATE":
            end_date = datetime.strptime(s_val, "%Y%m%d").date() + timedelta(days=1)
            e_type, e_val = ("DATE", end_date.strftime("%Y%m%d"))
        else:
            # default 1 hour event
            dt = datetime.strptime(s_val, "%Y%m%dT%H%M%S")
            e_val = (dt + timedelta(hours=1)).strftime("%Y%m%dT%H%M%S")
            e_type = "DATETIME"

    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{dtstamp}",
    ]

    if s_type == "DATE":
        lines.append(f"DTSTART;VALUE=DATE:{s_val}")
        # DTEND for whole-day events should be exclusive
        lines.append(f"DTEND;VALUE=DATE:{e_val}")
    else:
        # Use UTC suffix if present in value; otherwise local / naive time format
        if s_val.endswith("Z"):
            lines.append(f"DTSTART:{s_val}")
            lines.append(f"DTEND:{e_val}")
        else:
            lines.append(f"DTSTART:{s_val}")
            lines.append(f"DTEND:{e_val}")

    if summary:
        lines.append(f"SUMMARY:{_escape_ical_text(summary)}")
    if description:
        lines.append(f"DESCRIPTION:{_escape_ical_text(description)}")
    if location:
        lines.append(f"LOCATION:{_escape_ical_text(location)}")
    if url:
        lines.append(f"URL:{_escape_ical_text(url)}")

    lines.append("END:VEVENT")
    return "\r\n".join(lines)

def write_ical(events, path="events.ics", prod_id="-//fuerth-scraper//EN"):
    """
    events: dict or list of dicts (each event should include at least 'start' and 'summary/title')
    path: output .ics filepath
    """
    if isinstance(events, dict):
        events = [events]

    header = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{prod_id}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    body_lines = []
    for ev in events:
        body_lines.append(dict_to_ical_event(ev))

    footer = ["END:VCALENDAR"]

    content = "\r\n".join(header + body_lines + footer) + "\r\n"
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(content)
    return path


def click_search_button(page):
    for txt in SEARCH_BUTTON_TEXTS:
        btn = page.query_selector(f"button:has-text('{txt}')")
        if btn:
            try:
                btn.click()
                return True
            except Exception:
                pass
    # fallback: try input[type=submit]
    btn = page.query_selector("input[type=submit], button[type=submit]")
    if btn:
        try:
            btn.click()
            return True
        except Exception:
            pass
    return False

def scrape(street, number, start_url="https://abfallwirtschaft.fuerth.eu/"):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page(user_agent="Mozilla/5.0 (compatible; fuerth-scraper/1.0)")
        page.goto(start_url, wait_until="domcontentloaded", timeout=20000)
        print('Page loaded:', page.url)
        # Heuristic: locate separate street and number inputs, or a combined address input.
        # street_input = find_input_by_hints(page, STREET_HINTS)
        street_input = page.wait_for_selector('xpath=//input[@id="input-strasse"]')
        try:
            if street_input:
                try:
                    page.type(street_input, street, delay=100)
                except Exception as e:
                    print(92,e)
                    street_input.fill(f"{street[:-1]}")
            else:
                # fallback: try any visible input that looks like a search/address input
                any_input = page.query_selector("input[type=text], input:not([type]), input[role='combobox']")
                if any_input:
                    any_input.fill(f"{street}")
            sleep(10)
            street1 = street_input.query_selector("xpath=//a")   # ElementHandle or None

            while not street1:
                try:
                    el = page.query_selector("a.dropdown-item.disabled:has-text('Keine Straße gefunden')")
                    if el:
                        print("No street found")
                        break
                    else:
                        print("Street options exist")
                except Exception as e:
                    print(230,e)
                street_input.press("Enter")
                sleep(10)
                street1 = page.wait_for_selector("xpath=//a[contains(@class,'dropdown-item')]")
                if street1:
                    print('clicking',street1.inner_text())
                    street1.click()
                else:
                    print('trying to press enter')
                    sleep(2)
                    street_input.press("ArrowDown")
                    sleep(1)
                    street_input.press("Enter")
            

            sleep(1)
            street_input.press("Enter")
        except Exception as e:
            print(99,e)

        
        try:
            number_input = page.locator('xpath=//select[@id="nummer"]')
            if number_input:
                try:
                    number_input.select_option(label=number)
                except Exception as e:
                    print(130,e)
                    sleep(2)
                    number_input.press("ArrowDown")
                    sleep(1)
                    number_input.press("Enter")
        except Exception as e:
            print(104,e)

        # # Try to submit the form / click search
        # clicked = click_search_button(page)
        # if clicked:
        #     try:
        #         page.wait_for_load_state("networkidle", timeout=10000)
        #     except PlaywrightTimeoutError:
        #         # proceed anyway
        #         pass
        # else:
        #     # try pressing Enter in street input
        #     if street_input:
        #         try:
        #             street_input.press("Enter")
        #             page.wait_for_load_state("networkidle", timeout=8000)
        #         except Exception:
        #             pass

        # Heuristic: wait for result indicators
        possible_texts = ["Abfuhr", "Termine", "Abholung", "Kalender", "Nächste", "Abfall"]
        result_text = ""
        try:
            result_text = save_table_as_dicts(page,selector="xpath=//table")
            print("results:\n",result_text)
        except Exception as e:
            print(281,e)
            for t in possible_texts:
                try:
                    el = page.wait_for_selector(f"text={t}", timeout=3000)
                    if el:
                        # take a reasonably sized surrounding text (body)
                        result_text = page.locator("main").inner_text(timeout=2000) if page.query_selector("main") else page.locator("body").inner_text(timeout=2000)
                        break
                except PlaywrightTimeoutError:
                    continue

        if not result_text:
            # fallback: take visible body text
            try:
                result_text = page.locator("main").inner_text(timeout=2000) if page.query_selector("main") else page.locator("body").inner_text(timeout=2000)
            except Exception:
                result_text = page.content()

        output = {
            "start_url": start_url,
            "final_url": page.url,
            "title": page.title(),
            "street": street,
            "number": number,
            "result_snippet": result_text  # keep output reasonable
        }

        browser.close()
        return output

def main():
    street= 'Bachstraße'
    number=4
    data = scrape(street, number, start_url="https://abfallwirtschaft.fuerth.eu/")
    print(json.dumps(data, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
