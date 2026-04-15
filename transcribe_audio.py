#!/usr/bin/env python3
"""
transcribe_audio.py
Transcribe Gemini voice WAV files using faster-whisper (large-v3).
Matches each WAV to its chat entry and updates enriched_chats.json.
Falls back to enriched_chats.json if available, else gemini_chats.json.
"""

import json
import re
import os
from pathlib import Path
from html.parser import HTMLParser
import html as html_lib

AUDIO_DIR     = Path.home() / "Downloads/Takeout/My Activity/Gemini Apps"  # update this path
HTML_FILE     = AUDIO_DIR / "MyActivity.html"
SCRIPT_DIR    = Path(__file__).parent
ENRICHED_FILE = SCRIPT_DIR / "enriched_chats.json"
GEMINI_FILE   = SCRIPT_DIR / "gemini_chats.json"
TRANSCRIPTS   = SCRIPT_DIR / "transcripts.json"
OUTPUT        = ENRICHED_FILE  # update in-place

MODEL_SIZE    = "large-v3"
DEVICE        = "auto"   # faster-whisper picks MPS/CPU on Apple Silicon
LANGUAGE      = "en"


def parse_wav_map(html_path):
    """
    Parse HTML to build: { wav_filename: { timestamp, context_text } }
    The HTML already contains partial transcripts as context around the WAV links.
    """
    with open(html_path, encoding="utf-8") as f:
        content = f.read()

    cell_pattern = re.compile(
        r'<div class="content-cell[^"]*"[^>]*>(.*?)</div>', re.DOTALL
    )
    cells = cell_pattern.findall(content)

    wav_map = {}
    for cell in cells:
        wavs = re.findall(r'([a-f0-9\-]{30,}\.wav)', cell)
        if not wavs:
            continue

        text = re.sub(r'<[^>]+>', ' ', cell)
        text = html_lib.unescape(text)
        text = text.replace('\xa0', ' ').replace('\u202f', ' ')
        text = re.sub(r'\s+', ' ', text).strip()
        text = re.sub(r'^Prompted\s*', '', text)

        ts_match = re.search(
            r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d+,\s+\d{4},\s+[\d:]+\s+[AP]M(?:\s+\w+)?',
            text
        )
        ts_str = ts_match.group(0) if ts_match else ''
        date_iso = parse_date(ts_str)

        # Context before the timestamp (what was spoken/typed around the audio)
        context = text[:text.find(ts_str)].strip() if ts_str in text else text[:300]
        context = re.sub(r'Audio included\.?\s*', '', context).strip()

        for wav in wavs:
            wav_map[wav] = {
                'timestamp': ts_str,
                'date': date_iso,
                'context': context,
            }

    return wav_map


def parse_date(ts_str):
    month_map = {
        'Jan':'01','Feb':'02','Mar':'03','Apr':'04','May':'05','Jun':'06',
        'Jul':'07','Aug':'08','Sep':'09','Oct':'10','Nov':'11','Dec':'12'
    }
    m = re.match(r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d+),\s+(\d{4})', ts_str)
    if m:
        return f"{m.group(3)}-{month_map[m.group(1)]}-{m.group(2).zfill(2)}"
    return ''


def transcribe_all(wav_files, model):
    """Transcribe a list of WAV paths, return { filename: transcript }"""
    results = {}
    total = len(wav_files)
    for i, wav_path in enumerate(wav_files, 1):
        fname = wav_path.name
        print(f"  [{i}/{total}] {fname[:50]}...", end=" ", flush=True)
        try:
            segments, info = model.transcribe(
                str(wav_path),
                language=LANGUAGE,
                beam_size=5,
                vad_filter=True,  # skip silence
            )
            transcript = " ".join(seg.text.strip() for seg in segments).strip()
            results[fname] = transcript
            print(f"✅ {transcript[:80]!r}")
        except Exception as e:
            print(f"⚠️ Error: {e}")
            results[fname] = ""
    return results


def match_transcripts_to_entries(entries, wav_map, transcripts):
    """
    For each chat entry, check if a WAV maps to it by date+timestamp match.
    If yes, prepend or replace prompt with transcript.
    """
    updated = 0
    for entry in entries:
        if entry.get('source') != 'gemini':
            continue

        entry_date = entry.get('date', '')
        entry_ts   = entry.get('timestamp', '')

        # Find WAVs matching this entry's date and timestamp
        matched_wavs = [
            fname for fname, info in wav_map.items()
            if info.get('date') == entry_date and (
                not entry_ts or info.get('timestamp', '').startswith(entry_ts[:15])
            )
        ]

        for wav_fname in matched_wavs:
            transcript = transcripts.get(wav_fname, '').strip()
            if not transcript:
                continue

            existing_prompt = entry.get('prompt', '').strip()

            # If prompt is empty or just "Audio included" → replace with transcript
            if not existing_prompt or 'Audio included' in existing_prompt:
                entry['prompt'] = transcript
            else:
                # Prepend transcript to existing text
                entry['prompt'] = f"[Voice] {transcript}\n{existing_prompt}"

            entry['has_audio'] = True
            entry['wav_file'] = wav_fname
            updated += 1
            break  # one WAV per entry

    return updated


if __name__ == '__main__':
    print("=" * 60)
    print("Gemini Audio Transcription — faster-whisper large-v3")
    print("=" * 60)

    # Load WAV map from HTML
    print("\n1. Parsing WAV references from HTML...")
    wav_map = parse_wav_map(HTML_FILE)
    print(f"   Found {len(wav_map)} WAV entries in HTML")

    # Find actual WAV files on disk
    wav_files = sorted(AUDIO_DIR.glob("*.wav"))
    print(f"   Found {len(wav_files)} WAV files on disk")

    # Load existing transcripts if any (resume support)
    if TRANSCRIPTS.exists():
        with open(TRANSCRIPTS) as f:
            existing_transcripts = json.load(f)
        print(f"   Loaded {len(existing_transcripts)} existing transcripts (resuming)")
    else:
        existing_transcripts = {}

    # Filter to only untranscribed files
    pending = [w for w in wav_files if w.name not in existing_transcripts]
    print(f"   Pending transcription: {len(pending)} files\n")

    # Load Whisper model
    print("2. Loading faster-whisper large-v3 model...")
    from faster_whisper import WhisperModel
    model = WhisperModel(MODEL_SIZE, device=DEVICE, compute_type="auto")
    print("   Model loaded ✅\n")

    # Transcribe
    print("3. Transcribing audio files...")
    new_transcripts = transcribe_all(pending, model)
    all_transcripts = {**existing_transcripts, **new_transcripts}

    # Save raw transcripts
    with open(TRANSCRIPTS, 'w') as f:
        json.dump(all_transcripts, f, indent=2, ensure_ascii=False)
    print(f"\n   Saved {len(all_transcripts)} transcripts → {TRANSCRIPTS}")

    # Load chat entries
    print("\n4. Matching transcripts to chat entries...")
    source_file = ENRICHED_FILE if ENRICHED_FILE.exists() else GEMINI_FILE
    print(f"   Using: {source_file.name}")
    with open(source_file) as f:
        entries = json.load(f)

    updated = match_transcripts_to_entries(entries, wav_map, all_transcripts)
    print(f"   Updated {updated} entries with audio transcripts")

    # Save updated entries
    with open(OUTPUT, 'w') as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)
    print(f"   Saved → {OUTPUT}")

    # Stats
    non_empty = sum(1 for t in all_transcripts.values() if t.strip())
    print(f"\n✅ Done!")
    print(f"   Total WAVs transcribed: {len(all_transcripts)}")
    print(f"   Non-empty transcripts:  {non_empty}")
    print(f"   Chat entries updated:   {updated}")
    print(f"\nNext step: re-run generate_vault.py to rebuild vault with audio transcripts.")
