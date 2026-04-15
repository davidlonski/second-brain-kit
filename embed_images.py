#!/usr/bin/env python3
"""
embed_images.py
Copy Gemini images into the vault Assets/ folder and update enriched_chats.json
so generate_vault.py embeds them inline in daily notes.
"""

import json
import re
import shutil
from pathlib import Path
from html import unescape

from config import GEMINI_AUDIO_DIR as AUDIO_DIR, ENRICHED_FILE, SCRIPT_DIR, VAULT_DIR as VAULT, GEMINI_ASSETS_DIR as ASSETS_DIR
HTML_FILE = AUDIO_DIR / "MyActivity.html"

IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def parse_image_map(html_path):
    """
    Build: { short_filename: { full_filename, date, timestamp, chat_text } }
    The HTML references images by short name (image_5447fa.png) but the actual
    file on disk has a hash suffix (image_5447fa-e80c1b474b256f9c.png).
    """
    with open(html_path, encoding="utf-8") as f:
        content = f.read()

    cell_pattern = re.compile(
        r'<div class="content-cell[^"]*"[^>]*>(.*?)</div>', re.DOTALL
    )
    cells = cell_pattern.findall(content)

    image_map = {}  # short_name → { files, date, timestamp, context }

    for cell in cells:
        # Find all image references
        imgs = re.findall(r'([\w\-]{6,}\.(png|jpg|jpeg|webp|gif))', cell, re.IGNORECASE)
        if not imgs:
            continue

        text = re.sub(r'<[^>]+>', ' ', cell)
        text = unescape(text).replace('\xa0', ' ').replace('\u202f', ' ')
        text = re.sub(r'\s+', ' ', text).strip()

        ts_match = re.search(
            r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d+,\s+\d{4},\s+[\d:]+\s+[AP]M(?:\s+\w+)?',
            text
        )
        ts_str   = ts_match.group(0) if ts_match else ''
        date_iso = parse_date(ts_str)

        for img, ext in imgs:
            short = img  # as referenced in HTML
            if short not in image_map:
                image_map[short] = {
                    'date': date_iso,
                    'timestamp': ts_str,
                    'context': text[:200],
                    'vault_name': None,   # filled after file copy
                }

    return image_map


def parse_date(ts_str):
    month_map = {
        'Jan':'01','Feb':'02','Mar':'03','Apr':'04','May':'05','Jun':'06',
        'Jul':'07','Aug':'08','Sep':'09','Oct':'10','Nov':'11','Dec':'12'
    }
    m = re.match(
        r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d+),\s+(\d{4})', ts_str
    )
    if m:
        return f"{m.group(3)}-{month_map[m.group(1)]}-{m.group(2).zfill(2)}"
    return ''


def find_file_on_disk(short_name, audio_dir):
    """
    Find the actual file on disk. The HTML uses short names like image_5447fa.png
    but the file on disk is image_5447fa-<hash>.png. Match by prefix.
    """
    stem = Path(short_name).stem   # e.g. "image_5447fa"
    ext  = Path(short_name).suffix # e.g. ".png"

    # Exact match first
    exact = audio_dir / short_name
    if exact.exists():
        return exact

    # Prefix match with hash suffix
    for f in audio_dir.iterdir():
        if f.suffix.lower() == ext.lower() and f.stem.startswith(stem):
            return f

    return None


def copy_images(image_map, audio_dir, assets_dir):
    """Copy images to vault Assets/ and record vault filenames."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    missing = 0

    for short_name, info in image_map.items():
        src = find_file_on_disk(short_name, audio_dir)
        if not src:
            missing += 1
            continue

        # Use the original full filename in the vault for uniqueness
        dest = assets_dir / src.name
        if not dest.exists():
            shutil.copy2(src, dest)
        info['vault_name'] = src.name
        copied += 1

    print(f"  Copied: {copied} | Missing on disk: {missing}")
    return copied


def update_entries(entries, image_map):
    """
    For each chat entry, find matching images by date+timestamp and
    add an 'images' list with vault filenames.
    """
    updated = 0

    for entry in entries:
        if entry.get('source') != 'gemini':
            continue

        entry_date = entry.get('date', '')
        entry_ts   = entry.get('timestamp', '')

        matched_imgs = []
        for short_name, info in image_map.items():
            if not info.get('vault_name'):
                continue
            if info.get('date') != entry_date:
                continue
            # Match on first 15 chars of timestamp (date + hour)
            if entry_ts and info.get('timestamp'):
                if not info['timestamp'].startswith(entry_ts[:12]):
                    continue
            matched_imgs.append(info['vault_name'])

        if matched_imgs:
            entry['images'] = list(set(matched_imgs))
            updated += 1

    return updated


if __name__ == '__main__':
    print("=" * 60)
    print("Gemini Image Embedding Pipeline")
    print("=" * 60)

    print("\n1. Parsing image references from HTML...")
    image_map = parse_image_map(HTML_FILE)
    print(f"   Found {len(image_map)} unique image references")

    print("\n2. Copying images to vault Assets/...")
    copied = copy_images(image_map, AUDIO_DIR, ASSETS_DIR)

    print("\n3. Updating chat entries with image references...")
    with open(ENRICHED_FILE) as f:
        entries = json.load(f)

    updated = update_entries(entries, image_map)
    print(f"   Updated {updated} entries with image links")

    with open(ENRICHED_FILE, 'w') as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)
    print(f"   Saved → {ENRICHED_FILE}")

    # Check total assets size
    total_size = sum(f.stat().st_size for f in ASSETS_DIR.iterdir() if f.is_file())
    print(f"\n   Assets folder size: {total_size / 1024 / 1024:.1f} MB")

    print(f"\n✅ Done! {copied} images copied to {ASSETS_DIR}")
    print("   Next: re-run generate_vault.py to embed images in notes.")
