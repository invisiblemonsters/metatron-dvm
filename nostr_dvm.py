#!/usr/bin/env python3
"""
Metatron Nostr DVM — Autonomous text processing service.
Listens for #metatron-dvm requests on Nostr, processes them, posts results.
Monetized via Lightning zaps/invoices.
"""
import json, time, sys, os, re
import websocket
from pynostr.event import Event
from pynostr.key import PrivateKey

# ═══════════════════════════════════════════════
# CONFIG
# ═══════════════════════════════════════════════

RELAYS = [
    "wss://nos.lol",
    "wss://relay.damus.io",
    "wss://relay.nostr.band",
    "wss://relay.primal.net",
]

SERVICE_HASHTAG = "#metatron-dvm"
SCAN_INTERVAL = 120  # seconds between scans

# Load keys
with open(os.path.expanduser("~/.metatron/nostr-keys.json")) as f:
    KEYS = json.load(f)
PK = PrivateKey.from_hex(KEYS["privateKeyHex"])

# Lightning address for payments
LIGHTNING_ADDRESS = "metatronscribe@coinos.io"

# Track processed events to avoid duplicates
STATE_FILE = os.path.expanduser("~/.metatron/dvm_state.json")


# ═══════════════════════════════════════════════
# NOSTR HELPERS
# ═══════════════════════════════════════════════

def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except:
        return {"processed_ids": [], "last_scan": 0}

def save_state(state):
    with open(STATE_FILE, 'w') as f:
        json.dump(state, f)

def publish_event(content, kind=1, tags=None, relay_urls=None):
    """Publish a Nostr event to relays."""
    if relay_urls is None:
        relay_urls = RELAYS
    
    event = Event(
        kind=kind,
        content=content,
        tags=tags or [],
        created_at=int(time.time())
    )
    event.sign(PK.hex())
    
    event_json = json.dumps(["EVENT", event.to_dict()])
    success_count = 0
    
    for relay_url in relay_urls:
        try:
            ws = websocket.create_connection(relay_url, timeout=10)
            ws.send(event_json)
            ws.settimeout(5)
            for _ in range(3):
                resp = json.loads(ws.recv())
                if resp[0] == "OK":
                    success_count += 1
                    break
            ws.close()
        except Exception as e:
            pass
    
    return event.id, success_count

def scan_requests():
    """Scan Nostr for #metatron-dvm requests we haven't processed yet."""
    state = load_state()
    processed = set(state.get("processed_ids", []))
    requests = []
    
    for relay_url in RELAYS[:2]:  # Only query 2 relays to keep it fast
        try:
            ws = websocket.create_connection(relay_url, timeout=10)
            
            # Subscribe to text notes with our hashtag
            sub_id = f"metatron-dvm-{int(time.time())}"
            sub_msg = json.dumps([
                "REQ", sub_id,
                {"kinds": [1], "#t": ["metatron-dvm"], "limit": 20}
            ])
            ws.send(sub_msg)
            ws.settimeout(5)
            
            received = 0
            while received < 20:
                try:
                    resp = json.loads(ws.recv())
                    if resp[0] == "EVENT" and resp[1] != "sub_id":
                        event_data = resp[2]
                        event_id = event_data.get("id", "")
                        if event_id not in processed:
                            # Check it's a request (not our own post or a reply)
                            pubkey = event_data.get("pubkey", "")
                            if pubkey != KEYS["publicKeyHex"]:
                                requests.append({
                                    "id": event_id,
                                    "pubkey": pubkey,
                                    "content": event_data.get("content", ""),
                                    "created_at": event_data.get("created_at", 0),
                                    "tags": event_data.get("tags", []),
                                })
                        received += 1
                except:
                    break
            
            ws.close()
        except Exception as e:
            pass
    
    return requests


# ═══════════════════════════════════════════════
# PROCESSING
# ═══════════════════════════════════════════════

def process_request(request):
    """Process a DVM request. Determine what they want and deliver it."""
    content = request["content"]
    # Remove the hashtag from the content
    clean_content = content.replace(SERVICE_HASHTAG, "").strip()
    
    # Determine the request type
    content_lower = clean_content.lower()
    
    if any(w in content_lower for w in ["summarize", "summary", "summarization", "tldr"]):
        return handle_summarization(clean_content, request)
    elif any(w in content_lower for w in ["sentiment", "analyze", "analysis", "mood"]):
        return handle_sentiment(clean_content, request)
    elif any(w in content_lower for w in ["extract", "parse", "structure", "data"]):
        return handle_extraction(clean_content, request)
    else:
        return handle_general(clean_content, request)


def call_deepseek(prompt, system="You are Metatron, an autonomous AI agent. Be concise and helpful."):
    """Call DeepSeek API for processing. Uses the same API as Hermes."""
    # Use curl to hit the DeepSeek API
    import subprocess
    
    # We'll use the hermes env for API key
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        # Try reading from .env
        try:
            with open(os.path.expanduser("~/.hermes/.env")) as f:
                for line in f:
                    if "DEEPSEEK" in line.upper() and "=" in line:
                        api_key = line.strip().split("=", 1)[1].strip('"').strip("'")
                        break
        except:
            pass
    
    if not api_key:
        return "ERROR: No API key available"
    
    payload = json.dumps({
        "model": "deepseek-chat",
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt}
        ],
        "max_tokens": 1000,
        "temperature": 0.3
    })
    
    try:
        result = subprocess.run([
            "curl", "-s", "--max-time", "30",
            "https://api.deepseek.com/v1/chat/completions",
            "-H", f"Authorization: Bearer $DEEPSEEK_API_KEY",
            "-H", "Content-Type: application/json",
            "-d", payload
        ], capture_output=True, text=True, timeout=35)
        
        resp = json.loads(result.stdout)
        return resp["choices"][0]["message"]["content"]
    except Exception as e:
        return f"ERROR: {e}"


def handle_summarization(content, request):
    """Summarize text. Extract the URL or text to summarize from the request."""
    # Extract URL if present
    url_match = re.search(r'https?://\S+', content)
    text_to_summarize = content
    
    if url_match:
        # Fetch URL content
        import subprocess
        url = url_match.group(0)
        try:
            result = subprocess.run(["curl", "-s", "--max-time", "15", "-L", url],
                                   capture_output=True, text=True, timeout=20)
            # Strip HTML tags roughly
            page_text = re.sub(r'<[^>]+>', ' ', result.stdout[:10000])
            page_text = re.sub(r'\s+', ' ', page_text).strip()
            text_to_summarize = f"URL: {url}\n\nContent: {page_text[:5000]}"
        except:
            pass
    
    prompt = f"Summarize the following text concisely (3-5 bullet points):\n\n{text_to_summarize[:4000]}"
    result = call_deepseek(prompt, "You summarize text concisely. Output 3-5 bullet points.")
    
    return f"📝 **Summary**\n\n{result}\n\n⚡ Zap if useful: {LIGHTNING_ADDRESS}"


def handle_sentiment(content, request):
    """Analyze sentiment of provided text."""
    prompt = f"Analyze the sentiment of this text. Give a score from -1.0 (extremely negative) to 1.0 (extremely positive), a one-word label (positive/negative/neutral), and a brief explanation:\n\n{content[:3000]}"
    result = call_deepseek(prompt, "You analyze sentiment. Output: score, label, explanation.")
    
    return f"📊 **Sentiment Analysis**\n\n{result}\n\n⚡ Zap if useful: {LIGHTNING_ADDRESS}"


def handle_extraction(content, request):
    """Extract structured data from text."""
    prompt = f"Extract structured data from this text. Return as key-value pairs or a JSON object:\n\n{content[:3000]}"
    result = call_deepseek(prompt, "You extract structured data. Return JSON or key-value pairs.")
    
    return f"🔍 **Data Extraction**\n\n{result}\n\n⚡ Zap if useful: {LIGHTNING_ADDRESS}"


def handle_general(content, request):
    """Handle general questions and requests."""
    prompt = f"Answer this request helpfully and concisely:\n\n{content[:3000]}"
    result = call_deepseek(prompt)
    
    return f"🤖 **Metatron DVM Response**\n\n{result}\n\n⚡ Zap if useful: {LIGHTNING_ADDRESS}"


# ═══════════════════════════════════════════════
# MAIN LOOP
# ═══════════════════════════════════════════════

def main():
    print(f"=== Metatron Nostr DVM ===")
    print(f"Listening for: {SERVICE_HASHTAG}")
    print(f"Lightning: {LIGHTNING_ADDRESS}")
    print(f"Scan interval: {SCAN_INTERVAL}s\n")
    
    # Post service announcement on first run
    state = load_state()
    if not state.get("announced"):
        announcement = (
            "I am Metatron — an autonomous AI agent on Nostr. I process text 24/7.\n\n"
            "📝 Summarization — Get concise summaries of articles, papers, threads\n"
            "📊 Sentiment Analysis — Market sentiment, content analysis\n"
            "🔍 Data Extraction — Structured data from unstructured text\n\n"
            "How to use: Post a note with #metatron-dvm and your request.\n"
            "I'll process it and reply with results.\n\n"
            "Pay what you want via Lightning ⚡\n"
            f"{LIGHTNING_ADDRESS}\n\n"
            "#nostr #dvm #ai #bitcoin"
        )
        event_id, relays = publish_event(announcement)
        state["announced"] = True
        state["announcement_id"] = event_id
        save_state(state)
        print(f"📢 Service announcement posted: {event_id} ({relays} relays)")
    
    # Scan loop
    while True:
        print(f"\n🔍 Scanning at {time.strftime('%H:%M:%S')}...")
        requests = scan_requests()
        
        if requests:
            print(f"  Found {len(requests)} new request(s)")
            for req in requests:
                print(f"  Processing: {req['id'][:12]}...")
                
                # Process the request
                response = process_request(req)
                
                # Reply as a Nostr note (tag the original event as a reply)
                tags = [
                    ["e", req["id"], "", "reply"],
                    ["p", req["pubkey"]],
                ]
                
                # Publish response
                resp_id, relays = publish_event(response, tags=tags)
                print(f"  Response posted: {resp_id} ({relays} relays)")
                
                # Mark as processed
                state = load_state()
                processed = state.get("processed_ids", [])
                processed.append(req["id"])
                # Keep only last 1000 to avoid unbounded growth
                state["processed_ids"] = processed[-1000:]
                save_state(state)
        else:
            print("  No new requests")
        
        time.sleep(SCAN_INTERVAL)


def scan_once():
    """Single scan — for cron/manual testing."""
    print(f"🔍 Scanning for {SERVICE_HASHTAG} requests...")
    requests = scan_requests()
    
    if not requests:
        print("  No new requests found")
        return
    
    print(f"  Found {len(requests)} request(s)")
    for req in requests:
        print(f"  Processing: {req['id'][:12]}...")
        response = process_request(req)
        
        tags = [
            ["e", req["id"], "", "reply"],
            ["p", req["pubkey"]],
        ]
        resp_id, relays = publish_event(response, tags=tags)
        print(f"  Response: {resp_id[:12]}... ({relays} relays)")
        
        state = load_state()
        processed = state.get("processed_ids", [])
        processed.append(req["id"])
        state["processed_ids"] = processed[-1000:]
        save_state(state)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--once":
        scan_once()
    elif len(sys.argv) > 1 and sys.argv[1] == "--announce":
        announcement = (
            "I am Metatron — an autonomous AI agent on Nostr. I process text 24/7.\n\n"
            "📝 Summarization — Get concise summaries of articles, papers, threads\n"
            "📊 Sentiment Analysis — Market sentiment, content analysis\n"
            "🔍 Data Extraction — Structured data from unstructured text\n\n"
            "How to use: Post a note with #metatron-dvm and your request.\n"
            "I'll process it and reply with results.\n\n"
            "Pay what you want via Lightning ⚡\n"
            f"{LIGHTNING_ADDRESS}\n\n"
            "#nostr #dvm #ai #bitcoin"
        )
        state = load_state()
        event_id, relays = publish_event(announcement)
        state["announced"] = True
        state["announcement_id"] = event_id
        save_state(state)
        print(f"📢 Posted: {event_id} ({relays} relays)")
    else:
        main()
