#!/usr/bin/env python3
"""
cluster_topics.py
Send conversations to Ollama (qwen2.5:14b) in batches for topic tagging.
Input:  gemini_chats.json + openclaw_sessions.json
Output: enriched_chats.json
"""

import json
import time
import urllib.request
import urllib.error
from pathlib import Path

from config import GEMINI_CHATS_FILE as GEMINI_FILE, OPENCLAW_SESSIONS as OPENCLAW_FILE, ENRICHED_FILE as OUTPUT, SCRIPT_DIR, OLLAMA_URL, OLLAMA_MODEL as MODEL
PROGRESS_FILE = SCRIPT_DIR / "cluster_progress.json"
BATCH_SIZE  = 8   # conversations per Ollama call
MAX_RETRIES = 3

SYSTEM_PROMPT = """You are a personal knowledge graph tagger. For each conversation provided, extract structured metadata.
Return ONLY a valid JSON array, one object per conversation, in the same order. No explanation, no markdown, just JSON.

Each object must have:
{
  "tags": ["tag1", "tag2"],          // 1-3 lowercase topic tags (e.g. "programming", "career", "linux", "ai/ml")
  "concepts": ["Concept1"],          // named technologies, tools, frameworks (title case, e.g. "Docker", "Flask", "OpenClaw")
  "projects": ["ProjectName"],       // named projects if mentioned (e.g. "EduAlly", "Fredrick-CLAW")
  "people": ["Name"],                // people mentioned by name (first name or full name)
  "summary": "one sentence summary"  // what this conversation was about, max 120 chars
}

If a field has nothing, use an empty array []. Keep summaries concise and factual."""


def ollama_chat(messages, retries=0):
    payload = json.dumps({
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 1500}
    }).encode("utf-8")

    req = urllib.request.Request(
        OLLAMA_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            return result["message"]["content"]
    except Exception as e:
        if retries < MAX_RETRIES:
            print(f"    Retry {retries+1}/{MAX_RETRIES} after error: {e}")
            time.sleep(3)
            return ollama_chat(messages, retries + 1)
        print(f"    ⚠️  Failed after {MAX_RETRIES} retries: {e}")
        return None


def build_batch_prompt(batch):
    """Format a batch of conversations for the LLM."""
    parts = []
    for idx, entry in enumerate(batch):
        if entry["source"] == "gemini":
            convo = f"Prompt: {entry['prompt'][:600]}"
            if entry.get("response"):
                convo += f"\nResponse: {entry['response'][:400]}"
        else:
            convo = f"[{entry.get('agent','?')} / {entry.get('role','?')}]: {entry['text'][:800]}"
        parts.append(f"Conversation {idx+1}:\n{convo}")
    return "\n\n---\n\n".join(parts)


def parse_llm_response(response_text, batch_size):
    """Extract JSON array from LLM response, handling common issues."""
    if not response_text:
        return None

    # Strip markdown code fences
    text = response_text.strip()
    text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()

    # Find JSON array
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1:
        return None

    try:
        parsed = json.loads(text[start:end+1])
        if isinstance(parsed, list) and len(parsed) == batch_size:
            return parsed
        # Sometimes LLM returns fewer — pad with blanks
        if isinstance(parsed, list):
            while len(parsed) < batch_size:
                parsed.append({"tags": [], "concepts": [], "projects": [], "people": [], "summary": ""})
            return parsed[:batch_size]
    except json.JSONDecodeError:
        pass
    return None


def load_progress():
    if PROGRESS_FILE.exists():
        with open(PROGRESS_FILE) as f:
            return json.load(f)
    return {"processed": 0, "results": []}


def save_progress(progress):
    with open(PROGRESS_FILE, "w") as f:
        json.dump(progress, f)


def merge_openclaw_into_days(openclaw_entries):
    """Group OpenClaw turns by (date, agent) into single conversation entries."""
    from collections import defaultdict
    groups = defaultdict(list)
    for e in openclaw_entries:
        key = (e["date"], e["agent"])
        groups[key].append(e)

    merged = []
    for (date, agent), turns in sorted(groups.items()):
        text_parts = []
        for t in turns:
            role = t["role"].capitalize()
            text_parts.append(f"[{role}]: {t['text'][:300]}")
        merged.append({
            "date": date,
            "agent": agent,
            "text": "\n".join(text_parts[:20]),  # cap at 20 turns for prompt size
            "source": "openclaw"
        })
    return merged


if __name__ == "__main__":
    print("Loading data...")
    with open(GEMINI_FILE) as f:
        gemini = json.load(f)
    with open(OPENCLAW_FILE) as f:
        openclaw_raw = json.load(f)

    openclaw = merge_openclaw_into_days(openclaw_raw)
    print(f"  Gemini entries:   {len(gemini)}")
    print(f"  OpenClaw entries: {len(openclaw)} (grouped by day/agent)")

    all_entries = gemini + openclaw
    total = len(all_entries)

    # Load progress (resume if interrupted)
    progress = load_progress()
    start_idx = progress["processed"]
    results = progress["results"]

    if start_idx > 0:
        print(f"  Resuming from entry {start_idx}/{total}")

    print(f"\nStarting clustering with {MODEL} (batch size {BATCH_SIZE})...")
    print(f"Estimated batches: {(total - start_idx + BATCH_SIZE - 1) // BATCH_SIZE}\n")

    i = start_idx
    batch_num = 0
    t_start = time.time()

    while i < total:
        batch = all_entries[i:i+BATCH_SIZE]
        batch_num += 1

        prompt_text = build_batch_prompt(batch)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Tag these {len(batch)} conversations:\n\n{prompt_text}"}
        ]

        response = ollama_chat(messages)
        parsed = parse_llm_response(response, len(batch)) if response else None

        if parsed:
            for j, entry in enumerate(batch):
                enriched = dict(entry)
                meta = parsed[j]
                enriched["tags"]     = meta.get("tags", [])
                enriched["concepts"] = meta.get("concepts", [])
                enriched["projects"] = meta.get("projects", [])
                enriched["people"]   = meta.get("people", [])
                enriched["summary"]  = meta.get("summary", "")
                results.append(enriched)
        else:
            # Save untagged entries with empty metadata
            print(f"    ⚠️  Batch {batch_num} failed — saving untagged")
            for entry in batch:
                enriched = dict(entry)
                enriched["tags"] = enriched["concepts"] = enriched["projects"] = enriched["people"] = []
                enriched["summary"] = ""
                results.append(enriched)

        i += len(batch)

        # Progress report every 10 batches
        if batch_num % 10 == 0:
            elapsed = time.time() - t_start
            rate = (i - start_idx) / elapsed if elapsed > 0 else 1
            eta = (total - i) / rate if rate > 0 else 0
            print(f"  [{i}/{total}] {batch_num} batches done | {rate:.1f} entries/s | ETA {eta/60:.1f} min")

        # Save progress every 20 batches
        if batch_num % 20 == 0:
            progress["processed"] = i
            progress["results"] = results
            save_progress(progress)
            with open(OUTPUT, "w", encoding="utf-8") as f:
                json.dump(results, f, indent=2, ensure_ascii=False)
            print(f"  💾 Progress saved ({i}/{total})")

    # Final save
    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    # Clean up progress file
    if PROGRESS_FILE.exists():
        PROGRESS_FILE.unlink()

    elapsed = time.time() - t_start
    print(f"\n✅ Done! {len(results)} entries enriched → {OUTPUT}")
    print(f"   Total time: {elapsed/60:.1f} min")

    # Summary stats
    all_concepts = []
    all_tags = []
    all_projects = []
    for r in results:
        all_concepts.extend(r.get("concepts", []))
        all_tags.extend(r.get("tags", []))
        all_projects.extend(r.get("projects", []))

    from collections import Counter
    top_concepts = Counter(all_concepts).most_common(15)
    top_tags = Counter(all_tags).most_common(10)
    top_projects = Counter(all_projects).most_common(10)

    print(f"\nTop concepts: {top_concepts}")
    print(f"Top tags:     {top_tags}")
    print(f"Top projects: {top_projects}")
