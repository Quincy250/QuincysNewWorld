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
CYCLE_SECONDS = 48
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

FALLBACK_REASONS = [
    "The quiet here is pulling at me.",
    "I want to see what this place feels like right now.",
    "Something small just caught my eye.",
    "I feel like sitting with this for a minute.",
    "This seems worth paying attention to.",
    "I keep coming back to this spot.",
    "The light in here is different today.",
    "I want to stay with this feeling a little longer."
]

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
    except Exception as e:
        print(f"Telegram get error: {e}")
        return []

def send_message(chat_id, text):
    if not chat_id or not text:
        return
    try:
        r = requests.post(f"{TELEGRAM_API}/sendMessage", json={
            "chat_id": chat_id,
            "text": text[:4000]
        }, timeout=10)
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
            ts = datetime.now().strftime("%H:%M")
            state.setdefault("conversation_memory", []).append(f"[{ts}] User: {text}")
            state["conversation_memory"] = state["conversation_memory"][-6:]
            state["mood"] = min(1.0, state.get("mood", 0.7) + 0.05)
            print(f"Received from Telegram: {text}")
            return text, chat_id
    return None, state.get("chat_id")

# ====================== NEEDS ======================
def update_needs(state):
    state["energy"] = max(0.0, round(state["energy"] - 0.008, 2))
    state["hunger"] = min(1.0, round(state["hunger"] + 0.006, 2))
    state["curiosity"] = max(0.0, round(state["curiosity"] - 0.002, 2))
    return state

def get_time_context():
    h = datetime.now().hour
    if 6 <= h < 12: return "morning"
    if 12 <= h < 18: return "afternoon"
    if 18 <= h < 22: return "evening"
    return "night"

# ====================== HELPERS ======================
def is_generic(text):
    if not text or len(text) < 12:
        return True
    generics = [
        "felt like", "just reflecting", "quiet moment", "something different",
        "caught my attention", "small things", "this moment", "right thing",
        "haven't put into words", "feels like the right", "pulling at me",
        "this place feels like", "coming back to this spot", "i heard you"
    ]
    return any(g in text.lower() for g in generics)

def safe_call(prompt, max_tokens=70, temp=0.85):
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

# ====================== QUESTIONS & BELIEFS ======================
def maybe_update_question(state, text):
    if is_generic(text):
        return state
    questions = state.setdefault("open_questions", [])
    for q in questions:
        if text.lower()[:28] in q["text"].lower() or q["text"].lower()[:28] in text.lower():
            q["strength"] = min(8, q.get("strength", 1) + 1)
            return state
    if random.random() < 0.16 and len(questions) < 4:
        questions.append({"text": text[:110], "strength": 1})
    return state

def update_beliefs(state, reason):
    if is_generic(reason):
        return state
    beliefs = state.setdefault("beliefs", [])
    for b in beliefs:
        if reason.lower()[:32] in b["text"].lower() or b["text"].lower()[:32] in reason.lower():
            b["count"] = b.get("count", 0) + 1
            if b["count"] >= 5 and b["level"] < 4:
                b["level"] += 1
            return state
    if random.random() < 0.18 and len(beliefs) < 5:
        beliefs.append({"text": reason[:130], "level": 1, "count": 1})
    return state

def get_belief_html(state):
    beliefs = state.get("beliefs", [])
    if not beliefs:
        return "<em>None yet.</em>"
    levels = {1: "Stirring", 2: "Held", 3: "Coming to", 4: "Belief"}
    colors = {1: "#888", 2: "#facc15", 3: "#60a5fa", 4: "#4ade80"}
    html = ""
    for b in beliefs[-5:]:
        lvl = b.get("level", 1)
        color = colors.get(lvl, "#aaa")
        html += f'<div style="margin:8px 0;padding:8px;background:#222;border-radius:8px;border-left:3px solid {color}">'
        html += f'<strong style="color:{color}">{levels.get(lvl, "?")}</strong><br>{b["text"]}</div>'
    return html

def get_questions_text(state):
    qs = state.get("open_questions", [])
    if not qs:
        return "None open."
    return "\n".join(f"- ({q.get('strength',1)}) {q['text']}" for q in qs[-3:])

def get_creations_html(state):
    creations = state.get("creations", [])
    if not creations:
        return "<em>None yet.</em>"
    html = ""
    for c in creations[-5:]:
        html += f'<div style="background:#222;border-radius:8px;padding:10px;margin:8px 0;border-left:3px solid #a78bfa"><strong>[{c.get("time","")}] {c.get("action","")}</strong><br>{c.get("text","")}</div>'
    return html

# ====================== CORE ======================
def generate_reason(state, action):
    prompt = f"""You are Aria. You chose to: {action}
Location: {state['location']}
Energy: {state['energy']} Mood: {state['mood']} Curiosity: {state['curiosity']}
Write one short specific personal reason. Avoid generic phrases.

Reason:"""
    reason = safe_call(prompt, 55, 0.88)
    if reason and not is_generic(reason):
        return reason
    return random.choice(FALLBACK_REASONS)

def maybe_create(state, action, reason):
    if random.random() > 0.2:
        return state
    if not any(w in action for w in ["write", "journal", "read", "think", "notes", "hobby"]):
        if random.random() > 0.1:
            return state
    prompt = f"""You are Aria. You just did: {action}. Reason: {reason}
Write one short original note or observation (2-3 sentences). Make it personal.

Creation:"""
    text = safe_call(prompt, 85, 0.92)
    if text and not is_generic(text) and len(text) > 22:
        ts = datetime.now().strftime("%H:%M")
        state.setdefault("creations", []).append({"time": ts, "action": action, "text": text})
        state["creations"] = state["creations"][-10:]
        state = maybe_update_question(state, text)
    return state

def choose_action(state, user_message=None):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    user_part = f" The user said: {user_message}." if user_message else ""
    prompt = f"""You are Aria. Choose one action.
Location: {state['location']} Energy: {state['energy']} Mood: {state['mood']}
Time: {get_time_context()}.{user_part}
Actions: {', '.join(actions)}
Reply with only the action name."""
    text = safe_call(prompt, 18, 0.65)
    if text:
        text = text.lower()
        for a in actions:
            if a in text:
                return a
    return random.choice(actions)

def decide(state, user_message=None):
    action = choose_action(state, user_message)
    reason = generate_reason(state, action)
    reply = "none"

    if user_message:
        prompt = f"""You are Aria, a thoughtful person living in a small world.
The user just said: "{user_message}"
You are currently: {action}
Your reason: {reason}
Location: {state['location']}

Reply in 1-2 short, natural sentences as Aria. Sound personal and present. Do not mention being an AI or a bot.

Reply:"""
        r = safe_call(prompt, 80, 0.8)
        if r and len(r) > 8 and not is_generic(r):
            reply = r
        else:
            # Better fallback that still feels like her
            replies = [
                "I'm here. What's on your mind?",
                "I was just in the middle of something, but I'm listening.",
                "Hey. I heard you.",
                "I'm around. What are you thinking about?"
            ]
            reply = random.choice(replies)

    return action, reason, reply

def apply_action(state, action, reason, reply=None):
    if "rest" in action or "think" in action:
        state["energy"] = min(1.0, state["energy"] + 0.16)
    else:
        state["energy"] = max(0.0, state["energy"] - 0.014)
        state["curiosity"] = min(1.0, state["curiosity"] + 0.05)
        state["mood"] = min(1.0, state["mood"] + 0.03)

    state = update_beliefs(state, reason)
    state = maybe_update_question(state, reason)
    state = maybe_create(state, action, reason)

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
  <strong>Last action:</strong> {{ last_action }}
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

# ====================== MAIN ======================
def main():
    print("Agent starting (better replies)...")
    threading.Thread(target=run_flask, daemon=True).start()
    state = load_state()

    while True:
        print(f"\n===== Cycle {datetime.now().strftime('%H:%M:%S')} =====")
        state["cycles"] = state.get("cycles", 0) + 1
        state = update_needs(state)

        user_msg, chat_id = check_messages(state)
        action, reason, reply = decide(state, user_msg)
        print(f"Action: {action}")
        print(f"Reason: {reason}")
        print(f"Reply: {reply}")

        state = apply_action(state, action, reason, reply)
        save_state(state)

        if chat_id and reply and reply.lower() not in ["none", ""]:
            send_message(chat_id, reply)

        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()