#!/usr/bin/env python3
"""
vault_memory_sync.py — Obsidian Vault → OpenClaw Memory DB

Embeds LLMWiki pages and Concepts into the main agent's memory sqlite DB
so they surface automatically in memory_search calls.

Sources indexed:
  - ~/Documents/SecondBrain/LLMWiki/wiki/*.md
  - ~/Documents/SecondBrain/Concepts/*.md
  - ~/Documents/SecondBrain/Projects/*.md

Usage:
    python3 vault_memory_sync.py           # full sync (incremental)
    python3 vault_memory_sync.py --force   # re-embed everything
    python3 vault_memory_sync.py --stats   # show current index stats
"""

import os
import sys
import json
import hashlib
import sqlite3
import argparse
import datetime
import urllib.request
from pathlib import Path

# ── Config ────────────────────────────────────────────────────────────────────

VAULT_ROOT   = Path.home() / "Documents" / "SecondBrain"
MEMORY_DB    = Path.home() / ".openclaw" / "memory" / "main.sqlite"
OLLAMA_URL   = "http://127.0.0.1:11434"
EMBED_MODEL  = "snowflake-arctic-embed2"  # must match what OpenClaw uses
SOURCE_NAME  = "vault"
CHUNK_TOKENS = 400
CHUNK_OVERLAP = 80
VECTOR_DIMS  = 1024

SOURCES = [
    (VAULT_ROOT / "LLMWiki" / "wiki",  "*.md"),
    (VAULT_ROOT / "Concepts",           "*.md"),
    (VAULT_ROOT / "Projects",           "*.md"),
]

SKIP_FILES = {"index.md", "log.md"}

# Skip files whose names look like image hashes or media files
import re as _re
SKIP_NAME_PATTERNS = [
    _re.compile(r'\.(png|jpg|jpeg|gif|webp|svg|pdf|mp4|wav|mp3)\.md$', _re.IGNORECASE),
    _re.compile(r'^image_[0-9a-f]+', _re.IGNORECASE),
    _re.compile(r'^[0-9a-f]{12,}\.md$', _re.IGNORECASE),
]

def should_skip(filename: str) -> bool:
    if filename in SKIP_FILES:
        return True
    for pat in SKIP_NAME_PATTERNS:
        if pat.search(filename):
            return True
    return False

# ── Helpers ───────────────────────────────────────────────────────────────────

def log(msg):
    print(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}")

def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def chunk_text(text: str, chunk_size: int = CHUNK_TOKENS, overlap: int = CHUNK_OVERLAP) -> list[tuple[int, int, str]]:
    """Split text into overlapping chunks. Returns list of (start_line, end_line, chunk_text)."""
    lines = text.split("\n")
    chunks = []
    words_per_line = max(1, sum(len(l.split()) for l in lines) // max(len(lines), 1))
    lines_per_chunk = max(10, chunk_size // max(words_per_line, 1))
    overlap_lines = max(2, overlap // max(words_per_line, 1))
    
    i = 0
    while i < len(lines):
        end = min(i + lines_per_chunk, len(lines))
        chunk = "\n".join(lines[i:end]).strip()
        if chunk:
            chunks.append((i + 1, end, chunk))
        i += lines_per_chunk - overlap_lines
        if i >= len(lines):
            break
    return chunks

def get_embedding(text: str) -> list[float] | None:
    """Get embedding from Ollama."""
    payload = json.dumps({"model": EMBED_MODEL, "input": text}).encode()
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/embed",
        data=payload,
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
            embeddings = data.get("embeddings", [])
            return embeddings[0] if embeddings else None
    except Exception as e:
        log(f"  ⚠️  Embedding failed: {e}")
        return None

def chunk_id(path: str, start_line: int, chunk_hash: str) -> str:
    return hashlib.sha256(f"{path}:{start_line}:{chunk_hash}".encode()).hexdigest()

# ── DB operations ─────────────────────────────────────────────────────────────

def get_db():
    db = sqlite3.connect(str(MEMORY_DB))
    db.row_factory = sqlite3.Row
    return db

def get_indexed_files(db) -> dict[str, str]:
    """Return {path: hash} for all vault-sourced files."""
    rows = db.execute("SELECT path, hash FROM files WHERE source = ?", (SOURCE_NAME,)).fetchall()
    return {r["path"]: r["hash"] for r in rows}

def upsert_file(db, path: str, file_hash: str, mtime: int, size: int):
    db.execute("""
        INSERT INTO files (path, source, hash, mtime, size)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(path) DO UPDATE SET
            source=excluded.source,
            hash=excluded.hash,
            mtime=excluded.mtime,
            size=excluded.size
    """, (path, SOURCE_NAME, file_hash, mtime, size))

def delete_chunks_for_path(db, path: str):
    """Remove all chunks for a given file path."""
    # Remove from FTS
    db.execute("DELETE FROM chunks_fts WHERE rowid IN (SELECT rowid FROM chunks WHERE path = ?)", (path,))
    # Remove from vec (via rowid mapping)
    rows = db.execute("SELECT rowid FROM chunks WHERE path = ?", (path,)).fetchall()
    for row in rows:
        db.execute("DELETE FROM chunks_vec WHERE rowid = ?", (row[0],))
    db.execute("DELETE FROM chunks WHERE path = ?", (path,))

def insert_chunk(db, chunk_id: str, path: str, start_line: int, end_line: int,
                  text: str, embedding: list[float], model: str):
    chunk_hash = hashlib.sha256(text.encode()).hexdigest()
    now = int(datetime.datetime.now().timestamp() * 1000)
    embedding_json = json.dumps(embedding)

    db.execute("""
        INSERT OR REPLACE INTO chunks
            (id, path, source, start_line, end_line, hash, model, text, embedding, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (chunk_id, path, SOURCE_NAME, start_line, end_line,
          chunk_hash, model, text, embedding_json, now))

    # Get rowid for vec + FTS
    rowid = db.execute("SELECT rowid FROM chunks WHERE id = ?", (chunk_id,)).fetchone()[0]

    # Upsert FTS
    db.execute("DELETE FROM chunks_fts WHERE rowid = ?", (rowid,))
    db.execute("INSERT INTO chunks_fts(rowid, text) VALUES (?, ?)", (rowid, text))

    # Upsert vec (skip if vec0 extension not loaded — OpenClaw handles this separately)
    try:
        db.execute("DELETE FROM chunks_vec WHERE rowid = ?", (rowid,))
        db.execute("INSERT INTO chunks_vec(rowid, embedding) VALUES (?, ?)",
                   (rowid, embedding_json))
    except sqlite3.OperationalError:
        pass  # vec0 extension not available in plain sqlite3; OpenClaw will rebuild on next memory sync

# ── Main sync ─────────────────────────────────────────────────────────────────

def sync(force: bool = False):
    db = get_db()
    indexed = get_indexed_files(db)

    total_files = 0
    skipped = 0
    updated = 0
    new = 0
    total_chunks = 0
    errors = 0

    all_files = []
    for source_dir, pattern in SOURCES:
        if not source_dir.exists():
            log(f"⚠️  Skipping missing dir: {source_dir}")
            continue
        for f in source_dir.glob(pattern):
            if not should_skip(f.name):
                all_files.append(f)

    log(f"📂 Found {len(all_files)} vault files to index")

    for md_file in all_files:
        total_files += 1
        # Relative path as key (vault-relative)
        rel_path = f"vault/{md_file.relative_to(VAULT_ROOT)}"
        fhash = file_hash(md_file)
        stat = md_file.stat()

        if not force and rel_path in indexed and indexed[rel_path] == fhash:
            skipped += 1
            continue

        text = md_file.read_text(encoding="utf-8", errors="ignore").strip()
        if not text:
            skipped += 1
            continue

        log(f"  📄 Indexing: {rel_path}")

        # Remove old chunks
        delete_chunks_for_path(db, rel_path)

        # Chunk and embed
        chunks = chunk_text(text)
        file_chunks = 0
        for start_line, end_line, chunk in chunks:
            embedding = get_embedding(chunk)
            if embedding is None:
                errors += 1
                continue
            cid = chunk_id(rel_path, start_line, hashlib.sha256(chunk.encode()).hexdigest())
            insert_chunk(db, cid, rel_path, start_line, end_line, chunk, embedding, EMBED_MODEL)
            file_chunks += 1

        # Upsert file record
        upsert_file(db, rel_path, fhash, int(stat.st_mtime * 1000), stat.st_size)

        total_chunks += file_chunks
        if rel_path in indexed:
            updated += 1
        else:
            new += 1

        db.commit()

    db.close()

    log(f"\n✅ Vault memory sync complete")
    log(f"   Files: {total_files} total | {new} new | {updated} updated | {skipped} unchanged")
    log(f"   Chunks written: {total_chunks} | Errors: {errors}")

def stats():
    db = get_db()
    total = db.execute("SELECT COUNT(*) FROM chunks WHERE source = ?", (SOURCE_NAME,)).fetchone()[0]
    files = db.execute("SELECT COUNT(*) FROM files WHERE source = ?", (SOURCE_NAME,)).fetchone()[0]
    sample = db.execute(
        "SELECT path FROM chunks WHERE source = ? GROUP BY path ORDER BY path LIMIT 10",
        (SOURCE_NAME,)
    ).fetchall()
    db.close()

    print(f"\n📊 Vault memory index stats")
    print(f"   Files indexed: {files}")
    print(f"   Chunks: {total}")
    print(f"   Sample paths:")
    for row in sample:
        print(f"     - {row[0]}")

# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Vault → Memory DB sync")
    parser.add_argument("--force", action="store_true", help="Re-embed all files")
    parser.add_argument("--stats", action="store_true", help="Show index stats")
    args = parser.parse_args()

    if args.stats:
        stats()
    else:
        sync(force=args.force)
