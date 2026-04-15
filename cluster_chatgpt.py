#!/usr/bin/env python3
"""
cluster_chatgpt.py
Tag ChatGPT conversations with Ollama (concepts, projects, people, tags, summary)
and merge the enriched entries into enriched_chats.json.

Reuses the same batching + retry logic as the original cluster_topics.py.
"""

import json
import urllib.request
import time
from pathlib import Path

from config import CHATGPT_CHATS_FILE as INPUT_FILE, ENRICHED_FILE, CHATGPT_ENRICHED as PROGRESS_FILE, OLLAMA_URL, OLLAMA_MODEL as MODEL
BATCH_SIZE    = 5

SYSTEM_PROMPT = """You are a personal knowledge graph tagger. Given a conversation title and excerpt, return ONLY valid JSON with no extra text:
{
  "tags": ["tag1", "tag2"],
  "concepts": ["Concept1", "Concept2"],
  "projects": ["ProjectName"],
  "people": ["Name"],
  "summary": "one sentence summary, max 120 chars"
}
Tags: lowercase topics (e.g. programming, career, linux, ai/ml).
Concepts: named tools/frameworks/technologies (title case).
Projects: named projects (e.g. EduAlly, Fredrick-CLAW).
People: names of real people mentioned.
If a field has nothing relevant, use []. No explanation, just JSON."""

def ollama_tag(title, text):
    snippet = f"Title: {title}\n\n{text[:1000]}"
    payload = json.dumps({
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Tag this ChatGPT conversation:\n\n{snippet}"}
        ],
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 300}
    }).encode()

    for attempt in range(3):
        try:
            req = urllib.request.Request(
                OLLAMA_URL, data=payload,
                headers={"Content-Type": "application/json"}, method="POST"
            )
            with urllib.request.urlopen(req, timeout=90) as resp:
                result = json.loads(resp.read())
                content = result["message"]["content"].strip()
                content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
                start, end = content.find("{"), content.rfind("}")
                if start != -1 and end != -1:
                    return json.loads(content[start:end+1])
        except Exception as e:
            print(f"    Attempt {attempt+1} failed: {e}")
            time.sleep(2)
    return {"tags": [], "concepts": [], "projects": [], "people": [], "summary": ""}

def main():
    with open(INPUT_FILE) as f:
        conversations = json.load(f)

    # Load progress (resume if interrupted)
    if PROGRESS_FILE.exists():
        with open(PROGRESS_FILE) as f:
            enriched = json.load(f)
        done_ids = {e["id"] for e in enriched}
        print(f"Resuming — {len(enriched)} already done, {len(conversations)-len(done_ids)} remaining")
    else:
        enriched = []
        done_ids = set()

    remaining = [c for c in conversations if c["id"] not in done_ids]
    total = len(remaining)
    print(f"Tagging {total} conversations with Ollama ({MODEL})...")
    print(f"Estimated time: ~{total * 8 // 60} min")

    for i, convo in enumerate(remaining, 1):
        print(f"  [{i}/{total}] {convo['title'][:60]}...")
        meta = ollama_tag(convo["title"], convo.get("full_text", ""))

        entry = {**convo, **meta}
        enriched.append(entry)
        done_ids.add(convo["id"])

        # Save progress every 10 entries
        if i % 10 == 0:
            with open(PROGRESS_FILE, "w") as f:
                json.dump(enriched, f, indent=2)
            print(f"    Progress saved ({i}/{total})")

    # Final save of progress file
    with open(PROGRESS_FILE, "w") as f:
        json.dump(enriched, f, indent=2)

    print(f"\n✅ Tagged {len(enriched)} ChatGPT conversations")

    # Merge into enriched_chats.json
    with open(ENRICHED_FILE) as f:
        existing = json.load(f)

    # Remove any old chatgpt entries (for clean re-run)
    existing = [e for e in existing if e.get("source") != "chatgpt"]
    merged   = existing + enriched
    merged.sort(key=lambda x: x.get("create_time", 0))

    with open(ENRICHED_FILE, "w") as f:
        json.dump(merged, f, indent=2)

    print(f"   Merged into enriched_chats.json ({len(merged)} total entries)")
    print(f"   Sources: Gemini={sum(1 for e in merged if e.get('source')=='gemini')}, "
          f"OpenClaw={sum(1 for e in merged if e.get('source')=='openclaw')}, "
          f"ChatGPT={sum(1 for e in merged if e.get('source')=='chatgpt')}")
    print("\nNext step: run generate_vault.py to rebuild the vault")

if __name__ == "__main__":
    main()
