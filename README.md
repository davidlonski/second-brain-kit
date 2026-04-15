# 🧠 Second Brain Setup

<!-- AGENT INSTRUCTIONS — READ FIRST
You are an OpenClaw agent helping a user set up their personal Second Brain Obsidian vault.
When this file is dropped into the chat, follow these steps in order:

1. GREET the user and explain what this does in 2-3 sentences.
2. ASK the config questions below ONE AT A TIME. Wait for each answer before asking the next.
3. Once all answers are collected, WRITE config.py using the template at the bottom of this file.
4. Locate the second-brain scripts directory. It should be at:
   ~/.openclaw/workspace-main/second-brain/
   If it doesn't exist, tell the user to ask David for the scripts folder.
5. RUN the appropriate pipeline based on their chosen platform (see Pipeline section below).
6. Tell the user when their vault is ready and how to open it in Obsidian.

CONFIG QUESTIONS TO ASK:
  Q1. "What's your name?" → USER_NAME
  Q2. "Where do you want your Obsidian vault? (press Enter for default: ~/Documents/SecondBrain)" → VAULT_DIR
  Q3. "Which AI platform are you importing from? Type: chatgpt, gemini, claude, or grok" → PLATFORM
  Q4. (ChatGPT) "Drag your ChatGPT export folder into the chat, or paste the full path to it."
      (Gemini)  "Drag your Google Takeout folder into the chat, or paste the full path to the 'My Activity/Gemini Apps' folder inside it."
      (Claude)  "Drag your Claude export folder into the chat, or paste the full path to it."
      (Grok)    "Drag your Grok export folder into the chat, or paste the full path to it."
      → EXPORT_PATH

OLLAMA MODEL: Always use qwen2.5:14b — do not ask the user about this.
If qwen2.5:14b is not installed, run: ollama pull qwen2.5:14b

After collecting answers, say: "Got it — setting everything up now." then proceed.
END AGENT INSTRUCTIONS -->

---

## What This Does

Turns your AI chat history into a searchable, visual knowledge graph in Obsidian.

Every conversation you've ever had with ChatGPT, Gemini, Claude, or Grok becomes a note — organized by date, tagged by topic, and linked together so you can see the web of ideas, projects, and concepts you've explored over time.

---

## What You'll End Up With

```
~/Documents/SecondBrain/
├── Home.md                     ← vault homepage with stats
├── Timeline.md                 ← full chronological index
├── Daily/
│   ├── ChatGPT/YYYY-MM-DD/    ← one note per conversation
│   ├── Gemini/YYYY-MM-DD/
│   └── Claude/YYYY-MM-DD/
├── Concepts/                   ← topic nodes (Docker, Python, RAG...)
├── Projects/                   ← named project nodes
├── People/                     ← people mentioned across chats
├── Assets/                     ← images from your conversations
└── LLMWiki/                    ← agent-maintained knowledge base
```

---

## Before You Start

Make sure you have:
- [ ] **Obsidian** installed → [obsidian.md](https://obsidian.md)
- [ ] **Python 3.10+** → `python3 --version`
- [ ] **Ollama** running → `ollama serve`
- [ ] **qwen2.5:14b** pulled → `ollama pull qwen2.5:14b`

---

## How to Export Your Data

### ChatGPT
1. Go to [chatgpt.com](https://chatgpt.com) → Settings → Data Controls
2. Click **Export data** → confirm via email
3. Download the zip, extract it — you'll get a folder with `conversations-000.json` etc.
4. Drop that folder path into the chat when asked

### Gemini (Google Takeout)
1. Go to [takeout.google.com](https://takeout.google.com)
2. Deselect all → select only **My Activity** → change format to JSON if prompted
3. Download and extract the zip
4. Inside you'll find: `Takeout/My Activity/Gemini Apps/`
5. Drop that `Gemini Apps` folder path into the chat when asked

### Claude
1. Go to [claude.ai](https://claude.ai) → Settings → Privacy
2. Click **Export data** → download the zip, extract it
3. Drop that folder path into the chat when asked

### Grok
1. Go to [x.com](https://x.com) → Settings → Your Account → Download an archive of your data
2. Request data → download when ready, extract the zip
3. Drop that folder path into the chat when asked

---

## Pipeline (Agent runs these automatically)

### ChatGPT
```
parse_chatgpt.py   → chatgpt_chats.json
cluster_chatgpt.py → chatgpt_enriched.json + enriched_chats.json
generate_vault.py  → ~/Documents/SecondBrain/
```
⏱ ~20–40 min (Ollama clustering) + ~2 min vault build

### Gemini
```
parse_gemini.py    → gemini_chats.json
embed_images.py    → copies images to Assets/Gemini/
cluster_topics.py  → enriched_chats.json
generate_vault.py  → ~/Documents/SecondBrain/
```
⏱ ~60–90 min (Ollama clustering) + ~2 min vault build

### Claude
```
parse_claude.py    → claude_chats.json
cluster_claude.py  → enriched_chats.json
generate_vault.py  → ~/Documents/SecondBrain/
```
⏱ ~20–40 min (Ollama clustering) + ~2 min vault build

### Grok
```
parse_grok.py      → grok_chats.json
cluster_grok.py    → enriched_chats.json
generate_vault.py  → ~/Documents/SecondBrain/
```
⏱ ~20–40 min (Ollama clustering) + ~2 min vault build

---

## After the Vault Is Built

1. Open Obsidian → **Open folder as vault** → select `~/Documents/SecondBrain`
2. Install these plugins (Settings → Community Plugins → Browse):
   - **Dataview** ← essential
   - **Calendar** ← essential
   - **Graph Analysis** ← recommended
3. Open `Home.md` — your vault homepage

---

## Rebuilding / Adding More Data

```bash
# Add a new export later (fast — skips re-clustering existing data)
python3 parse_chatgpt.py     # re-parse
python3 cluster_chatgpt.py   # re-cluster new entries only
python3 generate_vault.py    # rebuild vault (~2 min)
```

---

<!-- CONFIG TEMPLATE — AGENT FILLS THIS IN AND WRITES TO config.py
from pathlib import Path

USER_NAME   = "{USER_NAME}"
VAULT_DIR   = Path("{VAULT_DIR}")
SCRIPT_DIR  = Path(__file__).parent

OLLAMA_URL   = "http://127.0.0.1:11434/api/chat"
OLLAMA_MODEL = "qwen2.5:14b"

CHATGPT_EXPORT_DIR  = Path("{CHATGPT_EXPORT_DIR}")
GEMINI_EXPORT_HTML  = Path("{GEMINI_EXPORT_HTML}")
GEMINI_AUDIO_DIR    = Path("{GEMINI_AUDIO_DIR}")
CLAUDE_EXPORT_DIR   = Path("{CLAUDE_EXPORT_DIR}")
GROK_EXPORT_DIR     = Path("{GROK_EXPORT_DIR}")

ENRICHED_FILE       = SCRIPT_DIR / "enriched_chats.json"
GEMINI_CHATS_FILE   = SCRIPT_DIR / "gemini_chats.json"
CHATGPT_CHATS_FILE  = SCRIPT_DIR / "chatgpt_chats.json"
CHATGPT_ENRICHED    = SCRIPT_DIR / "chatgpt_enriched.json"
OPENCLAW_SESSIONS   = SCRIPT_DIR / "openclaw_sessions.json"
TRANSCRIPTS_FILE    = SCRIPT_DIR / "transcripts.json"
GAP_REPORT_FILE     = SCRIPT_DIR / "gap_report.json"
LIVE_SYNC_STATE     = SCRIPT_DIR / "live_sync_state.json"

ASSETS_DIR          = VAULT_DIR / "Assets"
GEMINI_ASSETS_DIR   = VAULT_DIR / "Assets" / "Gemini"
CHATGPT_ASSETS_DIR  = VAULT_DIR / "Assets" / "ChatGPT"
END CONFIG TEMPLATE -->
