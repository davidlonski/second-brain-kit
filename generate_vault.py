#!/usr/bin/env python3
"""
generate_vault.py
Build the Obsidian SecondBrain vault from enriched_chats.json

Structure (as of Apr 14 2026 — Option A: conversation-level notes):
  Daily/Gemini/YYYY-MM-DD/index.md          — day overview, links to all conversations
  Daily/Gemini/YYYY-MM-DD/HHMM-slug.md      — one note per conversation
  Daily/OpenClaw/YYYY-MM-DD/index.md
  Daily/OpenClaw/YYYY-MM-DD/agent-HHMM-slug.md
  Concepts/ConceptName.md                   — links to specific conversation notes
  Projects/ProjectName.md
  People/PersonName.md
  Home.md, Timeline.md, Daily/Index.md
"""

import json
import re
import os
import shutil
from pathlib import Path
from collections import defaultdict
from datetime import datetime

from config import ENRICHED_FILE as INPUT, VAULT_DIR as VAULT, USER_NAME

# ── Helpers ───────────────────────────────────────────────────────────────────

def slugify(text, max_len=35):
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"\s+", "-", text.strip()).lower()
    return text[:max_len]

def ts_to_slug(ts):
    """Convert '10:32 AM' → '1032', '2:15 PM' → '1415'. Returns '' on failure."""
    if not ts:
        return ""
    try:
        t = datetime.strptime(ts.strip(), "%I:%M %p")
        return t.strftime("%H%M")
    except Exception:
        pass
    try:
        t = datetime.strptime(ts.strip(), "%H:%M")
        return t.strftime("%H%M")
    except Exception:
        pass
    return re.sub(r"[^0-9]", "", ts)[:4]

def make_convo_filename(ts, summary, idx):
    """Generate a unique, readable filename for a single conversation."""
    time_part = ts_to_slug(ts) or f"{idx:04d}"
    summary_part = slugify(summary or "", max_len=30) if summary else ""
    if summary_part:
        return f"{time_part}-{summary_part}.md"
    return f"{time_part}.md"

def wikilink_text(text, concepts, projects, people):
    """Replace known concept/project/people names with [[wikilinks]]."""
    all_terms = list(set(concepts + projects + people))
    all_terms.sort(key=len, reverse=True)
    for term in all_terms:
        if len(term) < 3:
            continue
        pattern = re.compile(r"(?<!\[)\b" + re.escape(term) + r"\b(?!\])", re.IGNORECASE)
        text = pattern.sub(f"[[{term}]]", text)
    return text

def format_tags(tags):
    return " ".join(f"#{t.replace(' ', '-').replace('/', '-')}" for t in tags if t)

def write_file(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")

def format_date_human(date_str):
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").strftime("%B %-d, %Y")
    except Exception:
        return date_str

# ── Normalization ─────────────────────────────────────────────────────────────

PROJECT_NORMALIZE = {
    # EduAlly
    "EDU ALLY":                           "EduAlly",
    "EDU Ally":                           "EduAlly",
    "Edu Ally":                           "EduAlly",
    "AI Edu Ally Project":                "EduAlly",
    "edually-backend":                    "EduAlly",
    "AI-Education-Project":               "EduAlly",
    "AI Assistant Project":               "EduAlly",
    "AI-Powered Assistant for Homework":  "EduAlly",
    # Stable Diffusion WebUI
    "stable-diffusion-webui-directml":    "Stable Diffusion WebUI",
    "stable-diffusion-webui-amdgpu":      "Stable Diffusion WebUI",
    "AUTOMATIC1111":                      "Stable Diffusion WebUI",
    "Stable Diffusion Web UI AMDGPU":     "Stable Diffusion WebUI",
    "Stable Diffusion Web UI DirectML":   "Stable Diffusion WebUI",
    "stable-diffusion-webui-gpu.md":      "Stable Diffusion WebUI",
    # Open WebUI
    "open-webui":                         "Open WebUI",
    "Open-webui_AMD-Ryzen":               "Open WebUI",
    # OpenClaw
    "OpenClaw-Control-UI":                "OpenClaw",
    "openclaw-control-ui":                "OpenClaw",
    "OpenClaw sessions":                  "OpenClaw",
    "OpenClaw Sessions":                  "OpenClaw",
    "ai.openclaw.second-brain-sync":      "OpenClaw",
    # Student-Accessible-PowerPoint
    "Student-Accessible-Powerpoint":      "Student-Accessible-PowerPoint",
    "Title II ADA Compliance Application":"Student-Accessible-PowerPoint",
    "Accessible ALT":                     "Student-Accessible-PowerPoint",
    "Accessible ALT Text Generator":      "Student-Accessible-PowerPoint",
    # Fredrick-CLAW
    "Fredrick-CLAW":                      "Fredrick-CLAW",
    "second-brain-self-learning":         "Fredrick-CLAW",
    "LLMWiki":                            "Fredrick-CLAW",
    "VaultAutomation":                    "Fredrick-CLAW",
}

# Project tags to skip (meta-references, filenames, junk)
PROJECTS_SKIP = {
    "Phase 9", "Phase 9 LLMWiki Structure", "Phase 9: Self-Learning Skill",
    "Phase 10 Self-Learning Skill", "Second Brain Plan",
    "Second Brain Self-Learning Run", "Self-Learning Skill",
    "plan doc", "ProjectName", "train_maskrcnn_pytorch.ipynb", "Docker-Test",
}

_PROJECT_NORMALIZE_LOWER = {k.lower(): v for k, v in PROJECT_NORMALIZE.items()}
_PROJECTS_SKIP_LOWER    = {s.lower() for s in PROJECTS_SKIP}
CONCEPT_NORMALIZE = {
    # Next.js
    "Nextjs": "Next.js", "nextjs": "Next.js", "next.js": "Next.js",
    "create-next-app": "Next.js",
    # ChromaDB
    "chromadb": "ChromaDB", "Chroma DB": "ChromaDB",
    # PyTorch
    "pytorch": "PyTorch", "Pytorch": "PyTorch",
    "PyTorch (ML framework)": "PyTorch", "Torch": "PyTorch",
    # Supabase
    "supabase": "Supabase", "Supabase API": "Supabase",
    "Supabase PostgreSQL": "Supabase", "SupabaseClient": "Supabase",
    # OpenClaw
    "openClaw": "OpenClaw", "openclaw": "OpenClaw", "Openclaw": "OpenClaw",
    "OpenClaw Control Center": "OpenClaw", "OpenClaw Control UI": "OpenClaw",
    "OpenClaw Doctor Command": "OpenClaw", "OpenClaw Gateway": "OpenClaw",
    "openclaw status": "OpenClaw", "Openclaw.json": "OpenClaw",
    "OpenClawControlUI": "OpenClaw",
    # GAN / DCGAN / WGAN
    "GANs": "GAN",
    "Generative Adversarial Network (GAN)": "GAN",
    "Generative Adversarial Networks": "GAN",
    "DC-GAN": "DCGAN", "DCGANTrainer": "DCGAN",
    "Deep Convolutional Generative Adversarial Networks (DCGAN)": "DCGAN",
    "W-GAN": "WGAN",
    "Wasserstein Generative Adversarial Networks (WGAN)": "WGAN",
    # RAG
    "RAG Application": "RAG", "RAG Component": "RAG", "RAG Pipeline": "RAG",
    "RAG Controller": "RAG", "RAGController": "RAG", "RAGCore": "RAG",
    "Rag_quizzer": "RAG",
    "Retrieval Augmented Generation (RAG)": "RAG",
    # LLM
    "Large Language Model (LLM)": "LLM", "Large Language Models (LLMs)": "LLM",
    # Stable Diffusion
    "StableDiffusion": "Stable Diffusion WebUI",
    "Stable Diffusion Ui": "Stable Diffusion WebUI",
    "Stable Diffusion Web UI": "Stable Diffusion WebUI",
    "Stable Diffusion Forge": "Stable Diffusion WebUI",
    "SD.Next": "Stable Diffusion WebUI",
    "Stable Diffusion Model": "Stable Diffusion",
    "Stability Matrix (AI image tool)": "Stability Matrix",
    "Sdxl": "Stable Diffusion XL",
    # Open WebUI
    "Open-WebUI": "Open WebUI", "OpenWebUI": "Open WebUI",
    # Ubuntu
    "Ubuntu Linux": "Ubuntu",
    # WSL
    "WSL 2": "WSL", "WSL2": "WSL", "WindowsSubsystemForLinux": "WSL",
    # Docker
    "DockerCompose": "Docker Compose", "DockerComposeYml": "Docker Compose",
    # Virtual environment
    "Virtual Environment": "Venv", "Python Virtual Environment": "Venv",
    "venv": "Venv",
    # Cron
    "cron": "Cron Jobs", "cron job": "Cron Jobs", "CronJob": "Cron Jobs",
    # Linked List
    "LinkedList": "Linked List",
    # Draw.io
    "DrawIo": "Draw.io",
    # EduAlly
    "EDU Ally": "EduAlly",
    # DeepSeek
    "DeepSeek-R1": "DeepSeek", "DeepSeek-R1 8B": "DeepSeek",
    "DeepSeek-r1:8b": "DeepSeek",
    # Gemini
    "Gemini API": "Gemini", "Gemini Model": "Gemini",
    "Gemini 2.0 Flash": "Gemini", "Gemini2.0Flash": "Gemini",
    "Gemini CLI": "Gemini", "Google Generative AI": "Gemini",
    # AMD GPU
    "AMD Radeon RX 6700 XT": "AMD RX 6700 XT",
    "RX 6700 XT": "AMD RX 6700 XT",
    "Radeon Rx 6700 Xt": "AMD RX 6700 XT",
    "R6700 Xt": "AMD RX 6700 XT",
    "Amd R6700 Xt": "AMD RX 6700 XT",
    # GCP
    "Google Cloud Platform (GCP)": "GCP",
    "Google Cloud AI": "GCP", "Google Cloud Core": "GCP",
    "Google Cloud VM": "GCP", "Google Cloud VPC Firewall Rules": "GCP",
    "GCP VM": "GCP",
    "gcloud auth login": "gcloud CLI", "gcloud compute instances": "gcloud CLI",
    # Cursor
    "Cursor Editor": "Cursor", "Cursor IDE": "Cursor",
    # Diffusers
    "Diffusers Backend": "Diffusers", "DiffusionPipeline": "Diffusers",
    # SSH
    "SSH Key": "SSH", "SSH Remote Port Forwarding": "SSH",
    # Streamlit
    "Streamlit Widgets": "Streamlit", "StreamlitDuplicateElementId": "Streamlit",
    "stLite": "Streamlit", "st.radio": "Streamlit",
    # Obsidian
    "Obsidian Notes": "Obsidian", "Obsidian vault": "Obsidian",
    "Obsidian Wiki Page Creation": "Obsidian",
    # Git
    "Git Blame": "Git", "Git Remote": "Git",
    # Pip
    "pip": "Pip", "pip freeze": "Pip",
    # Apt
    "apt": "Apt",
    # Curl
    "curl": "Curl",
    # ROCm
    "Rocm": "ROCm",
    # PIL/Pillow
    "PIL": "Pillow",
    # Google Colab
    "Google Colab Pro": "Google Colab",
    "Google Colab Virtual Machine": "Google Colab",
    # ComfyUI
    "ComfyUi": "ComfyUI",
    # OpenRouter
    "OpenRouter API": "OpenRouter",
    # VS Code
    "VSCode": "VS Code",
    # SQLite
    "sqlite3": "SQLite",
    # PostgreSQL
    "Pg": "PostgreSQL",
    # Hugging Face
    "Hugging Face Models": "Hugging Face", "Hugging Face Transformers": "Hugging Face",
    # LLMWiki
    "LLMWiki structure": "LLMWiki",
    # Python (keep broad ones only)
    "Python Script": "Python", "Python version compatibility": "Python",
    "Python dependencies": "Python",
    # OpenAI
    "OpenAI API": "OpenAI",
    # Ollama
    "Ollama Cli": "Ollama",
    # Nginx Plugin
    "Nginx Plugin": "Nginx",
    # Google Drive
    "Google Drive Mounting": "Google Drive",
    "google.colab.drive.mount": "Google Drive",
    "Google Colab Drive Mounting": "Google Drive",
    # Conda
    "Conda Environment Management": "Conda",
    # GPU
    "GPU resources": "GPU",
    # Prisma
    "Prisma Client": "Prisma",
    # PyQt
    "PyQT": "PyQt",
    # httpie
    "httpie": "Httpie",
    # torch-directml
    "torch_directml": "torch-directml",
}

# Concept tags to skip — vault-building meta, junk filenames, overly generic
CONCEPTS_SKIP = {
    # Vault building meta (from Ollama tagging second-brain sessions)
    "bad project nodes", "BRAVE_API_KEY issue", "brew-cleanup", "cache-rebuild",
    "canonical names", "case-insensitive lookup", "chunk writing",
    "committing-changes", "content-persistence", "context-preparation",
    "conversation splitting", "conversation summarization", "cosmetic issues",
    "cron run failure", "Daily Note Update", "daily notes structure", "daily-logs",
    "data-enrichment", "data-quality", "data-synchronization", "directory clearing",
    "DirectScopeAccessFailure", "duplicate removal", "duplicate-removal",
    "enriched_chats.json", "false positives", "false-positives",
    "file conflict", "file format conflict", "file-cache", "file-naming-convention",
    "finalize", "flat-file-structure", "folder conflict", "folder-structure",
    "gap detection", "gap-detection", "gateway incident", "gateway process",
    "gateway restart", "gateway uptime", "GatewayClientRequestError",
    "graph view improvement", "history retrieval", "hybrid approach",
    "image-filename-filtering", "isolated session", "knowledge base navigation",
    "knowledge gaps", "live connection", "live sync", "live_sync",
    "live_sync.py", "live_sync.py update", "local directory access", "LocalFallback",
    "manual handling", "manual trigger", "max-gaps-per-run", "memory search index",
    "Memory Source", "naming conventions", "node-collapsing", "non-critical errors",
    "normalization", "note generation", "Obsidian cache", "Ollama synthesis",
    "Option A layer", "Option B layer", "OptionA", "OptionB", "overall plan",
    "pairing required", "pairing-error", "path-resolution", "people processing",
    "people-nodes", "plan verification", "plan-documentation", "plan-management",
    "plist configuration", "port holding", "port management", "process-monitoring",
    "project notes", "PROJECT_NORMALIZE", "project-management", "project-nodes",
    "Projects", "Concepts", "rebuild", "rebuild index", "reel download", "reels",
    "research phase", "restart-cycle", "run history", "second-brain",
    "Second Brain Self-Learning Skill", "Second Brain Sync", "self_learning.py",
    "self-learning", "Self-Learning AI", "self-learning cron", "self-learning skills",
    "self-learning-skill", "session-management", "shell environment", "skip list",
    "stale files", "stale flat files", "standalone Python script",
    "standard page template", "start-stop-gateway", "status-update",
    "structured json", "system restart", "tagging", "task-assignments",
    "timeout-errors", "topic clustering", "trigger job", "updating-documentation",
    "vault integration", "vault management", "vault structure", "vault-as-memory-source",
    "web research", "Web Search and Fetch", "web search tool", "web-research",
    "webchat session auth issue", "weekly sync", "weekly task scheduling",
    "wikilinks", "write pages",
    # Junk filenames with extensions
    "ir.md", "PowerShell let.md", "stable-diffusion-webui-gpu.md", "R6700 Xt.md",
    # Overly generic / noise
    "summary", "writing", "research", "integration", "rebuild",
    "agent", "agent turn", "agent workflow",
}

_CONCEPT_NORMALIZE_LOWER = {k.lower(): v for k, v in CONCEPT_NORMALIZE.items()}
_CONCEPTS_SKIP_LOWER    = {s.lower() for s in CONCEPTS_SKIP}

# Canonical people names — merges Ollama's inconsistent tagging
PEOPLE_NORMALIZE = {
    # David Lonski (the user)
    "Dave":              "David Lonski",
    "Dave Lonski":       "David Lonski",
    "DaveL":             "David Lonski",
    "Davelonski12":      "David Lonski",
    "Daveman686":        "David Lonski",
    "David":             "David Lonski",
    "David James Lonski":"David Lonski",
    "David_Lonski":      "David Lonski",
    "DavidL":            "David Lonski",
    "Davidlonski":       "David Lonski",
    # Dr. Ning Yu (SUNY Brockport professor)
    "Dr Yu":             "Dr. Ning Yu",
    "Dr. Yu":            "Dr. Ning Yu",
    "Ning":              "Dr. Ning Yu",
    "Professor Yu":      "Dr. Ning Yu",
    # Dr. Rich (professor)
    "Dr Rich":           "Dr. Rich",
    "Dr Riches":         "Dr. Rich",
    # Dr. Zhang
    "Dr Zhang":          "Dr. Zhang",
    # Mike Dentino
    "Michael Dentino":   "Mike Dentino",
    "Mr. Dentino":       "Mike Dentino",
    # Prof. Adita
    "Adita":             "Prof. Adita",
    "Prof Adita":        "Prof. Adita",
    "Professor Adita":   "Prof. Adita",
    # Mitra
    "Mr. Mitra":         "Mitra",
    # Others
    "Sarah":             "Sarah Pastore",
    "Steph":             "Stephanie",
    "Joshua":            "Joshua Robinson",
    "Pastor":            "Pastor B",
}

# Non-person entries to skip entirely
PEOPLE_SKIP = {
    "He", "Sir", "Doctor", "person", "kristin_1763432767349", "WhenSome",
}

def normalize_projects(projects):
    result = set()
    for p in projects:
        if not p or len(p) < 2:
            continue
        if p.lower() in _PROJECTS_SKIP_LOWER:
            continue
        canonical = _PROJECT_NORMALIZE_LOWER.get(p.lower(), PROJECT_NORMALIZE.get(p, p))
        result.add(canonical)
    return list(result)

def normalize_concepts(concepts):
    result = set()
    for c in concepts:
        if not c or len(c) < 2:
            continue
        if c.lower() in _CONCEPTS_SKIP_LOWER:
            continue
        canonical = _CONCEPT_NORMALIZE_LOWER.get(c.lower(), CONCEPT_NORMALIZE.get(c, c))
        result.add(canonical)
    return list(result)

# Build a case-insensitive lookup for people normalization
_PEOPLE_NORMALIZE_LOWER = {k.lower(): v for k, v in PEOPLE_NORMALIZE.items()}
_PEOPLE_SKIP_LOWER = {s.lower() for s in PEOPLE_SKIP}

def normalize_people(people):
    result = set()
    for p in people:
        if not p or len(p) < 2:
            continue
        if p.lower() in _PEOPLE_SKIP_LOWER:
            continue
        # Case-insensitive normalize lookup
        canonical = _PEOPLE_NORMALIZE_LOWER.get(p.lower(), PEOPLE_NORMALIZE.get(p, p))
        result.add(canonical)
    return list(result)

# ── Load data ─────────────────────────────────────────────────────────────────

print(f"Loading {INPUT}...")
with open(INPUT) as f:
    entries = json.load(f)

for e in entries:
    e["projects"] = normalize_projects(e.get("projects", []))
    e["concepts"] = normalize_concepts(e.get("concepts", []))
    e["people"]   = normalize_people(e.get("people", []))

# ChatGPT entries are merged into enriched_chats.json by cluster_chatgpt.py
# No separate loading needed — they arrive with source='chatgpt'
gemini_entries   = [e for e in entries if e["source"] == "gemini"]
openclaw_entries = [e for e in entries if e["source"] == "openclaw"]
chatgpt_entries  = [e for e in entries if e["source"] == "chatgpt"]
print(f"  Gemini: {len(gemini_entries)} | OpenClaw: {len(openclaw_entries)} | ChatGPT: {len(chatgpt_entries)}")

# ── Clear old Daily notes (clean rebuild) ─────────────────────────────────────

print("Clearing old notes for clean rebuild...")
for subdir in ["Gemini", "OpenClaw", "ChatGPT"]:
    daily_dir = VAULT / "Daily" / subdir
    if daily_dir.exists():
        shutil.rmtree(daily_dir)
    daily_dir.mkdir(parents=True, exist_ok=True)
# Clear auto-generated node directories (safe — these are fully rebuilt from enriched_chats.json)
for auto_dir in ["People", "Projects", "Concepts"]:
    node_dir = VAULT / auto_dir
    if node_dir.exists():
        shutil.rmtree(node_dir)
    node_dir.mkdir(parents=True, exist_ok=True)

# ── Indexes (concept → conversation notes) ────────────────────────────────────

concept_index = defaultdict(list)   # concept → [(date, rel_path, summary)]
project_index = defaultdict(list)
people_index  = defaultdict(list)

all_concepts = set()
all_projects = set()
all_people   = set()

# ── Gemini Conversation Notes ─────────────────────────────────────────────────

print("Writing Gemini conversation notes...")
gemini_by_date = defaultdict(list)
for e in gemini_entries:
    if e.get("date"):
        gemini_by_date[e["date"]].append(e)

gemini_convo_count = 0
for date, day_entries in sorted(gemini_by_date.items()):
    day_dir  = VAULT / "Daily" / "Gemini" / date
    day_concepts = set()
    day_projects = set()
    day_people   = set()
    day_tags     = set()
    day_links    = []  # (filename_stem, summary) for day index

    # Track used filenames to avoid collisions within a day
    used_names = {}

    for idx, e in enumerate(day_entries, 1):
        concepts = normalize_concepts(e.get("concepts", []))
        projects = normalize_projects(e.get("projects", []))
        people   = e.get("people", [])
        tags     = e.get("tags", [])
        summary  = e.get("summary", "").strip()
        prompt   = e.get("prompt", "").strip()
        response = e.get("response", "").strip()
        ts       = e.get("timestamp", "")
        images   = e.get("images", [])

        day_concepts.update(concepts)
        day_projects.update(projects)
        day_people.update(people)
        day_tags.update(tags)

        all_concepts.update(concepts)
        all_projects.update(projects)
        all_people.update(people)

        # Generate unique filename
        filename = make_convo_filename(ts, summary, idx)
        # Deduplicate within a day
        base = filename[:-3]
        if base in used_names:
            used_names[base] += 1
            filename = f"{base}-{used_names[base]}.md"
        else:
            used_names[base] = 1

        note_path = day_dir / filename
        rel_path  = f"Daily/Gemini/{date}/{filename[:-3]}"

        # Update indexes (per-conversation, not per-day)
        for c in concepts:
            concept_index[c].append((date, rel_path, summary))
        for p in projects:
            project_index[p].append((date, rel_path, summary))
        for p in people:
            people_index[p].append((date, rel_path, summary))

        day_links.append((filename[:-3], summary or prompt[:60]))

        # Build conversation note
        header_title = (summary or prompt[:80] or f"Conversation {idx}").replace("\n", " ")
        lines = [
            f"# {header_title}",
            f"",
            f"**Date:** [[Daily/Gemini/{date}/index|{format_date_human(date)}]]  ",
            f"**Source:** Gemini  ",
            f"**Time:** {ts}  ",
            f"**Tags:** {format_tags(tags)}",
            f"",
        ]
        if concepts:
            lines.append(f"**Concepts:** {' | '.join(f'[[{c}]]' for c in sorted(concepts))}")
        if projects:
            lines.append(f"**Projects:** {' | '.join(f'[[{p}]]' for p in sorted(projects))}")
        lines += ["", "---", ""]

        prompt_linked = wikilink_text(prompt, concepts, projects, people)
        lines.append(f"> **You:** {prompt_linked}")
        lines.append("")

        if response:
            resp_display = response[:2000] + ("..." if len(response) > 2000 else "")
            resp_linked  = wikilink_text(resp_display, concepts, projects, people)
            lines.append(f"> **Gemini:** {resp_linked}")
            lines.append("")

        if images:
            for img in images:
                lines.append(f"![[{img}]]")
            lines.append("")

        all_terms = sorted(set(concepts + projects))
        if all_terms:
            lines.append(" | ".join(f"[[{t}]]" for t in all_terms))
            lines.append("")

        write_file(note_path, "\n".join(lines))
        gemini_convo_count += 1

    # Day index note
    day_index_path = day_dir / "index.md"
    idx_lines = [
        f"# {format_date_human(date)} — Gemini",
        f"",
        f"**{len(day_entries)} conversations**  ",
        f"**Tags:** {format_tags(sorted(day_tags))}",
        f"",
    ]
    if day_concepts:
        idx_lines.append(f"**Concepts:** {' | '.join(f'[[{c}]]' for c in sorted(day_concepts))}")
    if day_projects:
        idx_lines.append(f"**Projects:** {' | '.join(f'[[{p}]]' for p in sorted(day_projects))}")
    idx_lines += ["", "---", "", "## Conversations", ""]
    for stem, summ in day_links:
        idx_lines.append(f"- [[Daily/Gemini/{date}/{stem}|{summ[:70]}]]")
    write_file(day_index_path, "\n".join(idx_lines))

print(f"  ✅ {gemini_convo_count} Gemini conversation notes across {len(gemini_by_date)} days")

# ── OpenClaw Conversation Notes ───────────────────────────────────────────────

print("Writing OpenClaw conversation notes...")
openclaw_by_date = defaultdict(list)
for e in openclaw_entries:
    if e.get("date"):
        openclaw_by_date[e["date"]].append(e)

openclaw_convo_count = 0
for date, day_entries in sorted(openclaw_by_date.items()):
    day_dir  = VAULT / "Daily" / "OpenClaw" / date
    day_concepts = set()
    day_projects = set()
    day_people   = set()
    day_tags     = set()
    day_links    = []
    used_names   = {}

    for idx, e in enumerate(day_entries, 1):
        concepts = normalize_concepts(e.get("concepts", []))
        projects = normalize_projects(e.get("projects", []))
        people   = e.get("people", [])
        tags     = e.get("tags", [])
        summary  = e.get("summary", "").strip()
        text     = e.get("text", "").strip()
        agent    = e.get("agent", "unknown")
        ts       = e.get("timestamp", "")

        day_concepts.update(concepts)
        day_projects.update(projects)
        day_people.update(people)
        day_tags.update(tags)

        all_concepts.update(concepts)
        all_projects.update(projects)
        all_people.update(people)

        filename = f"{agent}-{make_convo_filename(ts, summary, idx)}"
        base = filename[:-3]
        if base in used_names:
            used_names[base] += 1
            filename = f"{base}-{used_names[base]}.md"
        else:
            used_names[base] = 1

        note_path = day_dir / filename
        rel_path  = f"Daily/OpenClaw/{date}/{filename[:-3]}"

        for c in concepts:
            concept_index[c].append((date, rel_path, summary))
        for p in projects:
            project_index[p].append((date, rel_path, summary))
        for p in people:
            people_index[p].append((date, rel_path, summary))

        day_links.append((filename[:-3], summary or text[:60]))

        header_title = (summary or text[:80] or f"Session {idx}").replace("\n", " ")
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

        write_file(note_path, "\n".join(lines))
        openclaw_convo_count += 1

    # Day index
    day_index_path = day_dir / "index.md"
    idx_lines = [
        f"# {format_date_human(date)} — OpenClaw",
        f"",
        f"**{len(day_entries)} sessions** | **Agents:** {', '.join(sorted(set(e['agent'] for e in day_entries)))}  ",
        f"**Tags:** {format_tags(sorted(day_tags))}",
        f"",
    ]
    if day_concepts:
        idx_lines.append(f"**Concepts:** {' | '.join(f'[[{c}]]' for c in sorted(day_concepts))}")
    if day_projects:
        idx_lines.append(f"**Projects:** {' | '.join(f'[[{p}]]' for p in sorted(day_projects))}")
    idx_lines += ["", "---", "", "## Sessions", ""]
    for stem, summ in day_links:
        idx_lines.append(f"- [[Daily/OpenClaw/{date}/{stem}|{summ[:70]}]]")
    write_file(day_index_path, "\n".join(idx_lines))

print(f"  ✅ {openclaw_convo_count} OpenClaw conversation notes across {len(openclaw_by_date)} days")

# ── ChatGPT Conversation Notes ───────────────────────────────────────────────────

print("Writing ChatGPT conversation notes...")
chatgpt_by_date = defaultdict(list)
for e in chatgpt_entries:
    if e.get("date"):
        chatgpt_by_date[e["date"]].append(e)

chatgpt_convo_count = 0
for date, day_entries in sorted(chatgpt_by_date.items()):
    day_dir  = VAULT / "Daily" / "ChatGPT" / date
    day_concepts = set()
    day_projects = set()
    day_people   = set()
    day_tags     = set()
    day_links    = []
    used_names   = {}

    for idx, e in enumerate(day_entries, 1):
        concepts = e.get("concepts", [])
        projects = e.get("projects", [])
        people   = e.get("people", [])
        tags     = e.get("tags", [])
        summary  = e.get("summary", "").strip()
        title    = e.get("title", "").strip()
        prompt   = e.get("prompt", "").strip()
        response = e.get("response", "").strip()
        ts       = e.get("timestamp", "")
        model    = e.get("model", "")
        images   = e.get("images", [])

        day_concepts.update(concepts)
        day_projects.update(projects)
        day_people.update(people)
        day_tags.update(tags)

        all_concepts.update(concepts)
        all_projects.update(projects)
        all_people.update(people)

        filename = make_convo_filename(ts, summary or title, idx)
        base = filename[:-3]
        if base in used_names:
            used_names[base] += 1
            filename = f"{base}-{used_names[base]}.md"
        else:
            used_names[base] = 1

        note_path = day_dir / filename
        rel_path  = f"Daily/ChatGPT/{date}/{filename[:-3]}"

        for c in concepts:
            concept_index[c].append((date, rel_path, summary or title))
        for p in projects:
            project_index[p].append((date, rel_path, summary or title))
        for p in people:
            people_index[p].append((date, rel_path, summary or title))

        day_links.append((filename[:-3], title or summary or prompt[:60]))

        header_title = (title or summary or prompt[:80] or f"Conversation {idx}").replace("\n", " ")
        lines = [
            f"# {header_title}",
            f"",
            f"**Date:** [[Daily/ChatGPT/{date}/index|{format_date_human(date)}]]  ",
            f"**Source:** ChatGPT  ",
            f"**Time:** {ts}  ",
            f"**Model:** {model}  " if model else "",
            f"**Tags:** {format_tags(tags)}",
            f"",
        ]
        if concepts:
            lines.append(f"**Concepts:** {' | '.join(f'[[{c}]]' for c in sorted(concepts))}")
        if projects:
            lines.append(f"**Projects:** {' | '.join(f'[[{p}]]' for p in sorted(projects))}")
        lines += ["", "---", ""]

        prompt_linked = wikilink_text(prompt, concepts, projects, people)
        lines.append(f"> **You:** {prompt_linked[:2000]}")
        lines.append("")
        if response:
            resp_linked = wikilink_text(response[:2000], concepts, projects, people)
            lines.append(f"> **ChatGPT:** {resp_linked}")
            lines.append("")

        if images:
            lines.append("## Attachments")
            lines.append("")
            for img in images:
                lines.append(f"![[{img}]]")
            lines.append("")

        all_terms = sorted(set(concepts + projects))
        if all_terms:
            lines.append(" | ".join(f"[[{t}]]" for t in all_terms))
            lines.append("")

        write_file(note_path, "\n".join(lines))
        chatgpt_convo_count += 1

    # Day index
    day_index_path = day_dir / "index.md"
    idx_lines = [
        f"# {format_date_human(date)} — ChatGPT",
        f"",
        f"**{len(day_entries)} conversations**  ",
        f"**Tags:** {format_tags(sorted(day_tags))}",
        f"",
    ]
    if day_concepts:
        idx_lines.append(f"**Concepts:** {' | '.join(f'[[{c}]]' for c in sorted(day_concepts))}")
    if day_projects:
        idx_lines.append(f"**Projects:** {' | '.join(f'[[{p}]]' for p in sorted(day_projects))}")
    idx_lines += ["", "---", "", "## Conversations", ""]
    for stem, label in day_links:
        idx_lines.append(f"- [[Daily/ChatGPT/{date}/{stem}|{label[:70]}]]")
    write_file(day_index_path, "\n".join(idx_lines))

print(f"  ✅ {chatgpt_convo_count} ChatGPT conversation notes across {len(chatgpt_by_date)} days")

# ── Concept Notes ─────────────────────────────────────────────────────────────

print(f"Writing {len(concept_index)} concept notes...")
for concept, mentions in sorted(concept_index.items()):
    note_path = VAULT / "Concepts" / f"{concept}.md"
    # Deduplicate by rel_path
    seen = set()
    unique = []
    for date, rel_path, summary in sorted(mentions, key=lambda x: x[0]):
        if rel_path not in seen:
            seen.add(rel_path)
            unique.append((date, rel_path, summary))

    lines = [
        f"# {concept}",
        f"",
        f"*Auto-generated concept node. Edit this description to add your own notes.*",
        f"",
        f"---",
        f"",
        f"## Mentions ({len(unique)})",
        f"",
    ]
    for date, rel_path, summary in unique:
        label = summary[:60] if summary else format_date_human(date)
        lines.append(f"- [[{rel_path}|{label}]] — {format_date_human(date)}")

    lines += ["", "---", "", "## Related", ""]
    write_file(note_path, "\n".join(lines))

print(f"  ✅ {len(concept_index)} concept notes written")

# ── Project Notes ─────────────────────────────────────────────────────────────

print(f"Writing {len(project_index)} project notes...")
for project, mentions in sorted(project_index.items()):
    note_path = VAULT / "Projects" / f"{project}.md"
    seen = set()
    unique = []
    for date, rel_path, summary in sorted(mentions, key=lambda x: x[0]):
        if rel_path not in seen:
            seen.add(rel_path)
            unique.append((date, rel_path, summary))

    lines = [
        f"# {project}",
        f"",
        f"*Auto-generated project node. Add your own description, goals, and status here.*",
        f"",
        f"## Status",
        f"",
        f"## Description",
        f"",
        f"---",
        f"",
        f"## Timeline ({len(unique)} mentions)",
        f"",
    ]
    for date, rel_path, summary in unique:
        label = summary[:60] if summary else format_date_human(date)
        lines.append(f"- [[{rel_path}|{label}]] — {format_date_human(date)}")

    lines += ["", "---", "", "## Related Concepts", ""]
    write_file(note_path, "\n".join(lines))

print(f"  ✅ {len(project_index)} project notes written")

# ── People Notes ──────────────────────────────────────────────────────────────

print(f"Writing {len(people_index)} people notes...")
for person, mentions in sorted(people_index.items()):
    if len(person) < 2:
        continue
    note_path = VAULT / "People" / f"{person}.md"
    seen = set()
    unique = []
    for date, rel_path, summary in sorted(mentions, key=lambda x: x[0]):
        if rel_path not in seen:
            seen.add(rel_path)
            unique.append((date, rel_path, summary))

    lines = [f"# {person}", f"", f"*Auto-generated person node.*", f"", f"## Mentioned In", f""]
    for date, rel_path, summary in unique:
        label = summary[:60] if summary else format_date_human(date)
        lines.append(f"- [[{rel_path}|{label}]] — {format_date_human(date)}")
    lines += [""]
    write_file(note_path, "\n".join(lines))

print(f"  ✅ {len(people_index)} people notes written")

# ── Daily Index ───────────────────────────────────────────────────────────────

print("Writing Daily/Index.md...")
all_dates = sorted(set(list(gemini_by_date.keys()) + list(openclaw_by_date.keys()) + list(chatgpt_by_date.keys())))
lines = [
    "# Daily Index",
    "",
    f"*{len(all_dates)} days logged — {min(all_dates)} → {max(all_dates)}*",
    f"*Each day links to a conversation index. Click through to individual notes.*",
    "",
    "| Date | Gemini | ChatGPT | OpenClaw |",
    "|------|--------|---------|----------|",
]
for date in reversed(all_dates):
    g_count = len(gemini_by_date.get(date, []))
    c_count = len(chatgpt_by_date.get(date, []))
    o_count = len(openclaw_by_date.get(date, []))
    g = f"[[Daily/Gemini/{date}/index|📝 {g_count}]]" if date in gemini_by_date else "—"
    c = f"[[Daily/ChatGPT/{date}/index|🤖 {c_count}]]" if date in chatgpt_by_date else "—"
    o = f"[[Daily/OpenClaw/{date}/index|🤖 {o_count}]]" if date in openclaw_by_date else "—"
    lines.append(f"| {format_date_human(date)} | {g} | {c} | {o} |")

write_file(VAULT / "Daily" / "Index.md", "\n".join(lines))

# ── Timeline.md ───────────────────────────────────────────────────────────────

print("Writing Timeline.md...")
lines = [
    "# Timeline",
    "",
    f"*Full chronological index — {len(all_dates)} days, {len(gemini_entries):,} Gemini + {len(chatgpt_entries)} ChatGPT conversations, {len(openclaw_entries)} OpenClaw sessions*",
    "",
]
current_month = None
for date in reversed(all_dates):
    month = date[:7]
    if month != current_month:
        current_month = month
        lines.append(f"\n## {datetime.strptime(month, '%Y-%m').strftime('%B %Y')}\n")
    g = f" [[Daily/Gemini/{date}/index|Gemini ({len(gemini_by_date[date])})]]" if date in gemini_by_date else ""
    c = f" [[Daily/ChatGPT/{date}/index|ChatGPT ({len(chatgpt_by_date[date])})]]" if date in chatgpt_by_date else ""
    o = f" [[Daily/OpenClaw/{date}/index|OpenClaw ({len(openclaw_by_date[date])})]]" if date in openclaw_by_date else ""
    lines.append(f"- **{date}**{g}{c}{o}")

write_file(VAULT / "Timeline.md", "\n".join(lines))

# ── Home.md ───────────────────────────────────────────────────────────────────

print("Writing Home.md...")
lines = [
    "# 🧠 Second Brain",
    "",
    f"*Built {datetime.now().strftime('%Y-%m-%d')} from {len(gemini_entries):,} Gemini + {len(chatgpt_entries)} ChatGPT conversations and {len(openclaw_entries)} OpenClaw sessions.*",
    f"*Each conversation has its own note — browse by day or topic.*",
    "",
    "---",
    "",
    "## 📅 Navigate by Day",
    f"→ [[Daily/Index|Full Daily Index]] — {len(all_dates)} days logged",
    f"→ Gemini: {min(gemini_by_date.keys())} → {max(gemini_by_date.keys())} ({len(gemini_entries):,} conversations)",
    f"→ ChatGPT: {min(chatgpt_by_date.keys())} → {max(chatgpt_by_date.keys())} ({len(chatgpt_entries)} conversations)",
    f"→ OpenClaw: {min(openclaw_by_date.keys())} → {max(openclaw_by_date.keys())} ({len(openclaw_entries)} sessions)",
    "",
    "## 🗺️ Navigate by Topic",
    f"→ Concepts/ — {len(concept_index)} concept nodes",
    f"→ Projects/ — {len(project_index)} project nodes",
    f"→ People/ — {len(people_index)} people mentioned",
    "",
    "## 📊 Stats",
    f"| Metric | Count |",
    f"|--------|-------|",
    f"| Gemini conversations | {len(gemini_entries):,} |",
    f"| ChatGPT conversations | {len(chatgpt_entries)} |",
    f"| OpenClaw sessions | {len(openclaw_entries)} |",
    f"| Days logged | {len(all_dates)} |",
    f"| Concept nodes | {len(concept_index)} |",
    f"| Project nodes | {len(project_index)} |",
    f"| People nodes | {len(people_index)} |",
    f"| Gemini notes | {gemini_convo_count:,} |",
    f"| ChatGPT notes | {chatgpt_convo_count} |",
    f"| OpenClaw notes | {openclaw_convo_count} |",
    "",
    "## 🔍 Quick Search Tips",
    "- Open Graph View (`Cmd+G`) to see the full knowledge web",
    "- Use Dataview to query conversations by tag or concept",
    "- Click any [[concept node]] to see every conversation where it appeared",
    "- Each conversation note links back to its day index",
    "",
    "---",
    "",
    "## 📆 Timeline",
    f"→ [[Timeline]]",
]
write_file(VAULT / "Home.md", "\n".join(lines))

# ── Obsidian Config ───────────────────────────────────────────────────────────

print("Writing Obsidian config...")
obsidian_dir = VAULT / ".obsidian"
obsidian_dir.mkdir(parents=True, exist_ok=True)

app_config = {
    "defaultViewMode": "preview",
    "newFileLocation": "current",
    "promptDelete": True,
    "trashOption": "system",
    "showLineNumber": True,
    "readableLineLength": True,
    "strictLineBreaks": False,
}
(obsidian_dir / "app.json").write_text(json.dumps(app_config, indent=2))
(obsidian_dir / "appearance.json").write_text(json.dumps({"theme": "moonstone"}, indent=2))

workspace = {
    "main": {
        "id": "main", "type": "split",
        "children": [{"id": "leaf1", "type": "leaf",
                      "state": {"type": "markdown", "state": {"file": "Home.md", "mode": "preview"}}}]
    },
    "left": {"id": "left", "type": "split", "children": [], "collapsed": False},
    "right": {"id": "right", "type": "split", "children": [], "collapsed": True},
    "active": "leaf1"
}
(obsidian_dir / "workspace.json").write_text(json.dumps(workspace, indent=2))

# ── Done ──────────────────────────────────────────────────────────────────────

print("\n✅ Vault rebuilt with conversation-level notes!")
print(f"   Location: {VAULT}")
print(f"\nSummary:")
print(f"  📅 {len(gemini_by_date)} Gemini day indexes  ({gemini_convo_count:,} conversation notes)")
print(f"  🤖 {len(openclaw_by_date)} OpenClaw day indexes  ({openclaw_convo_count} conversation notes)")
print(f"  💡 {len(concept_index)} concept notes  (backlinks now point to specific conversations)")
print(f"  📁 {len(project_index)} project notes")
print(f"  👤 {len(people_index)} people notes")
