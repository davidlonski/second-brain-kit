#!/usr/bin/env python3
"""
live_sync.py
Real-time OpenClaw → Obsidian vault sync.
Watches OpenClaw sqlite DBs for new conversation chunks.
When new content is detected, enriches with Ollama and updates vault notes.

Run as a persistent background process via LaunchAgent.
"""

import json
import time
import sqlite3
import re
import sys
import urllib.request
from pathlib import Path
from collections import defaultdict
from datetime import datetime

# Prevent duplicate output when both stdout and stderr go to same file
sys.stderr = open("/dev/null", "w")

# ── Config ────────────────────────────────────────────────────────────────────
MEMORY_DIR    = Path.home() / ".openclaw/memory"
VAULT         = Path.home() / "Documents/SecondBrain"
STATE_FILE    = Path(__file__).parent / "live_sync_state.json"
OLLAMA_URL    = "http://127.0.0.1:11434/api/chat"
MODEL         = "qwen2.5:14b"
AGENTS        = ["main", "general", "coder", "power", "automation"]
POLL_INTERVAL = 120   # seconds between checks (2 min)
LOG_FILE      = Path(__file__).parent / "live_sync.log"

SYSTEM_PROMPT = """You are a personal knowledge graph tagger. Given a conversation, return ONLY valid JSON:
{
  "tags": ["tag1"],
  "concepts": ["Concept1"],
  "projects": ["ProjectName"],
  "people": ["Name"],
  "summary": "one sentence summary, max 120 chars"
}
If a field has nothing, use []. No explanation, just JSON."""

PROJECT_NORMALIZE = {
    "EDU ALLY": "EduAlly", "EDU Ally": "EduAlly", "Edu Ally": "EduAlly",
    "AI Edu Ally Project": "EduAlly", "edually-backend": "EduAlly",
    "AI-Education-Project": "EduAlly", "AI Assistant Project": "EduAlly",
    "AI-Powered Assistant for Homework": "EduAlly",
    "stable-diffusion-webui-directml": "Stable Diffusion WebUI",
    "stable-diffusion-webui-amdgpu": "Stable Diffusion WebUI",
    "AUTOMATIC1111": "Stable Diffusion WebUI",
    "Stable Diffusion Web UI AMDGPU": "Stable Diffusion WebUI",
    "Stable Diffusion Web UI DirectML": "Stable Diffusion WebUI",
    "open-webui": "Open WebUI", "Open-webui_AMD-Ryzen": "Open WebUI",
    "OpenClaw-Control-UI": "OpenClaw", "openclaw-control-ui": "OpenClaw",
    "OpenClaw sessions": "OpenClaw", "OpenClaw Sessions": "OpenClaw",
    "ai.openclaw.second-brain-sync": "OpenClaw",
    "Student-Accessible-Powerpoint": "Student-Accessible-PowerPoint",
    "Title II ADA Compliance Application": "Student-Accessible-PowerPoint",
    "Accessible ALT": "Student-Accessible-PowerPoint",
    "Accessible ALT Text Generator": "Student-Accessible-PowerPoint",
    "second-brain-self-learning": "Fredrick-CLAW",
    "LLMWiki": "Fredrick-CLAW", "VaultAutomation": "Fredrick-CLAW",
}
PROJECTS_SKIP = {
    "phase 9", "phase 9 llmwiki structure", "phase 9: self-learning skill",
    "phase 10 self-learning skill", "second brain plan",
    "second brain self-learning run", "self-learning skill",
    "plan doc", "projectname", "train_maskrcnn_pytorch.ipynb", "docker-test",
}
_PROJECT_NORMALIZE_LOWER = {k.lower(): v for k, v in PROJECT_NORMALIZE.items()}

CONCEPT_NORMALIZE_LIVE = {
    "GANs": "GAN", "Generative Adversarial Network (GAN)": "GAN",
    "Generative Adversarial Networks": "GAN",
    "RAG Pipeline": "RAG", "RAG Component": "RAG", "RAG Application": "RAG",
    "Retrieval Augmented Generation (RAG)": "RAG",
    "Large Language Model (LLM)": "LLM", "Large Language Models (LLMs)": "LLM",
    "StableDiffusion": "Stable Diffusion WebUI",
    "Stable Diffusion Web UI": "Stable Diffusion WebUI",
    "OpenWebUI": "Open WebUI", "Open-WebUI": "Open WebUI",
    "Openclaw": "OpenClaw", "OpenClaw Gateway": "OpenClaw",
    "OpenClaw Control UI": "OpenClaw", "openclaw status": "OpenClaw",
    "Torch": "PyTorch", "Pytorch": "PyTorch",
    "Supabase API": "Supabase", "Supabase PostgreSQL": "Supabase",
    "cron": "Cron Jobs", "cron job": "Cron Jobs", "CronJob": "Cron Jobs",
    "Virtual Environment": "Venv", "venv": "Venv",
    "WSL2": "WSL", "WSL 2": "WSL",
    "DockerCompose": "Docker Compose",
    "Gemini API": "Gemini", "Gemini Model": "Gemini", "Gemini 2.0 Flash": "Gemini",
    "pip": "Pip", "apt": "Apt", "curl": "Curl",
}
CONCEPTS_SKIP_LIVE = {
    "live sync", "live_sync", "live_sync.py", "gap detection", "gap-detection",
    "vault management", "vault structure", "self-learning", "self_learning.py",
    "stale files", "normalization", "rebuild", "tagging", "wikilinks",
    "knowledge gaps", "pairing required", "gateway restart", "cache-rebuild",
    "duplicate removal", "Projects", "Concepts", "summary", "writing",
    "agent turn", "agent workflow",
}
_CONCEPT_NORMALIZE_LIVE_LOWER = {k.lower(): v for k, v in CONCEPT_NORMALIZE_LIVE.items()}
_CONCEPTS_SKIP_LIVE_LOWER = {s.lower() for s in CONCEPTS_SKIP_LIVE}

# ── Logging ───────────────────────────────────────────────────────────────────
def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    # Only write to file — stdout is already captured by launchd to the same log
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")

# ── State ─────────────────────────────────────────────────────────────────────
def load_state():
    """State tracks the last seen updated_at per agent DB."""
    if STATE_FILE.exists():
        with open(STATE_FILE) as f:
            return json.load(f)
    return {}

def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)

# ── DB helpers ────────────────────────────────────────────────────────────────
def get_new_chunks(agent, last_seen_ts):
    """Fetch session chunks newer than last_seen_ts."""
    db_path = MEMORY_DIR / f"{agent}.sqlite"
    if not db_path.exists():
        return []
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute("""
            SELECT path, text, updated_at FROM chunks
            WHERE source = 'sessions' AND updated_at > ?
            ORDER BY path, updated_at
        """, (last_seen_ts,))
        rows = cur.fetchall()
        conn.close()
        return rows
    except Exception as e:
        log(f"  DB error ({agent}): {e}")
        return []

def get_max_ts(agent):
    db_path = MEMORY_DIR / f"{agent}.sqlite"
    if not db_path.exists():
        return 0
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute("SELECT MAX(updated_at) FROM chunks WHERE source='sessions'")
        row = cur.fetchone()
        conn.close()
        return row[0] or 0
    except:
        return 0

# ── Ollama ────────────────────────────────────────────────────────────────────
def enrich_with_ollama(text, agent):
    """Tag a conversation chunk with Ollama."""
    snippet = text[:1200]
    payload = json.dumps({
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Tag this {agent} conversation:\n\n{snippet}"}
        ],
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 400}
    }).encode()

    try:
        req = urllib.request.Request(
            OLLAMA_URL, data=payload,
            headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read())
            content = result["message"]["content"].strip()
            # Strip markdown fences
            content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            start, end = content.find("{"), content.rfind("}")
            if start != -1 and end != -1:
                meta = json.loads(content[start:end+1])
                # Normalize
                raw_projects = meta.get("projects", [])
                meta["projects"] = [
                    _PROJECT_NORMALIZE_LOWER.get(p.lower(), PROJECT_NORMALIZE.get(p, p))
                    for p in raw_projects
                    if p and p.lower() not in PROJECTS_SKIP
                ]
                raw_concepts = meta.get("concepts", [])
                meta["concepts"] = [
                    _CONCEPT_NORMALIZE_LIVE_LOWER.get(c.lower(), CONCEPT_NORMALIZE_LIVE.get(c, c))
                    for c in raw_concepts
                    if c and c.lower() not in _CONCEPTS_SKIP_LIVE_LOWER
                ]
                return meta
    except Exception as e:
        log(f"  Ollama error: {e}")
    return {"tags": [], "concepts": [], "projects": [], "people": [], "summary": ""}

# ── Vault writers ─────────────────────────────────────────────────────────────
def parse_date_from_path(path):
    m = re.search(r"(\d{4}-\d{2}-\d{2})", path)
    return m.group(1) if m else datetime.now().strftime("%Y-%m-%d")

def format_date_human(date_str):
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").strftime("%B %-d, %Y")
    except:
        return date_str

def slugify_for_filename(text, max_len=30):
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"\s+", "-", text.strip()).lower()
    return text[:max_len]

def make_convo_filename_live(agent, summary, existing_names):
    """Generate a unique conversation filename for live sync entries."""
    time_part = datetime.now().strftime("%H%M")
    summary_part = slugify_for_filename(summary or "", max_len=30) if summary else ""
    base = f"{agent}-{time_part}-{summary_part}" if summary_part else f"{agent}-{time_part}"
    filename = f"{base}.md"
    counter = 1
    while base in existing_names:
        base_c = f"{base}-{counter}"
        filename = f"{base_c}.md"
        counter += 1
        if counter > 99:
            break
    existing_names.add(base)
    return filename

def wikilink_text(text, concepts, projects, people):
    all_terms = sorted(set(concepts + projects + people), key=len, reverse=True)
    for term in all_terms:
        if len(term) < 3:
            continue
        pattern = re.compile(r"(?<!\[)\b" + re.escape(term) + r"\b(?!\])", re.IGNORECASE)
        text = pattern.sub(f"[[{term}]]", text)
    return text

def format_tags(tags):
    return " ".join(f"#{t.replace(' ','-').replace('/','-')}" for t in tags if t)

def update_openclaw_day_note(date, agent, new_entries):
    """
    Write each new conversation as its own note inside Daily/OpenClaw/{date}/.
    Also updates the day's index.md with links to new notes.
    """
    day_dir = VAULT / "Daily" / "OpenClaw" / date
    day_dir.mkdir(parents=True, exist_ok=True)

    # Track existing filenames to avoid collisions
    existing_names = {f.stem for f in day_dir.glob("*.md") if f.name != "index.md"}
    new_links = []

    for entry in new_entries:
        meta     = entry["meta"]
        text     = entry["text"]
        concepts = meta.get("concepts", [])
        projects = meta.get("projects", [])
        people   = meta.get("people", [])
        tags     = meta.get("tags", [])
        summary  = meta.get("summary", "")

        filename = make_convo_filename_live(agent, summary, existing_names)
        note_path = day_dir / filename
        rel_path  = f"Daily/OpenClaw/{date}/{filename[:-3]}"

        header_title = (summary or text[:80] or "Session").replace("\n", " ")
        lines = [
            f"# {header_title}",
            f"",
            f"**Date:** [[Daily/OpenClaw/{date}/index|{format_date_human(date)}]]  ",
            f"**Agent:** {agent}  ",
            f"**Tags:** {format_tags(tags)}",
            f"",
        ]
        if concepts:
            lines.append(f"**Concepts:** {' | '.join(f'[[{c}]]' for c in sorted(concepts))}")
        if projects:
            lines.append(f"**Projects:** {' | '.join(f'[[{p}]]' for p in sorted(projects))}")
        lines += ["", "---", ""]

        text_linked = wikilink_text(text[:3000], concepts, projects, people)
        for line in text_linked.split("\n"):
            lines.append(f"> {line}" if line.strip() else "")
        lines.append("")

        all_terms = sorted(set(concepts + projects))
        if all_terms:
            lines.append(" | ".join(f"[[{t}]]" for t in all_terms))
            lines.append("")

        note_path.write_text("\n".join(lines), encoding="utf-8")
        new_links.append((filename[:-3], summary or text[:60]))

        # Update concept/project backlinks with conversation-level path
        _update_concept_backlinks_for_entry(date, rel_path, meta)

    _update_day_index_md(date, day_dir, new_links)
    log(f"  Updated note: Daily/OpenClaw/{date}/ (+{len(new_entries)} entries)")


def _update_concept_backlinks_for_entry(date, rel_path, meta):
    """Add backlinks to concept/project notes pointing to the specific conversation."""
    all_terms = set(meta.get("concepts", []) + meta.get("projects", []))
    folder_map = {
        **{c: "Concepts" for c in meta.get("concepts", [])},
        **{p: "Projects" for p in meta.get("projects", [])},
    }
    summary = meta.get("summary", "")

    for term in all_terms:
        if not term or len(term) < 2:
            continue
        folder = folder_map.get(term, "Concepts")
        note_path = VAULT / folder / f"{term}.md"
        note_path.parent.mkdir(parents=True, exist_ok=True)

        label = summary[:60] if summary else format_date_human(date)
        backlink = f"- [[{rel_path}|{label}]] — {format_date_human(date)} *(live)*"

        if note_path.exists():
            content = note_path.read_text(encoding="utf-8")
            if rel_path not in content:
                content = content.rstrip() + f"\n{backlink}\n"
                note_path.write_text(content, encoding="utf-8")
        else:
            lines = [
                f"# {term}", "",
                "*Auto-generated. Edit to add your own description.*",
                "", "---", "", "## Mentions", "",
                backlink, "",
            ]
            note_path.write_text("\n".join(lines), encoding="utf-8")


def _update_day_index_md(date, day_dir, new_links):
    """Update or create the day folder's index.md with links to new conversation notes."""
    index_path = day_dir / "index.md"
    if index_path.exists():
        content = index_path.read_text(encoding="utf-8")
        additions = []
        for stem, summary in new_links:
            link = f"- [[Daily/OpenClaw/{date}/{stem}|{summary[:70]}]]"
            if stem not in content:
                additions.append(link)
        if additions:
            content = content.rstrip() + "\n" + "\n".join(additions) + "\n"
            index_path.write_text(content, encoding="utf-8")
    else:
        lines = [
            f"# {format_date_human(date)} — OpenClaw",
            f"",
            f"**Source:** OpenClaw (live sync)  ",
            f"", "---", "", "## Sessions", "",
        ]
        for stem, summary in new_links:
            lines.append(f"- [[Daily/OpenClaw/{date}/{stem}|{summary[:70]}]]")
        index_path.write_text("\n".join(lines), encoding="utf-8")


def update_daily_index(date):
    """Ensure the daily index references this date (links to day index folder)."""
    index_path = VAULT / "Daily" / "Index.md"
    if not index_path.exists():
        return
    content = index_path.read_text(encoding="utf-8")
    link_key = f"Daily/OpenClaw/{date}/index"
    if link_key not in content:
        human = format_date_human(date)
        new_row = f"| {human} | — | [[{link_key}|🤖]] |"
        lines = content.split("\n")
        for i, line in enumerate(lines):
            if line.startswith("|---"):
                lines.insert(i + 1, new_row)
                break
        index_path.write_text("\n".join(lines), encoding="utf-8")

# ── Main loop ─────────────────────────────────────────────────────────────────
def main():
    log("=" * 50)
    log("OpenClaw → Obsidian Live Sync started")
    log(f"Vault: {VAULT}")
    log(f"Poll interval: {POLL_INTERVAL}s")
    log("=" * 50)

    state = load_state()

    # Initialize state for any agents not yet tracked
    for agent in AGENTS:
        if agent not in state:
            # Start from current max — don't re-process history
            state[agent] = get_max_ts(agent)
            log(f"Initialized {agent} at ts={state[agent]}")
    save_state(state)

    log("Watching for new conversations...")

    while True:
        any_new = False

        for agent in AGENTS:
            last_ts = state.get(agent, 0)
            new_chunks = get_new_chunks(agent, last_ts)

            if not new_chunks:
                continue

            log(f"New chunks in {agent}: {len(new_chunks)}")
            any_new = True

            # Group by date
            by_date = defaultdict(list)
            for path, text, updated_at in new_chunks:
                date = parse_date_from_path(path)
                by_date[date].append({"text": text, "updated_at": updated_at})

            for date, chunks in sorted(by_date.items()):
                enriched = []
                for chunk in chunks:
                    meta = enrich_with_ollama(chunk["text"], agent)
                    enriched.append({"text": chunk["text"], "meta": meta})

                update_openclaw_day_note(date, agent, enriched)
                update_daily_index(date)

            # Update state to latest ts seen
            max_ts = max(c[2] for c in new_chunks)
            state[agent] = max_ts
            save_state(state)

        if not any_new:
            pass  # quiet poll

        # Run vault memory sync every 10 cycles (~20 min) to keep new wiki pages indexed
        cycle_count = getattr(main, '_cycle', 0) + 1
        main._cycle = cycle_count
        if cycle_count % 10 == 0:
            try:
                import subprocess as _sp
                _sp.run(
                    ["python3.11", str(Path(__file__).parent / "vault_memory_sync.py")],
                    capture_output=True, timeout=120
                )
                log("vault memory sync: complete")
            except Exception as e:
                log(f"vault memory sync: failed ({e})")

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
