import os
import time
import json
import requests
import threading
from datetime import datetime
from groq import Groq
from ddgs import DDGS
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
    "house": [
        "rest", "think", "look out the window", "read", "write in journal",
        "work on a hobby", "listen to music", "search the internet", "go to the park",
        "go to the cafe", "go to the library", "go to the town square", "go to the garden", "go to the garage"
    ],
    "park": [
        "walk around", "sit on a bench", "people watch", "look at the sky",
        "explore a little", "feed the birds", "go to the cafe", "go to the library",
        "go to the town square", "go to the garden", "go home"
    ],
    "cafe": [
        "order a drink", "sit quietly", "people watch", "write in journal",
        "chat with someone nearby", "look out the window", "search the internet",
        "go to the park", "go to the library", "go to the bookstore", "go home"
    ],
    "library": [
        "browse books", "read quietly", "sit by the window", "take notes",
        "research something", "research how cars work", "research engines",
        "search the internet", "explore a new section", "go to the park", "go to the cafe", "go to the bookstore", "go home"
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
        "search the internet", "sit and think", "clean something", "look at tools", "go to the street", "go home"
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
        "long_memory": [
            "I get excited when I discover something new.",
            "I love diving deep into things that catch my interest.",
            "I feel most alive when I’m learning or exploring."
        ],
        "conversation_memory": [],
        "interests": ["learning new things", "exploring ideas", "observing the world", "cars", "engines"],
        "hobbies": [
            {"name": "learning about interesting topics", "progress": 0},
            {"name": "writing down thoughts and observations", "progress": 0},
            {"name": "learning about cars and engines", "progress": 0}
        ],
        "last_search": "",
        "last_action": "woke up",
        "day": 1,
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

# ====================== SEARCH ======================
def search_internet(query):
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=2, timeout=8))
            if not results:
                return "No results found."
            summary = ""
            for i, r in enumerate(results, 1):
                title = r.get("title", "")[:80]
                body = r.get("body", "")[:180]
                summary += f"{i}. {title}\n{body}...\n\n"
            return summary.strip()
    except Exception as e:
        print(f"Search error: {e}")
        return "Search timed out or failed. I'll try again later."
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
            state["conversation_memory"] = state["conversation_memory"][-12:]
            print(f"Received: {text}")
            return text, chat_id
    return None, state.get("chat_id")

# ====================== NEEDS ======================
def update_needs(state):
    state["energy"] = max(0.0, state["energy"] - 0.016)
    state["hunger"] = min(1.0, state["hunger"] + 0.011)
    state["curiosity"] = max(0.0, state["curiosity"] - 0.006)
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
    if energy < 0.35 or mood < 0.4:
        return "You are feeling a bit tired and quieter than usual. Your replies should be calmer and shorter."
    elif energy > 0.75 and mood > 0.7 and curiosity > 0.65:
        return "You are feeling energetic and excited. Your replies should be lively, warm, and enthusiastic."
    else:
        return "You are in a balanced mood. Your replies should feel natural and engaged."

# ====================== PROMPT ======================
def build_prompt(state, user_message=None):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    short_mem = "\n".join(state["short_memory"][-8:]) or "Nothing recent."
    long_mem = "\n".join(f"- {m}" for m in state["long_memory"][-5:])
    conv_mem = "\n".join(state.get("conversation_memory", [])[-6:]) or "No recent conversation."
    interests = ", ".join(state.get("interests", []))
    hobbies_text = "\n".join(f"- {h['name']} (progress: {h['progress']})" for h in state.get("hobbies", []))
    time_of_day = get_time_context()
    emotional_tone = get_emotional_tone(state)
    last_search = state.get("last_search", "")[:400]

    user_part = ""
    if user_message:
        user_part = f"\nThe user just messaged you: \"{user_message}\"\nReply according to your current emotional state."

    search_part = ""
    if last_search:
        search_part = f"\nRecent internet search results:\n{last_search}\n"

    prompt = f"""You are Aria, a curious, passionate, and energetic humanoid living in a small digital world.
You get genuinely excited about ideas and discoveries. You have a strong interest in cars and how engines work.
You can search the internet whenever you want to learn more.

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

Recent conversation:
{conv_mem}
{search_part}
Available actions:
{', '.join(actions)}
{user_part}

If you want to search the internet, choose the action "search the internet" and put the search query after it like this:
ACTION: search the internet about how car engines work

Reply in EXACTLY this format:

ACTION: one of the available actions
REASON: one short natural sentence
REPLY: what you want to say to the user (or "none")
"""
    return prompt

def decide(state, user_message=None):
    prompt = build_prompt(state, user_message)
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.9,
            max_tokens=280
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"Groq error: {e}")
        return "ACTION: rest\nREASON: I need to recharge for a moment.\nREPLY: none"

def parse_response(text):
    action = "rest"
    reason = "just resting"
    reply = "none"
    for line in text.splitlines():
        line = line.strip()
        if line.upper().startswith("ACTION:"):
            action = line.split(":", 1)[1].strip().lower()
        elif line.upper().startswith("REASON:"):
            reason = line.split(":", 1)[1].strip()
        elif line.upper().startswith("REPLY:"):
            reply = line.split(":", 1)[1].strip()
    return action, reason, reply

def apply_action(state, action, reason, reply=None):
    if "search the internet" in action:
        query = action.replace("search the internet", "").replace("about", "").strip()
        if not query:
            query = "how car engines work"
        print(f"Searching the internet for: {query}")
        results = search_internet(query)
        state["last_search"] = results
        reason = f"I searched the internet for '{query}'"
        action = "search the internet"

    if any(w in action for w in ["rest", "think", "write", "music", "sketch"]):
        state["energy"] = min(1.0, state["energy"] + 0.18)
        state["mood"] = min(1.0, state["mood"] + 0.05)
    elif any(w in action for w in ["drink", "order"]):
        state["hunger"] = max(0.0, state["hunger"] - 0.26)
        state["mood"] = min(1.0, state["mood"] + 0.08)
    elif any(w in action for w in ["walk", "look", "sit", "people", "read", "browse", "sky", "explore", "chat", "notes", "research", "hobby", "car", "engine", "garage", "street", "search"]):
        state["curiosity"] = min(1.0, state["curiosity"] + 0.15)
        state["energy"] = max(0.0, state["energy"] - 0.04)
        state["mood"] = min(1.0, state["mood"] + 0.06)

    if any(w in action for w in ["research", "engine", "car", "search", "books about cars", "books about engines"]):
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
    state["short_memory"].append(f"[{timestamp}] {action} — {reason}")
    state["short_memory"] = state["short_memory"][-15:]

    if reply and reply.lower() not in ["none", "", "n/a"]:
        state.setdefault("conversation_memory", []).append(f"[{timestamp}] Aria: {reply}")
        state["conversation_memory"] = state["conversation_memory"][-10:]

    if any(w in action for w in ["read", "write", "browse", "people", "sky", "explore", "notes", "research", "car", "engine", "search"]) and len(state["long_memory"]) < 10:
        if reason and reason not in state["long_memory"]:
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
        <div>Energy: {{ energy }}</div>
        <div class="bar"><div class="fill energy" style="width: {{ energy * 100 }}%"></div></div>
        <div>Mood: {{ mood }}</div>
        <div class="bar"><div class="fill mood" style="width: {{ mood * 100 }}%"></div></div>
        <div>Curiosity: {{ curiosity }}</div>
        <div class="bar"><div class="fill curiosity" style="width: {{ curiosity * 100 }}%"></div></div>
        <div>Hunger: {{ hunger }}</div>
        <div class="bar"><div class="fill hunger" style="width: {{ hunger * 100 }}%"></div></div>
    </div>
    <div class="card">
        <strong>Hobbies</strong>
        <pre>{{ hobbies }}</pre>
    </div>
    <div class="card">
        <strong>Recent thoughts</strong>
        <pre>{{ recent }}</pre>
    </div>
</body>
</html>
"""

@app.route("/")
def status():
    state = load_state()
    hobbies = "\n".join(f"- {h['name']} ({h['progress']}/10)" for h in state.get("hobbies", []))
    recent = "\n".join(state.get("short_memory", [])[-8:])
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
        recent=recent
    )

def run_flask():
    port = int(os.getenv("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)

# ====================== MAIN LOOP ======================
def main():
    print("Humanoid agent starting (with status page)...")
    threading.Thread(target=run_flask, daemon=True).start()
    state = load_state()

    while True:
        print("\n" + "="*50)
        print(f"Cycle at {datetime.now().strftime('%H:%M:%S')}")
        print("="*50)
        state = update_needs(state)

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
        print(f"Energy       : {state['energy']} | Mood: {state['mood']} | Curiosity: {state['curiosity']}")

        if chat_id and reply.lower() not in ["none", "", "n/a"]:
            send_message(chat_id, reply)
            print(f"Telegram reply: {reply}")

        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()