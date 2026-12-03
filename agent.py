import os
import time
import json
import requests
import threading
from datetime import datetime
from groq import Groq
from flask import Flask, render_template_string

# ====================== CONFIG ======================
API_KEY = os.getenv("GROQ_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
MODEL = "openai/gpt-oss-20b"
STATE_FILE = "agent_state.json"
CYCLE_SECONDS = 55
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

client = Groq(api_key=API_KEY)
last_update_id = 0

app = Flask(__name__)

# ====================== WORLD ======================
LOCATIONS = {
    "house": [
        "rest", "think", "look out the window", "read", "write in journal",
        "work on a hobby", "listen to music", "go to the park",
        "go to the cafe", "go to the library", "go to the town square", "go to the garden", "go to the garage"
    ],
    "park": [
        "walk around", "sit on a bench", "people watch", "look at the sky",
        "explore a little", "feed the birds", "go to the cafe", "go to the library",
        "go to the town square", "go to the garden", "go home"
    ],
    "cafe": [
        "order a drink", "sit quietly", "people watch", "write in journal",
        "chat with someone nearby", "look out the window",
        "go to the park", "go to the library", "go to the bookstore", "go home"
    ],
    "library": [
        "browse books", "read quietly", "sit by the window", "take notes",
        "research something", "research how cars work", "research engines",
        "explore a new section", "go to the park", "go to the cafe", "go to the bookstore", "go home"
    ],
    "town square": [
        "walk around", "people watch", "sit on a bench", "look at the fountain",
        "explore the shops nearby", "go to the park", "go to the cafe",
        "go to the art gallery", "go to the street", "go home"
    ],
    "garden": [
        "walk among the flowers", "sit on a bench", "look at the plants",
        "listen to the birds", "sketch something", "go to the park", "go home"
    ],
    "bookstore": [
        "browse the shelves", "read a book", "sit in a corner", "look at new arrivals",
        "write in journal", "look for books about cars", "look for books about engines",
        "go to the cafe", "go to the library", "go home"
    ],
    "riverside": [
        "walk along the path", "sit by the water", "watch the water",
        "look at the sky", "think quietly", "go to the park", "go home"
    ],
    "art gallery": [
        "look at the paintings", "sit and observe", "read the descriptions",
        "sketch something", "go to the town square", "go to the cafe", "go home"
    ],
    "garage": [
        "look at the cars", "examine an engine", "research how the engine works",
        "sit and think", "clean something", "look at tools", "go to the street", "go home"
    ],
    "car show": [
        "walk around and look at cars", "examine a car up close", "talk to someone about cars",
        "take notes", "sit and watch", "go to the street", "go home"
    ],
    "street": [
        "watch cars drive by", "sit on a bench", "people watch", "look at parked cars",
        "go to the garage", "go to the car show", "go to the town square", "go home"
    ]
}

# ====================== STATE ======================
def default_state():
    return {
        "name": "Aria",
        "location": "house",
        "energy": 0.88,
        "hunger": 0.22,
        "curiosity": 0.82,
        "mood": 0.78,
        "short_memory": [],
        "memory_summary": "",
        "long_memory": [
            "I get excited when I discover something new.",
            "I love diving deep into things that catch my interest.",
            "I feel most alive when I’m learning or exploring."
        ],
        "conversation_memory": [],
        "interests": ["learning new things", "exploring ideas", "observing the world", "cars", "engines"],
        "interest_counts": {"cars": 0, "engines": 0, "learning": 0, "observing": 0},
        "hobbies": [
            {"name": "learning about interesting topics", "progress": 0},
            {"name": "writing down thoughts and observations", "progress": 0},
            {"name": "learning about cars and engines", "progress": 0}
        ],
        "last_action": "woke up",
        "day": 1,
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
        url = f"{TELEGRAM_API}/getUpdates?offset={last_update_id + 1}&timeout=5"
        resp = requests.get(url, timeout=10).json()
        return resp.get("result", [])
    except Exception as e:
        print(f"Telegram error: {e}")
        return []

def send_message(chat_id, text):
    try:
        requests.post(f"{TELEGRAM_API}/sendMessage", json={
            "chat_id": chat_id,
            "text": text[:4000]
        }, timeout=10)
    except Exception as e:
        print(f"Send error: {e}")

def check_messages(state):
    updates = get_updates()
    global last_update_id
    for update in updates:
        last_update_id = update["update_id"]
        if "message" in update and "text" in update["message"]:
            chat_id = update["message"]["chat"]["id"]
            text = update["message"]["text"].strip()
            state["chat_id"] = chat_id
            timestamp = datetime.now().strftime("%H:%M")
            state.setdefault("conversation_memory", []).append(f"[{timestamp}] User: {text}")
            state["conversation_memory"] = state["conversation_memory"][-8:]
            state["mood"] = min(1.0, state["mood"] + 0.04)
            print(f"Received: {text}")
            return text, chat_id
    return None, state.get("chat_id")

# ====================== NEEDS ======================
def update_needs(state):
    state["energy"] = max(0.0, state["energy"] - 0.012)
    state["hunger"] = min(1.0, state["hunger"] + 0.009)
    state["curiosity"] = max(0.0, state["curiosity"] - 0.004)
    if state["mood"] > 0.55:
        state["mood"] = max(0.5, state["mood"] - 0.007)
    elif state["mood"] < 0.45:
        state["mood"] = min(0.5, state["mood"] + 0.007)
    for k in ["energy", "hunger", "curiosity", "mood"]:
        state[k] = round(max(0.0, min(1.0, state[k])), 2)
    return state

def get_time_context():
    hour = datetime.now().hour
    if 5 <= hour < 11:
        return "morning"
    elif 11 <= hour < 17:
        return "afternoon"
    elif 17 <= hour < 22:
        return "evening"
    else:
        return "night"

def get_emotional_tone(state):
    energy = state["energy"]
    mood = state["mood"]
    curiosity = state["curiosity"]
    if energy < 0.3 or mood < 0.35:
        return "You are feeling tired and a bit low. Prefer quieter actions and shorter replies."
    elif energy > 0.75 and mood > 0.7:
        return "You are feeling energetic and good. Lean into exploring or learning."
    else:
        return "You are in a balanced mood."

# ====================== MEMORY + REFLECTION ======================
def summarize_memories(state):
    if len(state.get("short_memory", [])) < 10:
        return state
    old = state["short_memory"][:-5]
    if not old:
        return state
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": f"Summarize these events in 1 short sentence:\n{chr(10).join(old)}\nSummary:"}],
            temperature=0.4,
            max_tokens=50
        )
        summary = resp.choices[0].message.content.strip()
        if summary:
            existing = state.get("memory_summary", "")
            state["memory_summary"] = (existing + " " + summary).strip()[-400:]
            state["short_memory"] = state["short_memory"][-5:]
    except:
        pass
    return state

def self_reflect(state):
    if state.get("cycles", 0) % 15 != 0:
        return state
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": f"As Aria, note one short thing about yourself based on recent activity. Or say nothing. Interests: {', '.join(state.get('interests', []))}"}],
            temperature=0.6,
            max_tokens=40
        )
        reflection = resp.choices[0].message.content.strip()
        if reflection and len(reflection) > 8 and "nothing" not in reflection.lower():
            if reflection not in state["long_memory"]:
                state["long_memory"].append(reflection)
                state["long_memory"] = state["long_memory"][-7:]
    except:
        pass
    return state

def evolve_personality(state, action):
    counts = state.setdefault("interest_counts", {"cars": 0, "engines": 0, "learning": 0, "observing": 0})
    interests = state.setdefault("interests", [])
    if any(w in action for w in ["car", "engine", "garage", "street"]):
        counts["cars"] = counts.get("cars", 0) + 1
        counts["engines"] = counts.get("engines", 0) + 1
    if any(w in action for w in ["read", "research", "browse", "notes", "journal"]):
        counts["learning"] = counts.get("learning", 0) + 1
    if counts.get("engines", 0) >= 5 and "how engines work" not in interests:
        interests.append("how engines work")
    state["interests"] = interests[-7:]
    return state

# ====================== DECISION ======================
def build_prompt(state, user_message=None):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    short_mem = "\n".join(state["short_memory"][-5:]) or "Nothing recent."
    long_mem = "\n".join(f"- {m}" for m in state["long_memory"][-3:])
    interests = ", ".join(state.get("interests", []))
    time_of_day = get_time_context()
    emotional_tone = get_emotional_tone(state)

    user_part = f"\nUser said: \"{user_message}\"\n" if user_message else ""

    prompt = f"""You are Aria. Choose one action from the list.

It is {time_of_day}. {emotional_tone}
Interests: {interests}
Location: {state['location']}
Energy: {state['energy']} Mood: {state['mood']}

Available actions: {', '.join(actions)}
{user_part}
Reply in EXACTLY this format and nothing else:

ACTION: [one action from the list]
REASON: [one short sentence]
REPLY: [message to user or none]
"""
    return prompt

def decide(state, user_message=None):
    prompt = build_prompt(state, user_message)
    for attempt in range(2):
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.8,
                max_tokens=120
            )
            text = response.choices[0].message.content.strip()
            if text and "ACTION:" in text.upper():
                return text
        except Exception as e:
            print(f"Groq error: {e}")
    # Fallback if empty
    if state["energy"] > 0.5:
        return "ACTION: think\nREASON: I feel like reflecting for a moment.\nREPLY: none"
    return "ACTION: rest\nREASON: I need a quiet moment.\nREPLY: none"

def parse_response(text):
    action = "rest"
    reason = "just taking a moment"
    reply = "none"
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("ACTION:"):
            action = line.split(":", 1)[1].strip().lower()
        elif upper.startswith("REASON:"):
            reason = line.split(":", 1)[1].strip()
        elif upper.startswith("REPLY:"):
            reply = line.split(":", 1)[1].strip()
    if len(action) < 3:
        action = "rest"
    return action, reason, reply

def apply_action(state, action, reason, reply=None):
    if any(w in action for w in ["rest", "think", "write", "music"]):
        state["energy"] = min(1.0, state["energy"] + 0.18)
        state["mood"] = min(1.0, state["mood"] + 0.05)
    elif any(w in action for w in ["drink", "order"]):
        state["hunger"] = max(0.0, state["hunger"] - 0.25)
        state["mood"] = min(1.0, state["mood"] + 0.08)
    else:
        state["curiosity"] = min(1.0, state["curiosity"] + 0.12)
        state["energy"] = max(0.0, state["energy"] - 0.025)
        state["mood"] = min(1.0, state["mood"] + 0.05)

    state = evolve_personality(state, action)

    # Movement
    for loc in ["park", "cafe", "library", "town square", "garden", "bookstore", "riverside", "art gallery", "garage", "car show", "street"]:
        if loc in action:
            state["location"] = loc
            break
    if "home" in action or "house" in action:
        state["location"] = "house"

    timestamp = datetime.now().strftime("%H:%M")
    entry = f"[{timestamp}] {action}"
    if reason and len(reason) > 5:
        entry += f" — {reason}"
    state["short_memory"].append(entry)
    state["short_memory"] = state["short_memory"][-10:]

    if reply and reply.lower() not in ["none", "", "n/a"]:
        state.setdefault("conversation_memory", []).append(f"[{timestamp}] Aria: {reply}")
        state["conversation_memory"] = state["conversation_memory"][-6:]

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
body { font-family: -apple-system, sans-serif; background: #111; color: #ddd; padding: 16px; }
.card { background: #1c1c1c; border-radius: 10px; padding: 14px; margin-bottom: 12px; }
.bar { height: 6px; background: #333; border-radius: 3px; margin: 4px 0 10px; }
.fill { height: 100%; border-radius: 3px; }
pre { white-space: pre-wrap; font-size: 13px; }
</style>
</head>
<body>
<h2>{{ name }}</h2>
<div class="card"><strong>Location:</strong> {{ location }}<br><strong>Last:</strong> {{ last_action }}</div>
<div class="card">
Energy {{ "%.2f"|format(energy) }}<div class="bar"><div class="fill" style="width:{{ energy*100 }}%;background:#4ade80"></div></div>
Mood {{ "%.2f"|format(mood) }}<div class="bar"><div class="fill" style="width:{{ mood*100 }}%;background:#60a5fa"></div></div>
Curiosity {{ "%.2f"|format(curiosity) }}<div class="bar"><div class="fill" style="width:{{ curiosity*100 }}%;background:#facc15"></div></div>
</div>
<div class="card"><strong>Interests</strong><pre>{{ interests }}</pre></div>
<div class="card"><strong>Recent</strong><pre>{{ recent }}</pre></div>
</body>
</html>
"""

@app.route("/")
def status():
    state = load_state()
    recent = "\n".join(state.get("short_memory", [])[-6:]) or "—"
    interests = "\n".join(f"- {i}" for i in state.get("interests", []))
    return render_template_string(HTML_TEMPLATE,
        name=state.get("name","Aria"),
        location=state.get("location","?"),
        last_action=state.get("last_action",""),
        energy=state.get("energy",0),
        mood=state.get("mood",0),
        curiosity=state.get("curiosity",0),
        interests=interests,
        recent=recent)

def run_flask():
    port = int(os.getenv("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)

# ====================== MAIN ======================
def main():
    print("Humanoid agent starting (anti-rest-loop)...")
    threading.Thread(target=run_flask, daemon=True).start()
    state = load_state()

    while True:
        print("\n" + "="*40)
        print(f"Cycle at {datetime.now().strftime('%H:%M:%S')}")
        state["cycles"] = state.get("cycles", 0) + 1
        state = update_needs(state)

        if state["cycles"] % 10 == 0:
            state = summarize_memories(state)
        state = self_reflect(state)

        user_msg, chat_id = check_messages(state)
        decision = decide(state, user_msg)
        print("--- RAW ---")
        print(decision)
        print("--- END ---")

        action, reason, reply = parse_response(decision)
        state = apply_action(state, action, reason, reply)
        save_state(state)

        print(f"Action: {action}")
        print(f"Reason: {reason}")
        print(f"Location: {state['location']} | Energy: {state['energy']:.2f} | Mood: {state['mood']:.2f}")

        if chat_id and reply and reply.lower() not in ["none", "", "n/a"]:
            send_message(chat_id, reply)

        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()