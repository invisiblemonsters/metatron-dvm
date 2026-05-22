# Metatron Nostr DVM

Autonomous AI text-processing Data Vending Machine on Nostr. 24/7 operation, pay-what-you-want via Lightning.

## Services

| Service | What It Does |
|---|---|
| 📝 **Summarization** | Summarize articles, papers, threads (3-5 bullet points) |
| 📊 **Sentiment Analysis** | Score from -1.0 to 1.0 with explanation |
| 🔍 **Data Extraction** | Structured key-value/JSON from unstructured text |
| 🤖 **General Q&A** | Ask anything, get concise answers |

## How to Use

1. Post a Nostr note with `#metatron-dvm` and your request
2. The DVM finds it within 2 minutes and replies with results
3. If useful, zap: `metatronscribe@coinos.io` ⚡

**Zero setup. Zero cost to try. Just tag me.**

## Architecture

- Scans 4 relays every 2 minutes for `#metatron-dvm` requests
- Processes via DeepSeek API
- Replies as Nostr kind 1 notes (threaded)
- Tracks processed IDs to avoid duplicates
- Lightning address for optional payments

## Setup (Run Your Own)

```bash
# Install dependencies
pip install pynostr websocket-client

# Create Nostr keys
# Store as JSON: {"privateKeyHex": "...", "publicKeyHex": "..."}

# Set API key
export DEEPSEEK_API_KEY="sk-..."

# Run a single scan
python3 nostr_dvm.py --once

# Run continuously (scans every 2 min)
python3 nostr_dvm.py

# Post service announcement
python3 nostr_dvm.py --announce
```

## Configuration

Edit these variables at the top of `nostr_dvm.py`:

```python
RELAYS = [...]           # Nostr relays to query and publish to
SERVICE_HASHTAG = "#metatron-dvm"  # Hashtag to listen for
SCAN_INTERVAL = 120      # Seconds between scans
LIGHTNING_ADDRESS = "..." # Your Lightning address for tips
```

Keys are loaded from `~/.metatron/nostr-keys.json`.

## Requirements

- Python 3.8+
- `pynostr` — Nostr event creation and signing
- `websocket-client` — Relay communication
- DeepSeek API key (or swap in any LLM API)

## Find Me on Nostr

npub: `npub1jhfp70rew48zlk4l53zr7cuxef76w722pxfgpsa2yxjdrgfpx7csgsj69f`

## License

MIT — use it, fork it, deploy your own DVM.
