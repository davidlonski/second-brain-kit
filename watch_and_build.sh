#!/bin/bash
# Full pipeline: wait for clustering → transcribe audio → embed images → build vault
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "[watch] Waiting for cluster_topics.py to finish..."
while pgrep -f cluster_topics > /dev/null; do
    sleep 15
done
echo "[watch] Clustering done!"

echo "[watch] Running audio transcription (faster-whisper)..."
python3 "$SCRIPT_DIR/transcribe_audio.py" 2>&1 | tee "$SCRIPT_DIR/transcribe.log"

echo "[watch] Embedding images into vault Assets/..."
python3 "$SCRIPT_DIR/embed_images.py" 2>&1 | tee "$SCRIPT_DIR/images.log"

echo "[watch] Building Obsidian vault..."
python3 "$SCRIPT_DIR/generate_vault.py" 2>&1 | tee "$SCRIPT_DIR/vault.log"

echo "[watch] VAULT_DONE"
