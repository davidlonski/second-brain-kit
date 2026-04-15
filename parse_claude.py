#!/usr/bin/env python3
"""
parse_claude.py
Parse Claude AI export → claude_chats.json

⚠️  PLACEHOLDER — This script needs to be written when a Claude export is available.

AGENT INSTRUCTIONS:
  When a user drops a Claude export folder into the chat, do the following:
  1. List the contents of their export folder to understand the format
  2. Identify how conversations are structured (JSON? folders? one file per chat?)
  3. Write this script following the same output format as parse_chatgpt.py:
     Each entry should be a dict with:
       {
         "source":      "claude",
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
  4. Output: claude_chats.json in the same directory as this script
  5. Update cluster_claude.py (or reuse cluster_chatgpt.py with source="claude")
  6. Update generate_vault.py to handle source="claude" → Daily/Claude/YYYY-MM-DD/
  7. Update config.py: set CLAUDE_EXPORT_DIR to their export path

KNOWN CLAUDE EXPORT FORMAT (as of early 2026):
  - Anthropic sends a zip containing conversations.json
  - conversations.json is a list of conversation objects
  - Each conversation has: uuid, name, created_at, updated_at, chat_messages[]
  - Each chat_message has: uuid, sender ("human"/"assistant"), text, created_at, attachments[]
  - Attachments may include images or files

TODO: Verify format against actual export, then implement.
"""

from config import CLAUDE_EXPORT_DIR, SCRIPT_DIR
from pathlib import Path
import json

OUTPUT = SCRIPT_DIR / "claude_chats.json"


def main():
    if not CLAUDE_EXPORT_DIR or not Path(CLAUDE_EXPORT_DIR).exists():
        print("❌ CLAUDE_EXPORT_DIR not set or doesn't exist in config.py")
        print("   Set it to the path of your extracted Claude export folder.")
        return

    print("⚠️  parse_claude.py is a placeholder — it needs to be implemented.")
    print("   Drop your Claude export folder into OpenClaw and ask the agent to write this script.")


if __name__ == "__main__":
    main()
