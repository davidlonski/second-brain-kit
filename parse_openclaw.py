#!/usr/bin/env python3
"""
parse_openclaw.py
Extract OpenClaw session conversations from sqlite DBs → openclaw_sessions.json
Each entry: { date, agent, role, text, source }
"""

import json
import sqlite3
import re
from pathlib import Path
from datetime import datetime, timezone

MEMORY_DIR = Path.home() / ".openclaw/memory"
OUTPUT = Path(__file__).parent / "openclaw_sessions.json"
AGENTS = ["main", "general", "coder", "power", "automation"]


def extract_sessions(agent):
    db_path = MEMORY_DIR / f"{agent}.sqlite"
    if not db_path.exists():
        print(f"  Skipping {agent} — no DB found")
        return []

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT path, text, updated_at
            FROM chunks
            WHERE source = 'sessions'
            ORDER BY path, updated_at
        """)
        rows = cur.fetchall()
    except Exception as e:
        print(f"  Error reading {agent}: {e}")
        conn.close()
        return []

    conn.close()

    entries = []
    for path, text, updated_at in rows:
        # Extract date from path e.g. sessions/main/2026-04-12.md
        date_match = re.search(r"(\d{4}-\d{2}-\d{2})", path)
        date = date_match.group(1) if date_match else ""

        # Parse conversation turns from markdown
        # Format: [USER @ timestamp] text  or  [ASSISTANT @ timestamp] text
        turns = parse_turns(text)
        for turn in turns:
            entries.append({
                "date": date,
                "agent": agent,
                "role": turn["role"],
                "text": turn["text"],
                "turn_timestamp": turn.get("timestamp", ""),
                "source": "openclaw"
            })

    return entries


def parse_turns(text):
    """Parse [USER @ ...] / [ASSISTANT @ ...] blocks from session markdown."""
    turns = []

    # Try structured format first
    pattern = re.compile(
        r"\[(USER|ASSISTANT)\s*@\s*([^\]]*)\]\s*(.*?)(?=\[(USER|ASSISTANT)\s*@|\Z)",
        re.DOTALL | re.IGNORECASE
    )
    matches = list(pattern.finditer(text))

    if matches:
        for m in matches:
            role = m.group(1).lower()
            ts = m.group(2).strip()
            content = m.group(3).strip()
            if content:
                turns.append({"role": role, "timestamp": ts, "text": content})
        return turns

    # Fallback: treat whole chunk as assistant content
    if text.strip():
        turns.append({"role": "assistant", "timestamp": "", "text": text.strip()})
    return turns


if __name__ == "__main__":
    all_entries = []
    for agent in AGENTS:
        print(f"Parsing {agent}...")
        entries = extract_sessions(agent)
        print(f"  → {len(entries)} turns")
        all_entries.extend(entries)

    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(all_entries, f, indent=2, ensure_ascii=False)

    print(f"\n✅ Wrote {len(all_entries)} total turns → {OUTPUT}")

    dates = [e["date"] for e in all_entries if e["date"]]
    if dates:
        print(f"   Date range: {min(dates)} → {max(dates)}")

    agents_found = set(e["agent"] for e in all_entries)
    print(f"   Agents: {', '.join(sorted(agents_found))}")
