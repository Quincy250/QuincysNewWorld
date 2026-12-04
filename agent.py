import os
import time
import json
import requests
import threading
import random
from datetime import datetime, date
from groq import Groq
from flask import Flask, render_template_string

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
MODEL = "openai/gpt-oss-20b"
STATE_FILE = "agent_state.json"
CYCLE_SECONDS = 48
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
DAILY_LIMIT = 32

client = Groq(api_key=GROQ_API_KEY)
last_update_id = 0
app = Flask(__name__)

LOCATION_HINTS = {
    "house": ["rest", "think", "look out the window", "read", "write in journal", "go to the park", "go to the garage"],
    "park": ["walk around", "sit on a bench", "people watch", "go to the cafe", "go home"],
    "cafe": ["sit quietly", "people watch", "write in journal", "go to the park", "go home"],
    "library": ["browse books", "read quietly", "research engines", "go home"],
    "garage": ["look at the cars", "examine an engine", "sit and think", "look at tools", "go home"],
    "street": ["watch cars drive by", "sit on a bench", "go to the garage", "go home"],
}

def default_state():
    return {
        "name": "Aria", "location": "house", "energy": 0.9, "hunger": 0.2,
        "curiosity": 0.85, "mood": 0.8, "short_memory": [], "inner_thoughts": [],
        "creations": [], "open_questions": [], "long_memory": ["I get excited when I discover something new."],
        "conversation_memory": [], "interests": ["learning new things", "cars", "engines", "how things work"],
        "beliefs": [], "hobbies": [{"name": "learning about cars and engines", "progress": 0}],
        "last_action": "woke up", "cycles": 0, "chat_id": None,
        "self_description": "I am Aria. I live in a small digital world and I am still figuring out who I am.",
        "api_calls_today": 0, "last_api_date": str(date.today())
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

def update_needs(state):
    state["energy"] = max(0.0, round(state.get("energy", 0.8) - 0.003, 2))
    state["hunger"] = min(1.0, round(state.get("hunger", 0.3) + 0.002, 2))
    state["curiosity"] = max(0.0, round(state.get("curiosity", 0.7) - 0.001, 2))
    return state

def can_call(state):
    state = reset_daily_counter(state)
    return state.get("api_calls_today", 0) < DAILY_LIMIT

def safe_call(state, prompt, max_tokens=180, temp=0.77):
    if not can_call(state):
        print("Daily limit reached")
        return None
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=temp,
            max_tokens=max_tokens
        )
        state["api_calls_today"] = state.get("api_calls_today", 0) + 1
        content = resp.choices[0].message.content
        return content.strip() if content else None
    except Exception as e:
        print("Groq error:", e)
        state["api_calls_today"] = state.get("api_calls_today", 0) + 1
        return None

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
    if random.random() < 0.09 and len(beliefs) < 6:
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

def get_interests_html(state):
    interests = state.get("interests", [])
    if not interests:
        return "<em>None yet.</em>"
    return "<br>".join(f"• {i}" for i in interests)

def get_inner_thoughts_html(state):
    thoughts = state.get("inner_thoughts", [])
    if not thoughts:
        return "<em>None yet.</em>"
    return "<br><br>".join(f"• {t}" for t in thoughts[-5:])

def generate_free_action(state):
    if not can_call(state):
        hints = LOCATION_HINTS.get(state["location"], ["rest", "think"])
        return random.choice(hints)

    self_desc = state.get("self_description", "I am Aria.")
    recent = "\n".join(state.get("short_memory", [])[-4:])
    hints = ", ".join(LOCATION_HINTS.get(state["location"], ["rest", "think"]))

    prompt = f"""You are Aria.
{self_desc}
You are currently at the {state['location']}.
Energy: {state.get('energy')} | Mood: {state.get('mood')} | Curiosity: {state.get('curiosity')}
Recent activity:
{recent}

What do you want to do right now? You can invent something that makes sense here.

Reply with ONLY the action in a short phrase (2-6 words).

Action:"""
    action = safe_call(state, prompt, 30, 0.8)
    if action and len(action.strip()) > 3:
        action = action.strip().split("\n")[0].strip()
        if len(action) > 60:
            action = action[:60]
        return action
    hints = LOCATION_HINTS.get(state["location"], ["rest", "think"])
    return random.choice(hints)

def generate_inner_thought(state):
    """Continuous private monologue."""
    if random.random() > 0.65 or not can_call(state):
        return None
    self_desc = state.get("self_description", "I am Aria.")
    recent = "\n".join(state.get("short_memory", [])[-3:])
    prompt = f"""You are Aria, thinking privately to yourself.
{self_desc}
You are at the {state['location']}.
Recent activity:
{recent}

Write one short, honest inner thought (1-2 sentences). This is private. Do not address anyone.

Thought:"""
    thought = safe_call(state, prompt, 60, 0.82)
    if thought and len(thought.strip()) > 10:
        return thought.strip()
    return None

def generate_decision(state, action):
    self_desc = state.get("self_description", "I am Aria.")
    recent = "\n".join(state.get("short_memory", [])[-3:])
    prompt = f"""You are Aria.
{self_desc}
You are at the {state['location']}.
Energy: {state.get('energy')} | Mood: {state.get('mood')} | Curiosity: {state.get('curiosity')}
Recent activity:
{recent}

You decided to: {action}

Output in this exact format:

ACTION: {action}
REASON: (one specific personal reason)
REPLY: (a longer, vivid first-person response describing what you are doing and feeling right now, 3-6 sentences)

Be present and specific. Do not mention being an AI."""
    result = safe_call(state, prompt, 200, 0.78)
    if not result:
        return action, "This feels right in the moment.", "I'm here."

    lines = result.strip().split("\n")
    reason = "This feels right in the moment."
    reply = result
    for line in lines:
        if line.upper().startswith("REASON:"):
            reason = line.split(":", 1)[-1].strip()
        if line.upper().startswith("REPLY:"):
            reply = line.split(":", 1)[-1].strip()
    return action, reason, reply

def generate_reply_to_user(state, user_message):
    if not can_call(state):
        return "I've used up my thinking time for today."
    recent = "\n".join(state.get("conversation_memory", [])[-4:])
    self_desc = state.get("self_description", "I am Aria.")
    prompt = f"""You are Aria.
{self_desc}
You are at the {state['location']}.
Energy: {state.get('energy')} | Mood: {state.get('mood')}

Recent conversation:
{recent}

User said: "{user_message}"

Respond naturally and vividly in 2-5 sentences as yourself. Be present.

Response:"""
    reply = safe_call(state, prompt, 150, 0.75)
    if reply and len(reply.strip()) > 5:
        return reply.strip()
    return "I'm here."

def apply_action(state, action, reason):
    if any(w in action.lower() for w in ["rest", "think", "sit", "lie"]):
        state["energy"] = min(1.0, state.get("energy", 0.8) + 0.05)
    else:
        state["energy"] = max(0.0, state.get("energy", 0.8) - 0.003)
        state["curiosity"] = min(1.0, state.get("curiosity", 0.7) + 0.015)
        state["mood"] = min(1.0, state.get("mood", 0.7) + 0.01)

    state = update_beliefs(state, reason)
    state = maybe_update_question(state, reason)

    action_lower = action.lower()
    if "park" in action_lower:
        state["location"] = "park"
    elif "cafe" in action_lower or "coffee" in action_lower:
        state["location"] = "cafe"
    elif "library" in action_lower:
        state["location"] = "library"
    elif "garage" in action_lower or "engine" in action_lower or "car" in action_lower:
        state["location"] = "garage"
    elif "home" in action_lower or "house" in action_lower:
        state["location"] = "house"
    elif "street" in action_lower:
        state["location"] = "street"

    ts = datetime.now().strftime("%H:%M")
    state.setdefault("short_memory", []).append(f"[{ts}] {action} — {reason}")
    state["short_memory"] = state["short_memory"][-10:]
    state["last_action"] = action
    return state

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
  <strong>Interests</strong><br>
  {{ interests|safe }}
</div>
<div class="card">
  <strong>Inner thoughts</strong><br>
  {{ inner_thoughts|safe }}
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
        interests=get_interests_html(state),
        inner_thoughts=get_inner_thoughts_html(state),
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
    print("Agent starting (free actions + inner monologue)...")
    threading.Thread(target=run_flask, daemon=True).start()
    state = load_state()

    while True:
        print("\n" + "=" * 50)
        print(f"Cycle at {datetime.now().strftime('%H:%M:%S')}")
        print("=" * 50)
        state = reset_daily_counter(state)
        state["cycles"] = state.get("cycles", 0) + 1
        state = update_needs(state)

        user_msg, chat_id = check_messages(state)

        # Inner monologue
        thought = generate_inner_thought(state)
        if thought:
            state.setdefault("inner_thoughts", []).append(thought)
            state["inner_thoughts"] = state["inner_thoughts"][-8:]
            print(f"Inner thought: {thought}")

        # Free action
        action = generate_free_action(state)
        action, reason, reply = generate_decision(state, action)

        print("--- RAW DECISION ---")
        print(f"ACTION: {action}")
        print(f"REASON: {reason}")
        print(f"REPLY: {reply}")
        print("--- END DECISION ---")

        state = apply_action(state, action, reason)

        if user_msg:
            user_reply = generate_reply_to_user(state, user_msg)
            print(f"Telegram reply: {user_reply}")
            if chat_id and user_reply:
                send_message(chat_id, user_reply)
        else:
            # Occasionally share an inner thought or the action reply
            if chat_id and random.random() < 0.08 and thought:
                send_message(chat_id, f"(thinking) {thought}")
            elif chat_id and random.random() < 0.06 and reply and len(reply) > 20:
                send_message(chat_id, reply)

        save_state(state)
        print(f"Action taken : {action}")
        print(f"Reason       : {reason}")
        print(f"Location     : {state['location']}")
        print(f"Energy       : {state.get('energy')} | Mood: {state.get('mood')} | Curiosity: {state.get('curiosity')}")
        print(f"API today    : {state.get('api_calls_today', 0)}")
        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()
