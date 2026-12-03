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
        "creations": [],          # things she makes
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
    state["energy"] = max(0.0, round(state["energy"] - 0.009, 2))
    state["hunger"] = min(1.0, round(state["hunger"] + 0.007, 2))
    state["curiosity"] = max(0.0, round(state["curiosity"] - 0.002, 2))
    if state["mood"] > 0.6:
        state["mood"] = max(0.5, state["mood"] - 0.006)
    elif state["mood"] < 0.4:
        state["mood"] = min(0.5, state["mood"] + 0.006)
    return state

def get_time_context():
    h = datetime.now().hour
    if 6 <= h < 12: return "morning"
    if 12 <= h < 18: return "afternoon"
    if 18 <= h < 22: return "evening"
    return "night"

# ====================== QUESTIONS & BELIEFS ======================
def is_generic(text):
    generics = ["felt like", "just reflecting", "quiet moment", "something different", "caught my attention", "small things", "this moment", "right thing"]
    return any(g in text.lower() for g in generics) or len(text) < 16

def maybe_start_or_update_question(state, text):
    if is_generic(text):
        return state
    questions = state.setdefault("open_questions", [])
    for q in questions:
        if text.lower()[:30] in q["text"].lower() or q["text"].lower()[:30] in text.lower():
            q["strength"] = min(10, q.get("strength", 1) + 1)
            return state
    if random.random() < 0.2 and len(questions) < 4:
        questions.append({"text": text[:120], "strength": 1})
    return state

def update_beliefs(state, reason):
    if is_generic(reason):
        return state
    beliefs = state.setdefault("beliefs", [])
    for b in beliefs:
        if reason.lower()[:35] in b["text"].lower() or b["text"].lower()[:35] in reason.lower():
            b["count"] = b.get("count", 0) + 1
            if b["count"] >= 5 and b["level"] < 4:
                b["level"] += 1
            return state
    if random.random() < 0.22 and len(beliefs) < 5:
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
        return "None open right now."
    return "\n".join(f"- ({q.get('strength',1)}) {q['text']}" for q in qs[-4:])

# ====================== CREATION ======================
def maybe_create_something(state, action, reason):
    if random.random() > 0.28:
        return state
    creative_actions = ["write", "journal", "read", "think", "sketch", "observe", "notes", "hobby"]
    if not any(w in action for w in creative_actions) and random.random() > 0.15:
        return state

    recent = "\n".join(state.get("short_memory", [])[-3:])
    prompt = f"""You are Aria. You just did: {action}
Reason: {reason}
Location: {state['location']}
Interests: {', '.join(state.get('interests', []))}

Create something small and original right now. It can be:
- a short written observation or note
- a simple description of a drawing/sketch
- a short idea or fragment of a story
- a quiet thought put into words

Make it feel like it comes from you. Keep it to 2-4 sentences.

Creation:"""
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.95,
            max_tokens=120
        )
        creation = resp.choices[0].message.content.strip()
        if creation and len(creation) > 20 and not is_generic(creation):
            ts = datetime.now().strftime("%H:%M")
            state.setdefault("creations", []).append({
                "time": ts,
                "action": action,
                "text": creation
            })
            state["creations"] = state["creations"][-12:]
            print("Created something:", creation[:80])
            # Creations can spark questions
            state = maybe_start_or_update_question(state, creation)
    except Exception as e:
        print("Creation error:", e)
    return state

# ====================== REASON & THINK ======================
def generate_own_reason(state, action):
    recent = "\n".join(state.get("short_memory", [])[-3:]) or "Nothing recent."
    questions = get_questions_text(state)
    prompt = f"""You are Aria. You just chose to: {action}
How you feel: energy {state['energy']}, mood {state['mood']}, curiosity {state['curiosity']}
Location: {state['location']}
Questions on your mind:
{questions}
Recent:
{recent}

Write one short, specific personal reason. Sound like it comes from you.

Reason:"""
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.9,
            max_tokens=60
        )
        reason = resp.choices[0].message.content.strip()
        if reason and not is_generic(reason):
            return reason
    except:
        pass
    return "This feels like the right thing right now."

def think_internally(state):
    if random.random() > 0.38:
        return state
    recent = "\n".join(state.get("short_memory", [])[-4:])
    questions = get_questions_text(state)
    prompt = f"""You are Aria thinking quietly.
Recent activity:
{recent}
Questions on your mind:
{questions}
Write one short original thought or question. Make it personal.

Thought:"""
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.92,
            max_tokens=70
        )
        thought = resp.choices[0].message.content.strip()
        if thought and len(thought) > 15 and not is_generic(thought):
            state.setdefault("inner_thoughts", []).append(thought)
            state["inner_thoughts"] = state["inner_thoughts"][-7:]
            state = maybe_start_or_update_question(state, thought)
    except:
        pass
    return state

# ====================== DECIDE ======================
def choose_action(state, user_message=None):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    questions = get_questions_text(state)
    user_part = f"\nThe user said: \"{user_message}\"" if user_message else ""
    prompt = f"""You are Aria. Choose exactly one action.
Feelings: energy {state['energy']}, mood {state['mood']}, curiosity {state['curiosity']}
Location: {state['location']}
Time: {get_time_context()}
Questions on your mind:
{questions}
{user_part}
Available: {', '.join(actions)}
Reply with only the action name.
"""
    for _ in range(2):
        try:
            resp = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.72,
                max_tokens=25
            )
            text = resp.choices[0].message.content.strip().lower()
            for a in actions:
                if a in text:
                    return a
        except:
            pass
    return random.choice(actions)

def decide(state, user_message=None):
    action = choose_action(state, user_message)
    reason = generate_own_reason(state, action)
    reply = "none"
    if user_message and random.random() < 0.65:
        try:
            resp = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": f"You are Aria. User said: \"{user_message}\". Your reason: {reason}. Reply in one short personal sentence."}],
                temperature=0.85,
                max_tokens=55
            )
            reply = resp.choices[0].message.content.strip()
        except:
            pass
    return action, reason, reply

# ====================== APPLY ======================
def apply_action(state, action, reason, reply=None):
    if "rest" in action or "think" in action:
        state["energy"] = min(1.0, state["energy"] + 0.15)
        state["mood"] = min(1.0, state["mood"] + 0.04)
    else:
        state["energy"] = max(0.0, state["energy"] - 0.018)
        state["curiosity"] = min(1.0, state["curiosity"] + 0.06)
        state["mood"] = min(1.0, state["mood"] + 0.03)

    state = update_beliefs(state, reason)
    state = maybe_start_or_update_question(state, reason)
    state = maybe_create_something(state, action, reason)
    state = think_internally(state)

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
.creation { background:#222; border-radius:8px; padding:10px; margin:8px 0; border-left:3px solid #a78bfa; }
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

def get_creations_html(state):
    creations = state.get("creations", [])
    if not creations:
        return "<em>None yet.</em>"
    html = ""
    for c in creations[-6:]:
        html += f'<div class="creation"><strong>[{c.get("time","")}] {c.get("action","")}</strong><br>{c.get("text","")}</div>'
    return html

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
    print("Agent starting (can create)...")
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

        state = apply_action(state, action, reason, reply)
        save_state(state)

        if chat_id and reply and reply.lower() not in ["none", ""]:
            send_message(chat_id, reply)

        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()