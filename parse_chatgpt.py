#!/usr/bin/env python3
"""
parse_chatgpt.py
Parse ChatGPT export JSON files into chatgpt_chats.json,
matching the format used by enriched_chats.json (pre-clustering).

ChatGPT export format:
  conversations-000.json, conversations-001.json
  Each conversation has: id, title, create_time, mapping (tree of messages)

Output: chatgpt_chats.json
  [{
    "source": "chatgpt",
    "id": "...",
    "title": "...",
    "date": "YYYY-MM-DD",
    "timestamp": "HH:MM",
    "prompt": "full user text (first turn)",
    "response": "full assistant text (first turn)",
    "full_text": "all turns concatenated",
    "create_time": 1234567890.0
  }, ...]
"""

import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from config import CHATGPT_EXPORT_DIR as EXPORT_DIR, CHATGPT_CHATS_FILE as OUTPUT

# Build lookup: file_id_prefix -> actual filename
def build_image_lookup(export_dir):
    lookup = {}
    for f in Path(export_dir).rglob('*'):
        if not f.is_file():
            continue
        name = f.name
        if name.startswith('file_'):
            prefix = name.split('-')[0]
            lookup[prefix] = name
        elif name.startswith('file-'):
            parts = name.split('-')
            prefix = '-'.join(parts[:2])
            lookup[prefix] = name
    return lookup

IMAGE_LOOKUP = build_image_lookup(EXPORT_DIR)

def extract_images(mapping):
    """Extract referenced image filenames from a conversation's message mapping."""
    images = []
    seen = set()
    for node in mapping.values():
        msg = node.get('message')
        if not msg:
            continue
        for part in msg.get('content', {}).get('parts', []):
            if not isinstance(part, dict):
                continue
            ptr = part.get('asset_pointer', '')
            if not ptr:
                continue
            file_id = ptr.replace('file-service://', '').replace('sediment://', '')
            if file_id in IMAGE_LOOKUP and file_id not in seen:
                images.append(IMAGE_LOOKUP[file_id])
                seen.add(file_id)
    return images

def extract_thread(mapping, current_node_id):
    """Walk parent links from current_node back to root, then forward to extract the main thread."""
    path = []
    node_id = current_node_id
    visited = set()
    while node_id and node_id in mapping and node_id not in visited:
        visited.add(node_id)
        path.append(node_id)
        parent = mapping[node_id].get("parent")
        if parent == node_id:
            break
        node_id = parent
    path.reverse()

    messages = []
    for nid in path:
        node = mapping.get(nid, {})
        msg  = node.get("message")
        if not msg:
            continue
        role = msg.get("author", {}).get("role", "")
        if role not in ("user", "assistant"):
            continue
        content = msg.get("content", {})
        # content.parts can contain strings or dicts (for images, code, etc.)
        parts = content.get("parts", [])
        text_parts = []
        for p in parts:
            if isinstance(p, str) and p.strip():
                text_parts.append(p.strip())
            elif isinstance(p, dict):
                # Could be image, tether, etc. — extract text if present
                if "text" in p:
                    text_parts.append(str(p["text"]).strip())
        text = "\n".join(text_parts).strip()
        if text:
            messages.append({
                "role": role,
                "text": text,
                "create_time": msg.get("create_time") or 0,
            })
    return messages

def parse_conversation(convo):
    mapping      = convo.get("mapping", {})
    current_node = convo.get("current_node", "")
    title        = convo.get("title", "").strip()
    create_time  = convo.get("create_time") or 0

    messages = extract_thread(mapping, current_node)
    if not messages:
        return None

    # Date/time from create_time (Unix timestamp)
    dt = datetime.fromtimestamp(create_time, tz=timezone.utc).astimezone()
    date      = dt.strftime("%Y-%m-%d")
    timestamp = dt.strftime("%I:%M %p").lstrip("0")

    # First user message = "prompt", first assistant = "response"
    prompt   = next((m["text"] for m in messages if m["role"] == "user"), "")
    response = next((m["text"] for m in messages if m["role"] == "assistant"), "")

    # Full text: all turns for clustering context
    full_text = "\n\n".join(
        f"[{m['role'].title()}]: {m['text'][:800]}"
        for m in messages[:8]  # cap at 8 turns to keep context manageable
    )

    images = extract_images(mapping)

    return {
        "source":      "chatgpt",
        "id":          convo.get("id") or convo.get("conversation_id", ""),
        "title":       title,
        "date":        date,
        "timestamp":   timestamp,
        "prompt":      prompt[:2000],
        "response":    response[:2000],
        "full_text":   full_text,
        "create_time": create_time,
        "model":       convo.get("default_model_slug", ""),
        "images":      images,
    }

def main():
    all_conversations = []

    for shard in sorted(EXPORT_DIR.glob("conversations-*.json")):
        print(f"Parsing {shard.name}...")
        with open(shard) as f:
            convos = json.load(f)
        for c in convos:
            parsed = parse_conversation(c)
            if parsed:
                all_conversations.append(parsed)

    # Sort by create_time
    all_conversations.sort(key=lambda x: x["create_time"])

    print(f"\n✅ Parsed {len(all_conversations)} ChatGPT conversations")

    # Date range
    if all_conversations:
        first = all_conversations[0]
        last  = all_conversations[-1]
        print(f"   Date range: {first['date']} → {last['date']}")

    with open(OUTPUT, "w") as f:
        json.dump(all_conversations, f, indent=2)
    print(f"   Saved to: {OUTPUT}")

if __name__ == "__main__":
    main()
