#!/usr/bin/env python3
"""
parse_grok.py
Parse Grok (xAI) export → grok_chats.json

⚠️  PLACEHOLDER — This script needs to be written when a Grok export is available.

AGENT INSTRUCTIONS:
  When a user drops a Grok export folder into the chat, do the following:
  1. List the contents of their export folder to understand the format
  2. Identify how conversations are structured (JSON? CSV? one file per chat?)
  3. Write this script following the same output format as parse_chatgpt.py:
     Each entry should be a dict with:
       {
         "source":      "grok",
         "id":          "<unique conversation id>",
         "title":       "<conversation title or first user message truncated>",
         "date":        "YYYY-MM-DD",
         "timestamp":   "HH:MM AM/PM",
         "prompt":      "<first user message, max 2000 chars>",
         "response":    "<first assistant message, max 2000 chars>",
         "full_text":   "<all turns concatenated, max 8 turns>",
         "create_time": <unix timestamp float>,
         "model":       "<model slug if available, else ''>",
         "images":      ["<filename>", ...]  # any images attached
       }
  4. Output: grok_chats.json in the same directory as this script
  5. Update cluster_grok.py (or reuse cluster_chatgpt.py with source="grok")
  6. Update generate_vault.py to handle source="grok" → Daily/Grok/YYYY-MM-DD/
  7. Update config.py: set GROK_EXPORT_DIR to their export path

KNOWN GROK EXPORT FORMAT (as of early 2026):
  - Grok data comes through X/Twitter's data download archive
  - Request at: x.com → Settings → Your Account → Download an archive of your data
  - The archive contains grok-conversations.js or similar
  - Format likely mirrors X's data export style (JS files with window.YTD.* assignments)
  - May need to strip the JS wrapper to get raw JSON

TODO: Verify format against actual export, then implement.
"""

from config import GROK_EXPORT_DIR, SCRIPT_DIR
from pathlib import Path
import json

OUTPUT = SCRIPT_DIR / "grok_chats.json"


def main():
    if not GROK_EXPORT_DIR or not Path(GROK_EXPORT_DIR).exists():
        print("❌ GROK_EXPORT_DIR not set or doesn't exist in config.py")
        print("   Set it to the path of your extracted Grok/X export folder.")
        return

    print("⚠️  parse_grok.py is a placeholder — it needs to be implemented.")
    print("   Drop your Grok export folder into OpenClaw and ask the agent to write this script.")


if __name__ == "__main__":
    main()
