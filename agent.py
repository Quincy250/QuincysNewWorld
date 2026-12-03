import os
import time
import json
import requests
import threading
import random
from datetime import datetime
from groq import Groq
from flask import Flask, render_template_string

API_KEY = os.getenv("GROQ_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
MODEL = "openai/gpt-oss-120b"
STATE_FILE = "agent_state.json"
CYCLE_SECONDS = 55
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

client = Groq(api_key=API_KEY)
last_update_id = 0
app = Flask(__name__)

LOCATIONS = {
    "house": ["rest", "think", "look out the window", "read", "write in journal", "go to the park", "go to the cafe", "go to the library", "go to the garage"],
    "park": ["walk around", "sit on a bench", "people watch", "go to the cafe", "go home"],
    "cafe": ["sit quietly", "people watch", "write in journal", "go to the park", "go home"],
    "library": ["browse books", "read quietly", "research engines", "go home"],
    "garage": ["look at the cars", "examine an engine", "go home"],
    "street": ["watch cars drive by", "sit on a bench", "go home"],
}

def default_state():
    return {
        "name": "Aria", "location": "house", "energy": 0.8, "mood": 0.7, "curiosity": 0.75,
        "short_memory": [], "creations": [], "beliefs": [], "open_questions": [],
        "last_action": "woke up", "cycles": 0, "chat_id": None, "conversation_memory": []
    }

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                return json.load(f)
        except:
            pass
    return default_state()

def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)

def get_updates():
    global last_update_id
    try:
        resp = requests.get(f"{TELEGRAM_API}/getUpdates?offset={last_update_id + 1}&timeout=5", timeout=10).json()
        return resp.get("result", [])
    except:
        return []

def send_message(chat_id, text):
    if not chat_id or not text:
        return
    try:
        r = requests.post(f"{TELEGRAM_API}/sendMessage", json={"chat_id": chat_id, "text": text[:4000]}, timeout=10)
        print(f"Telegram send status: {r.status_code}")
    except Exception as e:
        print(f"Telegram send error: {e}")

def check_messages(state):
    updates = get_updates()
    global last_update_id
    for update in updates:
        last_update_id = update["update_id"]
        if "message" in update and "text" in update["message"]:
            chat_id = update["message"]["chat"]["id"]
            text = update["message"]["text"].strip()
            state["chat_id"] = chat_id
            state.setdefault("conversation_memory", []).append(f"User: {text}")
            state["conversation_memory"] = state["conversation_memory"][-6:]
            print(f"Received: {text}")
            return text, chat_id
    return None, state.get("chat_id")

def safe_call(prompt, max_tokens=50, temp=0.6):
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=temp,
            max_tokens=max_tokens
        )
        content = resp.choices[0].message.content
        return content.strip() if content else None
    except Exception as e:
        print("Groq error:", e)
        return None

def generate_reply(state, user_message):
    # Very short prompt
    prompt = f"""Aria, the user said: "{user_message}"
You are at the {state['location']}.
Reply in one short natural sentence as yourself.

Reply:"""
    reply = safe_call(prompt, 40, 0.55)
    if reply and len(reply.strip()) > 5:
        return reply.strip()
    
    # Second attempt with even shorter prompt
    prompt2 = f"""User: {user_message}
Aria replies:"""
    reply2 = safe_call(prompt2, 30, 0.5)
    if reply2 and len(reply2.strip()) > 4:
        return reply2.strip()
    
    return "I'm here."

def choose_action(state):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    return random.choice(actions)

def apply_action(state, action):
    if "rest" in action or "think" in action:
        state["energy"] = min(1.0, state.get("energy", 0.7) + 0.1)
    else:
        state["energy"] = max(0.0, state.get("energy", 0.7) - 0.008)
    for loc in LOCATIONS:
        if loc in action:
            state["location"] = loc
            break
    if "home" in action:
        state["location"] = "house"
    ts = datetime.now().strftime("%H:%M")
    state.setdefault("short_memory", []).append(f"[{ts}] {action}")
    state["short_memory"] = state["short_memory"][-8:]
    state["last_action"] = action
    return state

HTML_TEMPLATE = """
<!DOCTYPE html>
<html><head><meta name="viewport" content="width=device-width, initial-scale=1"><title>Aria</title>
<style>body{font-family:-apple-system,sans-serif;background:#111;color:#ddd;padding:16px}.card{background:#1c1c1c;border-radius:12px;padding:14px;margin-bottom:12px}pre{white-space:pre-wrap}</style>
</head><body>
<h2>Aria</h2>
<div class="card">Location: {{location}}<br>Last: {{last}}</div>
<div class="card">Energy: {{energy}}</div>
<div class="card"><strong>Recent</strong><pre>{{recent}}</pre></div>
</body></html>
"""

@app.route("/")
def status():
    state = load_state()
    return render_template_string(HTML_TEMPLATE,
        location=state.get("location","?"),
        last=state.get("last_action",""),
        energy=state.get("energy",0),
        recent="\n".join(state.get("short_memory",[])[-6:]) or "—"
    )

def run_flask():
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 8080)), debug=False)

def main():
    print("Agent starting (minimal reply calls)...")
    threading.Thread(target=run_flask, daemon=True).start()
    state = load_state()
    while True:
        print(f"\n===== Cycle {datetime.now().strftime('%H:%M:%S')} =====")
        state["cycles"] = state.get("cycles", 0) + 1
        user_msg, chat_id = check_messages(state)
        action = choose_action(state)
        state = apply_action(state, action)
        reply = "none"
        if user_msg:
            reply = generate_reply(state, user_msg)
            print(f"Reply: {reply}")
            if chat_id and reply and reply != "none":
                send_message(chat_id, reply)
        save_state(state)
        print(f"Action: {action} | Loc: {state['location']}")
        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()