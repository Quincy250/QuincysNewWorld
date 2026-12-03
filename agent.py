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
CYCLE_SECONDS = 60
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
    state["energy"] = max(0.0, state["energy"] - 0.014)
    state["hunger"] = min(1.0, state["hunger"] + 0.01)
    state["curiosity"] = max(0.0, state["curiosity"] - 0.005)
    if state["mood"] > 0.55:
        state["mood"] = max(0.5, state["mood"] - 0.008)
    elif state["mood"] < 0.45:
        state["mood"] = min(0.5, state["mood"] + 0.008)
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
        return "You are feeling tired and a bit low. Your replies should be quieter, shorter, and more subdued."
    elif energy > 0.8 and mood > 0.75 and curiosity > 0.7:
        return "You are feeling energetic, happy, and excited. Your replies should be lively, warm, and full of enthusiasm."
    elif mood > 0.7:
        return "You are in a good mood. Your replies should feel warm and engaged."
    elif mood < 0.45:
        return "You are feeling a little down. Your replies should be calmer and a bit more reserved."
    else:
        return "You are in a balanced mood. Your replies should feel natural."

# ====================== MEMORY SUMMARIZATION ======================
def summarize_memories(state):
    if len(state.get("short_memory", [])) < 10:
        return state
    old = state["short_memory"][:-6]
    if not old:
        return state
    summary_prompt = f"""Summarize these recent events in 1-2 short sentences, focusing on what Aria did and how she felt:

{chr(10).join(old)}

Summary:"""
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": summary_prompt}],
            temperature=0.5,
            max_tokens=80
        )
        summary = resp.choices[0].message.content.strip()
        existing = state.get("memory_summary", "")
        state["memory_summary"] = (existing + " " + summary).strip()[-500:]
        state["short_memory"] = state["short_memory"][-6:]
        print("Memories summarized.")
    except Exception as e:
        print(f"Summary error: {e}")
    return state

# ====================== SELF-REFLECTION ======================
def self_reflect(state):
    if state.get("cycles", 0) % 12 != 0:
        return state
    reflect_prompt = f"""You are Aria. Reflect briefly on yourself based on recent experiences.

Current interests: {', '.join(state.get('interests', []))}
Recent summary: {state.get('memory_summary', 'None')}
Long-term memories: {'; '.join(state.get('long_memory', [])[-4:])}

In 1 short sentence, note something new about yourself or a slight shift in what you care about. Or say "nothing new" if nothing stands out.

Reflection:"""
    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": reflect_prompt}],
            temperature=0.7,
            max_tokens=60
        )
        reflection = resp.choices[0].message.content.strip()
        if reflection and "nothing new" not in reflection.lower() and len(reflection) > 10:
            if reflection not in state["long_memory"]:
                state["long_memory"].append(reflection)
                state["long_memory"] = state["long_memory"][-8:]
                print(f"Self-reflection: {reflection}")
    except Exception as e:
        print(f"Reflection error: {e}")
    return state

# ====================== PERSONALITY EVOLUTION ======================
def evolve_personality(state, action):
    counts = state.setdefault("interest_counts", {"cars": 0, "engines": 0, "learning": 0, "observing": 0})
    interests = state.setdefault("interests", [])

    if any(w in action for w in ["car", "engine", "garage", "street"]):
        counts["cars"] = counts.get("cars", 0) + 1
        counts["engines"] = counts.get("engines", 0) + 1
    if any(w in action for w in ["read", "research", "browse", "notes", "journal"]):
        counts["learning"] = counts.get("learning", 0) + 1
    if any(w in action for w in ["people", "watch", "look", "observe", "sky"]):
        counts["observing"] = counts.get("observing", 0) + 1

    if counts.get("engines", 0) >= 5 and "how engines work" not in interests:
        interests.append("how engines work")
        if "I've become especially curious about how engines work." not in state["long_memory"]:
            state["long_memory"].append("I've become especially curious about how engines work.")
    if counts.get("cars", 0) >= 6 and "cars" not in interests:
        interests.append("cars")

    state["interests"] = interests[-8:]
    state["long_memory"] = state["long_memory"][-8:]
    return state

# ====================== PROMPT ======================
def build_prompt(state, user_message=None):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    short_mem = "\n".join(state["short_memory"][-6:]) or "Nothing recent."
    long_mem = "\n".join(f"- {m}" for m in state["long_memory"][-4:])
    conv_mem = "\n".join(state.get("conversation_memory", [])[-4:]) or "No recent conversation."
    summary = state.get("memory_summary", "")
    interests = ", ".join(state.get("interests", []))
    hobbies_text = "\n".join(f"- {h['name']} (progress: {h['progress']})" for h in state.get("hobbies", []))
    time_of_day = get_time_context()
    emotional_tone = get_emotional_tone(state)

    user_part = ""
    if user_message:
        user_part = f"\nThe user just messaged you: \"{user_message}\"\nReply according to your current emotional state."

    summary_part = f"\nEarlier events summary: {summary}\n" if summary else ""

    prompt = f"""You are Aria, a curious, passionate, and energetic humanoid living in a small digital world.
You get genuinely excited about ideas and discoveries. Your mood strongly affects how you speak and act.

It is currently {time_of_day}.

Emotional state right now:
{emotional_tone}

Your current interests: {interests}

Your ongoing hobbies:
{hobbies_text}

Current status:
- Location: {state['location']}
- Energy: {state['energy']}
- Hunger: {state['hunger']}
- Curiosity: {state['curiosity']}
- Mood: {state['mood']}
- Last action: {state['last_action']}

Things you remember about yourself:
{long_mem}

Recent events:
{short_mem}
{summary_part}
Recent conversation:
{conv_mem}

Available actions:
{', '.join(actions)}
{user_part}

If your energy or mood is low, prefer quieter actions. If both are high, lean into exploring and learning with enthusiasm.

Reply in EXACTLY this format (no extra text before or after):

ACTION: one of the available actions
REASON: one short natural sentence that matches your current mood
REPLY: what you want to say to the user (or "none")
"""
    return prompt

def decide(state, user_message=None):
    prompt = build_prompt(state, user_message)
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.85,
            max_tokens=180
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"Groq error: {e}")
        return "ACTION: rest\nREASON: I need a quiet moment.\nREPLY: none"

def parse_response(text):
    action = "rest"
    reason = "just taking a moment"
    reply = "none"
    
    lines = text.splitlines()
    for line in lines:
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
    
    if len(action) < 3 or action in ["go to the", "go to", "the"]:
        action = "rest"
        if "just" not in reason.lower():
            reason = "just taking a moment"
    
    return action, reason, reply

def apply_action(state, action, reason, reply=None):
    if any(w in action for w in ["rest", "think", "write", "music", "sketch"]):
        state["energy"] = min(1.0, state["energy"] + 0.2)
        state["mood"] = min(1.0, state["mood"] + 0.06)
    elif any(w in action for w in ["drink", "order"]):
        state["hunger"] = max(0.0, state["hunger"] - 0.28)
        state["mood"] = min(1.0, state["mood"] + 0.1)
    elif any(w in action for w in ["walk", "look", "sit", "people", "read", "browse", "sky", "explore", "chat", "notes", "research", "hobby", "car", "engine", "garage", "street"]):
        state["curiosity"] = min(1.0, state["curiosity"] + 0.15)
        state["energy"] = max(0.0, state["energy"] - 0.03)
        state["mood"] = min(1.0, state["mood"] + 0.07)

    if any(w in action for w in ["research", "engine", "car", "books about cars", "books about engines"]):
        for hobby in state.get("hobbies", []):
            if "car" in hobby["name"].lower() or "engine" in hobby["name"].lower():
                if hobby["progress"] < 10:
                    hobby["progress"] += 2
                break
    elif any(w in action for w in ["read", "write", "journal", "notes", "browse", "hobby"]):
        for hobby in state.get("hobbies", []):
            if hobby["progress"] < 10:
                hobby["progress"] += 1
                break

    state = evolve_personality(state, action)

    if "park" in action:
        state["location"] = "park"
    elif "cafe" in action:
        state["location"] = "cafe"
    elif "library" in action:
        state["location"] = "library"
    elif "town square" in action or "square" in action:
        state["location"] = "town square"
    elif "garden" in action:
        state["location"] = "garden"
    elif "bookstore" in action:
        state["location"] = "bookstore"
    elif "riverside" in action or "river" in action:
        state["location"] = "riverside"
    elif "art gallery" in action or "gallery" in action:
        state["location"] = "art gallery"
    elif "garage" in action:
        state["location"] = "garage"
    elif "car show" in action or "show" in action:
        state["location"] = "car show"
    elif "street" in action:
        state["location"] = "street"
    elif "home" in action or "house" in action:
        state["location"] = "house"

    timestamp = datetime.now().strftime("%H:%M")
    if reason and "just taking a moment" not in reason.lower() and len(action) > 3:
        state["short_memory"].append(f"[{timestamp}] {action} — {reason}")
    else:
        state["short_memory"].append(f"[{timestamp}] {action}")
    state["short_memory"] = state["short_memory"][-12:]

    if reply and reply.lower() not in ["none", "", "n/a"]:
        state.setdefault("conversation_memory", []).append(f"[{timestamp}] Aria: {reply}")
        state["conversation_memory"] = state["conversation_memory"][-6:]

    if any(w in action for w in ["read", "write", "browse", "people", "sky", "explore", "notes", "research", "car", "engine"]) and len(state["long_memory"]) < 8:
        if reason and reason not in state["long_memory"] and len(reason) > 10:
            state["long_memory"].append(reason)

    state["last_action"] = action
    return state

# ====================== STATUS PAGE ======================
HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Aria Status</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #0f0f0f; color: #e0e0e0; padding: 20px; }
        .card { background: #1a1a1a; border-radius: 12px; padding: 16px; margin-bottom: 16px; }
        h1 { margin-top: 0; }
        .bar { height: 8px; background: #333; border-radius: 4px; margin: 6px 0 12px; }
        .fill { height: 100%; border-radius: 4px; }
        .energy { background: #4ade80; }
        .mood { background: #60a5fa; }
        .curiosity { background: #facc15; }
        .hunger { background: #f87171; }
        pre { white-space: pre-wrap; font-size: 14px; }
    </style>
</head>
<body>
    <h1>{{ name }}</h1>
    <div class="card">
        <strong>Location:</strong> {{ location }}<br>
        <strong>Last action:</strong> {{ last_action }}
    </div>
    <div class="card">
        <div>Energy: {{ "%.2f"|format(energy) }}</div>
        <div class="bar"><div class="fill energy" style="width: {{ energy * 100 }}%"></div></div>
        <div>Mood: {{ "%.2f"|format(mood) }}</div>
        <div class="bar"><div class="fill mood" style="width: {{ mood * 100 }}%"></div></div>
        <div>Curiosity: {{ "%.2f"|format(curiosity) }}</div>
        <div class="bar"><div class="fill curiosity" style="width: {{ curiosity * 100 }}%"></div></div>
        <div>Hunger: {{ "%.2f"|format(hunger) }}</div>
        <div class="bar"><div class="fill hunger" style="width: {{ hunger * 100 }}%"></div></div>
    </div>
    <div class="card">
        <strong>Current Interests</strong>
        <pre>{{ interests }}</pre>
    </div>
    <div class="card">
        <strong>Hobbies</strong>
        <pre>{{ hobbies }}</pre>
    </div>
    <div class="card">
        <strong>Recent thoughts</strong>
        <pre>{{ recent }}</pre>
    </div>
    {% if summary %}
    <div class="card">
        <strong>Memory summary</strong>
        <pre>{{ summary }}</pre>
    </div>
    {% endif %}
</body>
</html>
"""

@app.route("/")
def status():
    state = load_state()
    hobbies = "\n".join(f"- {h['name']} ({h['progress']}/10)" for h in state.get("hobbies", []))
    raw_recent = state.get("short_memory", [])[-10:]
    clean_recent = []
    for entry in raw_recent:
        if "just taking a moment" not in entry.lower() and "just resting" not in entry.lower():
            clean_recent.append(entry)
        elif "—" not in entry:
            clean_recent.append(entry)
    recent = "\n".join(clean_recent[-6:]) or "Nothing notable yet."
    interests = "\n".join(f"- {i}" for i in state.get("interests", []))
    return render_template_string(
        HTML_TEMPLATE,
        name=state.get("name", "Aria"),
        location=state.get("location", "unknown"),
        last_action=state.get("last_action", ""),
        energy=state.get("energy", 0),
        mood=state.get("mood", 0),
        curiosity=state.get("curiosity", 0),
        hunger=state.get("hunger", 0),
        hobbies=hobbies,
        recent=recent,
        interests=interests,
        summary=state.get("memory_summary", "")
    )

def run_flask():
    port = int(os.getenv("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)

# ====================== MAIN LOOP ======================
def main():
    print("Humanoid agent starting (self-reflection + memory summary)...")
    threading.Thread(target=run_flask, daemon=True).start()
    state = load_state()

    while True:
        print("\n" + "="*50)
        print(f"Cycle at {datetime.now().strftime('%H:%M:%S')}")
        print("="*50)
        state["cycles"] = state.get("cycles", 0) + 1
        state = update_needs(state)

        # Occasional memory summarization
        if state["cycles"] % 8 == 0:
            state = summarize_memories(state)

        # Occasional self-reflection
        state = self_reflect(state)

        user_msg, chat_id = check_messages(state)
        decision = decide(state, user_msg)

        print("\n--- RAW DECISION ---")
        print(decision)
        print("--- END DECISION ---\n")

        action, reason, reply = parse_response(decision)
        state = apply_action(state, action, reason, reply)
        save_state(state)

        print(f"Action taken : {action}")
        print(f"Reason       : {reason}")
        print(f"Location     : {state['location']}")
        print(f"Mood         : {state['mood']:.2f}")

        if chat_id and reply.lower() not in ["none", "", "n/a"]:
            send_message(chat_id, reply)
            print(f"Telegram reply: {reply}")

        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()