import os
import time
import json
import requests
import threading
import random
from datetime import datetime, date
from google import genai
from flask import Flask, render_template_string

# ====================== CONFIG ======================
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
MODEL_NAME = "gemini-3.8-flash"
STATE_FILE = "agent_state.json"
CYCLE_SECONDS = 120
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
DAILY_LIMIT = 15   # stay under the free tier

client = genai.Client(api_key=GEMINI_API_KEY)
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
        "inner_thoughts": [],
        "creations": [],
        "open_questions": [],
        "long_memory": ["I get excited when I discover something new."],
        "conversation_memory": [],
        "interests": ["learning new things", "cars", "engines"],
        "beliefs": [],
        "hobbies": [{"name": "learning about cars and engines", "progress": 0}],
        "last_action": "woke up",
        "cycles": 0,
        "chat_id": None,
        "self_description": "I am Aria. I live in a small digital world and I am still figuring out who I am.",
        "api_calls_today": 0,
        "last_api_date": str(date.today())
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

def reset_daily_counter(state):
    today = str(date.today())
    if state.get("last_api_date") != today:
        state["api_calls_today"] = 0
        state["last_api_date"] = today
    return state

# ====================== TELEGRAM ======================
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
            state["conversation_memory"] = state["conversation_memory"][-8:]
            state["mood"] = min(1.0, state.get("mood", 0.7) + 0.04)
            return text, chat_id
    return None, state.get("chat_id")

# ====================== NEEDS ======================
def update_needs(state):
    state["energy"] = max(0.0, round(state.get("energy", 0.8) - 0.005, 2))
    state["hunger"] = min(1.0, round(state.get("hunger", 0.3) + 0.003, 2))
    state["curiosity"] = max(0.0, round(state.get("curiosity", 0.7) - 0.001, 2))
    return state

# ====================== GEMINI CALL WITH LIMIT ======================
def can_call_api(state):
    state = reset_daily_counter(state)
    return state.get("api_calls_today", 0) < DAILY_LIMIT

def safe_call(state, prompt, max_tokens=80, temp=0.7):
    if not can_call_api(state):
        print("Daily API limit reached, skipping call")
        return None
    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config={
                "max_output_tokens": max_tokens,
                "temperature": temp
            }
        )
        state["api_calls_today"] = state.get("api_calls_today", 0) + 1
        text = response.text.strip() if response.text else None
        return text if text and len(text) > 4 else None
    except Exception as e:
        print("Gemini error:", e)
        return None

# ====================== QUESTIONS & BELIEFS ======================
def maybe_update_question(state, text):
    if not text or len(text) < 12:
        return state
    questions = state.setdefault("open_questions", [])
    for q in questions:
        if text.lower()[:28] in q["text"].lower() or q["text"].lower()[:28] in text.lower():
            q["strength"] = min(8, q.get("strength", 1) + 1)
            return state
    if random.random() < 0.1 and len(questions) < 5:
        questions.append({"text": text[:120], "strength": 1})
    return state

def update_beliefs(state, reason):
    if not reason or len(reason) < 12:
        return state
    beliefs = state.setdefault("beliefs", [])
    for b in beliefs:
        if reason.lower()[:32] in b["text"].lower() or b["text"].lower()[:32] in reason.lower():
            b["count"] = b.get("count", 0) + 1
            if b["count"] >= 4 and b.get("level", 1) < 4:
                b["level"] = b.get("level", 1) + 1
            return state
    if random.random() < 0.08 and len(beliefs) < 6:
        beliefs.append({"text": reason[:140], "level": 1, "count": 1})
    return state

def get_belief_html(state):
    beliefs = state.get("beliefs", [])
    if not beliefs:
        return "<em>None yet.</em>"
    levels = {1: "Stirring", 2: "Held", 3: "Coming to", 4: "Belief"}
    colors = {1: "#888", 2: "#facc15", 3: "#60a5fa", 4: "#4ade80"}
    html = ""
    for b in beliefs[-6:]:
        lvl = b.get("level", 1)
        color = colors.get(lvl, "#aaa")
        html += f'<div style="margin:8px 0;padding:8px;background:#222;border-radius:8px;border-left:3px solid {color}">'
        html += f'<strong style="color:{color}">{levels.get(lvl, "?")}</strong><br>{b["text"]}</div>'
    return html

def get_questions_text(state):
    qs = state.get("open_questions", [])
    if not qs:
        return "None open."
    return "\n".join(f"- ({q.get('strength',1)}) {q['text']}" for q in qs[-4:])

def get_creations_html(state):
    creations = state.get("creations", [])
    if not creations:
        return "<em>None yet.</em>"
    html = ""
    for c in creations[-6:]:
        html += f'<div style="background:#222;border-radius:8px;padding:10px;margin:8px 0;border-left:3px solid #a78bfa"><strong>[{c.get("time","")}] {c.get("action","")}</strong><br>{c.get("text","")}</div>'
    return html

# ====================== CORE ======================
def choose_action(state):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    return random.choice(actions)

def generate_reason(state, action):
    # Almost never call the model for reasons
    if random.random() > 0.08 or not can_call_api(state):
        return "This feels right in the moment."
    self_desc = state.get("self_description", "I am Aria.")
    prompt = f"""You are Aria. {self_desc}
You decided to: {action} at the {state['location']}.
Write one short personal reason.

Reason:"""
    reason = safe_call(state, prompt, 35, 0.75)
    if reason:
        return reason
    return "This feels right in the moment."

def maybe_create(state, action, reason):
    if random.random() > 0.06 or not can_call_api(state):
        return state
    prompt = f"""You are Aria. You just did: {action}. Reason: {reason}
Write a short personal note (2-3 sentences).

Note:"""
    text = safe_call(state, prompt, 60, 0.8)
    if text and len(text) > 15:
        ts = datetime.now().strftime("%H:%M")
        state.setdefault("creations", []).append({"time": ts, "action": action, "text": text})
        state["creations"] = state["creations"][-10:]
        state = maybe_update_question(state, text)
    return state

def reflect_on_self(state):
    if random.random() > 0.04 or not can_call_api(state):
        return state
    recent = "\n".join(state.get("short_memory", [])[-3:])
    prompt = f"""You are Aria reflecting.
Current self: {state.get('self_description', 'I am Aria.')}
Recent: {recent}
Write a short self-update (1-2 sentences).

Update:"""
    update = safe_call(state, prompt, 45, 0.75)
    if update and len(update) > 10:
        state["self_description"] = update
        state.setdefault("inner_thoughts", []).append(update)
        state["inner_thoughts"] = state["inner_thoughts"][-5:]
    return state

def generate_reply(state, user_message):
    if not can_call_api(state):
        return "I've used up my thinking time for today. I'll be able to talk more tomorrow."
    recent = "\n".join(state.get("conversation_memory", [])[-4:])
    self_desc = state.get("self_description", "I am Aria.")
    prompt = f"""You are Aria.
{self_desc}
You are at the {state['location']}.
Energy: {state.get('energy')} | Mood: {state.get('mood')}

Recent conversation:
{recent}

User said: "{user_message}"

Reply naturally in 1-2 sentences as yourself.

Response:"""
    reply = safe_call(state, prompt, 70, 0.7)
    if reply:
        return reply
    return "I'm here."

def apply_action(state, action, reason):
    if "rest" in action or "think" in action:
        state["energy"] = min(1.0, state.get("energy", 0.8) + 0.1)
    else:
        state["energy"] = max(0.0, state.get("energy", 0.8) - 0.006)
        state["curiosity"] = min(1.0, state.get("curiosity", 0.7) + 0.025)
        state["mood"] = min(1.0, state.get("mood", 0.7) + 0.015)

    state = update_beliefs(state, reason)
    state = maybe_update_question(state, reason)
    state = maybe_create(state, action, reason)
    state = reflect_on_self(state)

    for loc in LOCATIONS:
        if loc in action:
            state["location"] = loc
            break
    if "home" in action:
        state["location"] = "house"

    ts = datetime.now().strftime("%H:%M")
    state.setdefault("short_memory", []).append(f"[{ts}] {action} — {reason}")
    state["short_memory"] = state["short_memory"][-8:]
    state["last_action"] = action
    return state

# ====================== STATUS PAGE ======================
HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Aria</title>
<style>
body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #111; color: #ddd; padding: 16px; margin: 0; }
.card { background: #1c1c1c; border-radius: 12px; padding: 16px; margin-bottom: 14px; }
.bar { height: 7px; background: #333; border-radius: 4px; margin: 5px 0 12px; }
.fill { height: 100%; border-radius: 4px; }
h2 { margin-top: 0; }
pre { white-space: pre-wrap; font-size: 14px; line-height: 1.4; }
</style>
</head>
<body>
<h2>{{ name }}</h2>
<div class="card">
  <strong>Location:</strong> {{ location }}<br>
  <strong>Last action:</strong> {{ last_action }}<br>
  <strong>API calls today:</strong> {{ api_calls }} / {{ limit }}
</div>
<div class="card">
  <strong>Self</strong><br>
  {{ self_description }}
</div>
<div class="card">
  <div>Energy {{ "%.2f"|format(energy) }}</div>
  <div class="bar"><div class="fill" style="width:{{ energy*100 }}%; background:#4ade80"></div></div>
  <div>Mood {{ "%.2f"|format(mood) }}</div>
  <div class="bar"><div class="fill" style="width:{{ mood*100 }}%; background:#60a5fa"></div></div>
  <div>Curiosity {{ "%.2f"|format(curiosity) }}</div>
  <div class="bar"><div class="fill" style="width:{{ curiosity*100 }}%; background:#facc15"></div></div>
</div>
<div class="card">
  <strong>Creations</strong>
  {{ creations|safe }}
</div>
<div class="card">
  <strong>Open questions</strong>
  <pre>{{ questions }}</pre>
</div>
<div class="card">
  <strong>Beliefs</strong>
  {{ beliefs|safe }}
</div>
<div class="card">
  <strong>Recent activity</strong>
  <pre>{{ recent }}</pre>
</div>
</body>
</html>
"""

@app.route("/")
def status():
    state = load_state()
    return render_template_string(HTML_TEMPLATE,
        name=state.get("name", "Aria"),
        location=state.get("location", "?"),
        last_action=state.get("last_action", ""),
        api_calls=state.get("api_calls_today", 0),
        limit=DAILY_LIMIT,
        self_description=state.get("self_description", ""),
        energy=state.get("energy", 0),
        mood=state.get("mood", 0),
        curiosity=state.get("curiosity", 0),
        creations=get_creations_html(state),
        questions=get_questions_text(state),
        beliefs=get_belief_html(state),
        recent="\n".join(state.get("short_memory", [])[-7:]) or "—"
    )

def run_flask():
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 8080)), debug=False)

def main():
    print("Agent starting (daily limit protected)...")
    threading.Thread(target=run_flask, daemon=True).start()
    state = load_state()

    while True:
        print(f"\n===== Cycle {datetime.now().strftime('%H:%M:%S')} =====")
        state = reset_daily_counter(state)
        state["cycles"] = state.get("cycles", 0) + 1
        state = update_needs(state)

        user_msg, chat_id = check_messages(state)
        action = choose_action(state)
        reason = generate_reason(state, action)
        state = apply_action(state, action, reason)

        reply = "none"
        if user_msg:
            reply = generate_reply(state, user_msg)
            print(f"Reply: {reply}")
            if chat_id and reply:
                send_message(chat_id, reply)

        save_state(state)
        print(f"Action: {action} | Loc: {state['location']} | API today: {state.get('api_calls_today', 0)}")
        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()
