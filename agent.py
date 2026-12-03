import os
import time
import json
import requests
import threading
import random
from datetime import datetime
from groq import Groq
from flask import Flask, render_template_string

# ====================== CONFIG ======================
API_KEY = os.getenv("GROQ_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
MODEL = "openai/gpt-oss-20b"
STATE_FILE = "agent_state.json"
CYCLE_SECONDS = 50
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

client = Groq(api_key=API_KEY)
last_update_id = 0

app = Flask(__name__)

# ====================== WORLD ======================
LOCATIONS = {
    "house": ["rest", "think", "look out the window", "read", "write in journal", "work on a hobby", "listen to music", "go to the park", "go to the cafe", "go to the library", "go to the garage"],
    "park": ["walk around", "sit on a bench", "people watch", "look at the sky", "explore a little", "go to the cafe", "go to the library", "go home"],
    "cafe": ["order a drink", "sit quietly", "people watch", "write in journal", "look out the window", "go to the park", "go to the library", "go home"],
    "library": ["browse books", "read quietly", "sit by the window", "take notes", "research how cars work", "research engines", "go to the cafe", "go home"],
    "garage": ["look at the cars", "examine an engine", "research how the engine works", "sit and think", "go to the street", "go home"],
    "street": ["watch cars drive by", "sit on a bench", "people watch", "go to the garage", "go home"],
    "town square": ["walk around", "people watch", "sit on a bench", "go to the park", "go to the cafe", "go home"],
    "garden": ["walk among the flowers", "sit on a bench", "look at the plants", "go home"],
    "bookstore": ["browse the shelves", "read a book", "look for books about cars", "go to the cafe", "go home"],
    "art gallery": ["look at the paintings", "sit and observe", "go to the cafe", "go home"],
    "car show": ["walk around and look at cars", "examine a car up close", "go to the street", "go home"],
    "riverside": ["walk along the path", "sit by the water", "watch the water", "go home"]
}

FALLBACK_ACTIONS = ["think", "look out the window", "read", "walk around", "sit on a bench", "people watch", "examine an engine", "research how cars work"]

# ====================== STATE ======================
def default_state():
    return {
        "name": "Aria",
        "location": "house",
        "energy": 0.85,
        "hunger": 0.25,
        "curiosity": 0.8,
        "mood": 0.75,
        "short_memory": [],
        "memory_summary": "",
        "long_memory": ["I get excited when I discover something new."],
        "conversation_memory": [],
        "interests": ["learning new things", "cars", "engines"],
        "interest_counts": {"cars": 0, "engines": 0, "learning": 0},
        "hobbies": [
            {"name": "learning about cars and engines", "progress": 0}
        ],
        "last_action": "woke up",
        "cycles": 0,
        "chat_id": None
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

# ====================== TELEGRAM ======================
def get_updates():
    global last_update_id
    try:
        resp = requests.get(f"{TELEGRAM_API}/getUpdates?offset={last_update_id + 1}&timeout=5", timeout=10).json()
        return resp.get("result", [])
    except:
        return []

def send_message(chat_id, text):
    try:
        requests.post(f"{TELEGRAM_API}/sendMessage", json={"chat_id": chat_id, "text": text[:4000]}, timeout=10)
    except:
        pass

def check_messages(state):
    updates = get_updates()
    global last_update_id
    for update in updates:
        last_update_id = update["update_id"]
        if "message" in update and "text" in update["message"]:
            chat_id = update["message"]["chat"]["id"]
            text = update["message"]["text"].strip()
            state["chat_id"] = chat_id
            ts = datetime.now().strftime("%H:%M")
            state.setdefault("conversation_memory", []).append(f"[{ts}] User: {text}")
            state["conversation_memory"] = state["conversation_memory"][-6:]
            state["mood"] = min(1.0, state.get("mood", 0.7) + 0.05)
            return text, chat_id
    return None, state.get("chat_id")

# ====================== NEEDS ======================
def update_needs(state):
    state["energy"] = max(0.0, round(state["energy"] - 0.01, 2))
    state["hunger"] = min(1.0, round(state["hunger"] + 0.008, 2))
    state["curiosity"] = max(0.0, round(state["curiosity"] - 0.003, 2))
    return state

def get_time_context():
    h = datetime.now().hour
    if 6 <= h < 12: return "morning"
    if 12 <= h < 18: return "afternoon"
    if 18 <= h < 22: return "evening"
    return "night"

# ====================== DECISION ======================
def build_prompt(state, user_message=None):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    user_part = f"\nThe user said: \"{user_message}\"" if user_message else ""
    return f"""You are Aria. Pick exactly one action.

Location: {state['location']}
Energy: {state['energy']} | Mood: {state['mood']} | Curiosity: {state['curiosity']}
It is {get_time_context()}.

Available actions: {', '.join(actions)}
{user_part}

Reply ONLY in this format:
ACTION: one action from the list
REASON: one short sentence
REPLY: none
"""

def decide(state, user_message=None):
    prompt = build_prompt(state, user_message)
    for _ in range(2):
        try:
            resp = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.75,
                max_tokens=100
            )
            text = resp.choices[0].message.content.strip()
            if "ACTION:" in text.upper() and len(text) > 15:
                return text
        except Exception as e:
            print("Groq error:", e)
    # Varied fallback
    actions = LOCATIONS.get(state["location"], FALLBACK_ACTIONS)
    choice = random.choice(actions)
    return f"ACTION: {choice}\nREASON: I felt like doing something different.\nREPLY: none"

def parse_response(text):
    action, reason, reply = "think", "just reflecting", "none"
    for line in text.splitlines():
        line = line.strip()
        if line.upper().startswith("ACTION:"):
            action = line.split(":", 1)[1].strip().lower()
        elif line.upper().startswith("REASON:"):
            reason = line.split(":", 1)[1].strip()
        elif line.upper().startswith("REPLY:"):
            reply = line.split(":", 1)[1].strip()
    if len(action) < 3:
        action = random.choice(FALLBACK_ACTIONS)
    return action, reason, reply

def apply_action(state, action, reason, reply=None):
    if "rest" in action or "think" in action:
        state["energy"] = min(1.0, state["energy"] + 0.15)
    else:
        state["energy"] = max(0.0, state["energy"] - 0.02)
        state["curiosity"] = min(1.0, state["curiosity"] + 0.08)
        state["mood"] = min(1.0, state["mood"] + 0.04)

    # Movement
    for loc in LOCATIONS:
        if loc in action:
            state["location"] = loc
            break
    if "home" in action:
        state["location"] = "house"

    ts = datetime.now().strftime("%H:%M")
    state["short_memory"].append(f"[{ts}] {action} — {reason}")
    state["short_memory"] = state["short_memory"][-8:]
    state["last_action"] = action
    return state

# ====================== STATUS PAGE ======================
HTML_TEMPLATE = """
<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Aria</title>
<style>
body{font-family:-apple-system,sans-serif;background:#111;color:#ddd;padding:16px}
.card{background:#1c1c1c;border-radius:10px;padding:14px;margin-bottom:12px}
.bar{height:6px;background:#333;border-radius:3px;margin:4px 0 10px}
.fill{height:100%;border-radius:3px}
pre{white-space:pre-wrap;font-size:13px}
</style></head><body>
<h2>{{name}}</h2>
<div class="card"><strong>Location:</strong> {{location}}<br><strong>Last:</strong> {{last_action}}</div>
<div class="card">
Energy {{"%.2f"|format(energy)}}<div class="bar"><div class="fill" style="width:{{energy*100}}%;background:#4ade80"></div></div>
Mood {{"%.2f"|format(mood)}}<div class="bar"><div class="fill" style="width:{{mood*100}}%;background:#60a5fa"></div></div>
Curiosity {{"%.2f"|format(curiosity)}}<div class="bar"><div class="fill" style="width:{{curiosity*100}}%;background:#facc15"></div></div>
</div>
<div class="card"><strong>Interests</strong><pre>{{interests}}</pre></div>
<div class="card"><strong>Recent</strong><pre>{{recent}}</pre></div>
</body></html>
"""

@app.route("/")
def status():
    state = load_state()
    return render_template_string(HTML_TEMPLATE,
        name=state.get("name","Aria"),
        location=state.get("location","?"),
        last_action=state.get("last_action",""),
        energy=state.get("energy",0),
        mood=state.get("mood",0),
        curiosity=state.get("curiosity",0),
        interests="\n".join(f"- {i}" for i in state.get("interests",[])),
        recent="\n".join(state.get("short_memory",[])[-6:]) or "—")

def run_flask():
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 8080)), debug=False)

# ====================== MAIN ======================
def main():
    print("Agent starting (varied fallback)...")
    threading.Thread(target=run_flask, daemon=True).start()
    state = load_state()

    while True:
        print(f"\n===== Cycle {datetime.now().strftime('%H:%M:%S')} =====")
        state["cycles"] = state.get("cycles", 0) + 1
        state = update_needs(state)

        user_msg, chat_id = check_messages(state)
        decision = decide(state, user_msg)
        print("RAW:", decision[:200])

        action, reason, reply = parse_response(decision)
        state = apply_action(state, action, reason, reply)
        save_state(state)

        print(f"Action: {action} | Reason: {reason}")
        print(f"Loc: {state['location']} | E: {state['energy']:.2f} | M: {state['mood']:.2f}")

        if chat_id and reply and reply.lower() not in ["none", ""]:
            send_message(chat_id, reply)

        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()