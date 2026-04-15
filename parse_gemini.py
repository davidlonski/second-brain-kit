#!/usr/bin/env python3
"""
parse_gemini.py
Parse Gemini MyActivity.html → gemini_chats.json
Each entry: { date, timestamp, prompt, response }
"""

import json
import re
import sys
from pathlib import Path
from html.parser import HTMLParser
import html

from config import GEMINI_EXPORT_HTML as INPUT, GEMINI_CHATS_FILE as OUTPUT


def clean(text):
    text = html.unescape(text)
    text = text.replace("\xa0", " ").replace("\u202f", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_html(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()

    # Each exchange lives in a content-cell div
    # Pattern: "Prompted <prompt text> <timestamp> <response text>"
    cell_pattern = re.compile(
        r'<div class="content-cell[^"]*"[^>]*>(.*?)</div>',
        re.DOTALL
    )

    cells = cell_pattern.findall(content)

    entries = []
    i = 0
    while i < len(cells):
        cell = cells[i]
        cell_text = re.sub(r"<[^>]+>", " ", cell)
        cell_text = clean(cell_text)

        if not cell_text.startswith("Prompted"):
            i += 1
            continue

        # Remove "Prompted" prefix
        cell_text = re.sub(r"^Prompted\s*", "", cell_text)

        # Extract timestamp (e.g. "Apr 11, 2026, 2:46:47 PM EDT")
        ts_match = re.search(
            r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d+,\s+\d{4},\s+[\d:]+\s+[AP]M\s+\w+",
            cell_text
        )

        if ts_match:
            ts_str = ts_match.group(0)
            ts_pos = ts_match.start()
            prompt_text = cell_text[:ts_pos].strip()
            after_ts = cell_text[ts_match.end():].strip()
        else:
            # fallback: just date
            ts_match2 = re.search(
                r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d+,\s+\d{4}",
                cell_text
            )
            if ts_match2:
                ts_str = ts_match2.group(0)
                ts_pos = ts_match2.start()
                prompt_text = cell_text[:ts_pos].strip()
                after_ts = cell_text[ts_match2.end():].strip()
            else:
                ts_str = ""
                prompt_text = cell_text
                after_ts = ""

        # Parse date into ISO
        date_iso = parse_date(ts_str)

        # Response is embedded in the same cell after the timestamp
        response_text = after_ts.strip()

        # Skip boilerplate-only entries
        if not prompt_text or len(prompt_text) < 3:
            i += 1
            continue

        entries.append({
            "date": date_iso,
            "timestamp": ts_str,
            "prompt": prompt_text,
            "response": response_text,
            "source": "gemini"
        })

        i += 1

    return entries


def parse_date(ts_str):
    """Convert 'Apr 11, 2026, 2:46:47 PM EDT' → '2026-04-11'"""
    month_map = {
        "Jan": "01", "Feb": "02", "Mar": "03", "Apr": "04",
        "May": "05", "Jun": "06", "Jul": "07", "Aug": "08",
        "Sep": "09", "Oct": "10", "Nov": "11", "Dec": "12"
    }
    m = re.match(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d+),\s+(\d{4})", ts_str)
    if m:
        month, day, year = m.group(1), m.group(2).zfill(2), m.group(3)
        return f"{year}-{month_map[month]}-{day}"
    return ""


if __name__ == "__main__":
    print(f"Parsing {INPUT}...")
    entries = parse_html(INPUT)
    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)
    print(f"✅ Wrote {len(entries)} entries → {OUTPUT}")

    # Stats
    dates = [e["date"] for e in entries if e["date"]]
    if dates:
        print(f"   Date range: {min(dates)} → {max(dates)}")
    blank_responses = sum(1 for e in entries if not e["response"])
    print(f"   Entries with no response captured: {blank_responses}")
