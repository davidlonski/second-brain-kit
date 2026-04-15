#!/usr/bin/env python3
"""
self_learning.py — Second Brain Self-Learning Skill
Phase 10 of David's Second Brain plan.

Scans the Obsidian vault for knowledge gaps and writes researched pages.
Research is handled by the Fredrick agent (OpenClaw) using native web_search/web_fetch tools.
This script handles: gap detection, file I/O, index + log updates.

Usage:
    python3 self_learning.py --gap-detect-only       # detect gaps, write gap_report.json, print summary for agent
    python3 self_learning.py --write-page            # write a researched page (called by agent with --slug + --content-file)
    python3 self_learning.py --finalize              # update index.md + log.md after agent writes all pages
    python3 self_learning.py --topic "RAG"           # legacy: research a specific topic via Ollama (fallback only)
    python3 self_learning.py --dry-run               # show what would happen, no writes

Normal flow (agent-driven):
    1. Cron fires agent turn → agent runs: python3 self_learning.py --gap-detect-only
    2. Script outputs gap list as JSON to stdout
    3. Agent researches each topic using web_search + web_fetch
    4. Agent calls: python3 self_learning.py --write-page --slug <slug> --title <title> --content-file <path>
    5. Agent calls: python3 self_learning.py --finalize --created <slugs> --updated <slugs>
"""

import os
import json
import argparse
import datetime
import subprocess
import re
import glob
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────────

VAULT_ROOT       = Path.home() / "Documents" / "SecondBrain"
LLMWIKI_DIR      = VAULT_ROOT / "LLMWiki"
WIKI_DIR         = LLMWIKI_DIR / "wiki"
RAW_DIR          = LLMWIKI_DIR / "raw"
CONCEPTS_DIR     = VAULT_ROOT / "Concepts"
DAILY_DIR        = VAULT_ROOT / "Daily"
INDEX_FILE       = WIKI_DIR / "index.md"
LOG_FILE         = WIKI_DIR / "log.md"
GAP_REPORT_FILE  = Path.home() / ".openclaw/workspace-main/second-brain/gap_report.json"

OLLAMA_URL       = "http://127.0.0.1:11434"
OLLAMA_MODEL     = "qwen2.5:14b"

MIN_WORDS_THRESHOLD   = 200   # pages below this are considered thin
MIN_LINKS_THRESHOLD   = 2     # pages with fewer wikilinks are considered isolated
MAX_GAPS_TO_RESEARCH  = 5     # cap per run — keeps runs under timeout

# Slugs to ignore during gap detection (false positives)
SKIP_SLUG_PATTERNS = [
    r'\.(png|jpg|jpeg|gif|webp|svg|pdf|mp4|wav|mp3)$',  # file extensions
    r'^image_',           # Gemini image filenames
    r'^[0-9a-f]{8,}',    # hex hashes
    r'^\d+$',            # pure numbers
    r'^(david|liam|colin|zoe|mom|dad|google|apple|amazon|microsoft)$',  # common false positives
]
TODAY                 = datetime.date.today().isoformat()

# ── Helpers ───────────────────────────────────────────────────────────────────

def log(msg):
    print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}")

def ollama_query(prompt, model=OLLAMA_MODEL):
    """Send a prompt to Ollama and return the response text."""
    import urllib.request
    payload = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode()
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read())["response"].strip()

# NOTE: web_search and fetch_url are intentionally removed.
# Research is now handled by the Fredrick agent using OpenClaw's native web_search/web_fetch tools.
# See module docstring for the agent-driven flow.

def count_words(text):
    return len(text.split())

def count_wikilinks(text):
    return len(re.findall(r'\[\[.+?\]\]', text))

def read_file(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except Exception:
        return ""

def write_file(path, content):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(content, encoding="utf-8")

def append_to_log(entries_created, entries_updated, source_desc, notes=""):
    log_entry = f"\n## [{TODAY}] self-learning | {source_desc}\n"
    if entries_created:
        log_entry += f"- Created: {', '.join(f'[[{e}]]' for e in entries_created)}\n"
    if entries_updated:
        log_entry += f"- Updated: {', '.join(f'[[{e}]]' for e in entries_updated)}\n"
    if notes:
        log_entry += f"- Notes: {notes}\n"
    log_entry += f"- Agent: Fredrick (self_learning.py)\n"

    existing = read_file(LOG_FILE)
    # Insert after the header section
    lines = existing.split("\n")
    insert_at = next((i for i, l in enumerate(lines) if l.startswith("---")), 3) + 1
    lines.insert(insert_at, log_entry)
    write_file(LOG_FILE, "\n".join(lines))

def update_index(new_pages):
    """Add new pages to wiki/index.md under the correct section."""
    if not new_pages:
        return
    index = read_file(INDEX_FILE)
    for page in new_pages:
        slug = page["slug"]
        title = page["title"]
        ptype = page.get("type", "concept")
        description = page.get("summary", "")
        entry = f"- [[{slug}]] — {description} ({TODAY})\n"

        section_map = {
            "entity": "## Entities",
            "concept": "## Concepts",
            "summary": "## Source Summaries",
            "comparison": "## Comparisons",
        }
        section = section_map.get(ptype, "## Concepts")

        if slug in index:
            continue  # already listed

        # Insert after section header
        index = index.replace(f"{section}\n", f"{section}\n{entry}")

    # Update page count
    count = len(re.findall(r'^- \[\[', index, re.MULTILINE))
    index = re.sub(
        r'_Last updated: .* — \d+ pages total_',
        f'_Last updated: {TODAY} — {count} pages total_',
        index
    )
    write_file(INDEX_FILE, index)

def _is_false_positive(slug: str) -> bool:
    """Return True if a slug is a known false positive (image filename, hash, etc.)"""
    for pattern in SKIP_SLUG_PATTERNS:
        if re.search(pattern, slug, re.IGNORECASE):
            return True
    return False


# ── Phase 1: Gap Detection ─────────────────────────────────────────────────────

def detect_gaps():
    gaps = []

    log("🔍 Scanning LLMWiki pages for thin content...")
    for md_file in WIKI_DIR.glob("*.md"):
        if md_file.name in ("index.md", "log.md"):
            continue
        content = read_file(md_file)
        words = count_words(content)
        links = count_wikilinks(content)
        if words < MIN_WORDS_THRESHOLD or links < MIN_LINKS_THRESHOLD:
            gaps.append({
                "source": "thin_wiki_page",
                "topic": md_file.stem.replace("-", " ").title(),
                "slug": md_file.stem,
                "reason": f"Only {words} words, {links} wikilinks",
                "priority": "medium"
            })

    log("🔍 Scanning Concepts/ for nodes without a wiki page...")
    existing_slugs = {f.stem for f in WIKI_DIR.glob("*.md")}
    for concept_file in CONCEPTS_DIR.glob("*.md"):
        concept_name = concept_file.stem
        slug = concept_name.lower().replace(" ", "-")
        if slug not in existing_slugs and not _is_false_positive(slug):
            content = read_file(concept_file)
            # Count how many backlinks it has (proxy for importance)
            backlinks = content.count("[[")
            if backlinks >= 3:  # only gap-fill concepts that are actually referenced
                gaps.append({
                    "source": "missing_wiki_page",
                    "topic": concept_name,
                    "slug": slug,
                    "reason": f"In Concepts/ with {backlinks} backlinks but no wiki page",
                    "priority": "high" if backlinks >= 10 else "medium"
                })

    log("🔍 Scanning Daily/ for recurring topics without wiki pages...")
    topic_counts = {}
    for daily_file in list(DAILY_DIR.rglob("*.md"))[:50]:  # sample recent 50
        content = read_file(daily_file)
        found_links = re.findall(r'\[\[([^\]]+)\]\]', content)
        for link in found_links:
            slug = link.lower().replace(" ", "-")
            if slug not in existing_slugs and not _is_false_positive(slug):
                topic_counts[link] = topic_counts.get(link, 0) + 1

    for topic, count in sorted(topic_counts.items(), key=lambda x: -x[1]):
        if count >= 3:
            slug = topic.lower().replace(" ", "-")
            if not _is_false_positive(slug):
                gaps.append({
                    "source": "recurring_daily_topic",
                    "topic": topic,
                    "slug": slug,
                    "reason": f"Referenced {count}x in Daily/ but no wiki page",
                    "priority": "high" if count >= 8 else "medium"
                })

    # Deduplicate by slug
    seen = set()
    unique_gaps = []
    for g in gaps:
        if g["slug"] not in seen:
            seen.add(g["slug"])
            unique_gaps.append(g)

    # Sort: high priority first
    unique_gaps.sort(key=lambda x: 0 if x["priority"] == "high" else 1)

    log(f"✅ Found {len(unique_gaps)} gaps total")
    return unique_gaps

# ── Phase 2: Research ──────────────────────────────────────────────────────────
# Research is handled by the Fredrick agent. The agent receives the gap list,
# uses web_search + web_fetch to gather sources, synthesizes content, then
# calls --write-page to persist each page. See module docstring for full flow.

WIKI_PAGE_TEMPLATE = """---
title: {title}
type: concept
tags: [{tag}]
created: {today}
updated: {today}
sources: {sources_json}
---

{content}
"""


# ── Phase 3: Write ─────────────────────────────────────────────────────────────

def write_wiki_page(slug, content, dry_run=False):
    """Write a wiki page. Content should be fully formed markdown (agent provides this)."""
    output_path = WIKI_DIR / f"{slug}.md"
    if dry_run:
        log(f"  [DRY RUN] Would write: {output_path}")
        return
    write_file(output_path, content)
    log(f"  ✅ Written: {output_path.name}")

# ── Phase 4: Report ────────────────────────────────────────────────────────────

def generate_report(gaps_found, pages_created, pages_updated):
    report = {
        "date": TODAY,
        "gaps_found": len(gaps_found),
        "pages_created": pages_created,
        "pages_updated": pages_updated,
        "gaps": gaps_found
    }
    write_file(GAP_REPORT_FILE, json.dumps(report, indent=2))

    summary = (
        f"🧠 Self-Learning Run Complete — {TODAY}\n"
        f"• Gaps found: {len(gaps_found)}\n"
        f"• Pages created: {len(pages_created)}\n"
        f"• Pages updated: {len(pages_updated)}\n"
    )
    if pages_created:
        summary += f"• New pages: {', '.join(pages_created)}\n"
    return summary

# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Second Brain Self-Learning Skill")
    parser.add_argument("--gap-detect-only", action="store_true", help="Detect gaps and print JSON list for agent consumption")
    parser.add_argument("--write-page", action="store_true", help="Write a researched page (agent provides content)")
    parser.add_argument("--finalize", action="store_true", help="Update index.md and log.md after agent writes all pages")
    parser.add_argument("--slug", type=str, help="Page slug (for --write-page)")
    parser.add_argument("--title", type=str, help="Page title (for --write-page and --finalize)")
    parser.add_argument("--content-file", type=str, help="Path to file containing page content (for --write-page)")
    parser.add_argument("--created", type=str, help="Comma-separated slugs of created pages (for --finalize)")
    parser.add_argument("--updated", type=str, help="Comma-separated slugs of updated pages (for --finalize)")
    parser.add_argument("--topic", type=str, help="Research a specific topic via Ollama (legacy fallback)")
    parser.add_argument("--max-gaps", type=int, default=MAX_GAPS_TO_RESEARCH, help="Max gaps to return (for --gap-detect-only)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would happen, no writes")
    args = parser.parse_args()

    # ── Mode: gap detection (agent calls this first) ──────────────────────────
    if args.gap_detect_only:
        log("🚀 Gap detection starting...")
        gaps = detect_gaps()
        write_file(GAP_REPORT_FILE, json.dumps({"date": TODAY, "gaps": gaps}, indent=2))
        top_gaps = gaps[:args.max_gaps]
        # Print structured JSON to stdout for agent consumption
        print(json.dumps({
            "total_gaps": len(gaps),
            "gaps_to_research": top_gaps,
            "gap_report_path": str(GAP_REPORT_FILE),
            "wiki_dir": str(WIKI_DIR),
            "page_template": "Use YAML frontmatter + markdown. Include: title, type, tags, created, updated, sources. Sections: Summary, How It Works, Key Facts, Relevance to David, Related (wikilinks), Sources."
        }, indent=2))
        return

    # ── Mode: write a single page (agent calls this after researching) ─────────
    if args.write_page:
        if not args.slug or not args.content_file:
            print("ERROR: --write-page requires --slug and --content-file")
            return
        content = Path(args.content_file).read_text(encoding="utf-8")
        write_wiki_page(args.slug, content, dry_run=args.dry_run)
        return

    # ── Mode: finalize (agent calls this after all pages are written) ──────────
    if args.finalize:
        pages_created = [s.strip() for s in (args.created or "").split(",") if s.strip()]
        pages_updated = [s.strip() for s in (args.updated or "").split(",") if s.strip()]
        gaps = json.loads(Path(GAP_REPORT_FILE).read_text()).get("gaps", []) if GAP_REPORT_FILE.exists() else []

        new_index_entries = []
        for slug in pages_created:
            title = slug.replace("-", " ").title()
            new_index_entries.append({"slug": slug, "title": title, "type": "concept", "summary": f"Agent-researched page on {title}"})

        update_index(new_index_entries)
        append_to_log(
            pages_created, pages_updated,
            f"agent gap-fill ({len(gaps)} gaps found, {len(pages_created)+len(pages_updated)} written)"
        )
        report = generate_report(gaps, pages_created, pages_updated)
        print(report)
        return

    # ── Mode: legacy single-topic via Ollama (fallback only) ──────────────────
    if args.topic:
        log(f"⚠️  Legacy Ollama mode — prefer agent-driven research instead.")
        slug = args.topic.lower().replace(" ", "-")
        prompt = f"Write a concise Obsidian wiki page about: {args.topic}. Include: summary, key facts, how it works, relevance to AI/Python development. Use [[wikilinks]] for related concepts."
        try:
            content = ollama_query(prompt)
            write_wiki_page(slug, content, dry_run=args.dry_run)
            if not args.dry_run:
                update_index([{"slug": slug, "title": args.topic, "type": "concept", "summary": f"Ollama-generated page on {args.topic}"}])
                append_to_log([slug], [], f"legacy ollama: {args.topic}")
        except Exception as e:
            log(f"Ollama failed: {e}")
        return

    # ── No mode specified ──────────────────────────────────────────────────────
    print("Usage: python3 self_learning.py --gap-detect-only | --write-page | --finalize | --topic <topic>")
    print("For agent-driven flow, see module docstring.")

if __name__ == "__main__":
    main()
