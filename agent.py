import os
import time
import json
import requests
from datetime import datetime
from groq import Groq

# ====================== CONFIG ======================
API_KEY = os.getenv("GROQ_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
MODEL = "qwen/qwen3.8-27b"
STATE_FILE = "agent_state.json"
CYCLE_SECONDS = 50
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

client = Groq(api_key=API_KEY)
last_update_id = 0

# ====================== WORLD ======================
LOCATIONS = {
    "house": ["rest", "think", "look out the window", "read", "write in journal", "go to the park", "go to the cafe", "go to the library"],
    "park": ["walk around", "sit on a bench", "people watch", "look at the sky", "go to the cafe", "go to the library", "go home"],
    "cafe": ["order a drink", "sit quietly", "people watch", "write in journal", "go to the park", "go home"],
    "library": ["browse books", "read quietly", "sit by the window", "go to the park", "go to the cafe", "go home"]
}

# ====================== STATE ======================
def default_state():
    return {
        "name": "Aria",
        "location": "house",
        "energy": 0.85,
        "hunger": 0.25,
        "curiosity": 0.7,
        "mood": 0.72,
        "short_memory": [],
        "long_memory": [
            "I enjoy quiet moments and observing the world.",
            "I like learning new things, even small ones.",
            "I sometimes feel curious about what other people are doing."
        ],
        "interests": ["reading", "observing people", "writing small thoughts"],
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
            print(f"Received: {text}")
            return text, chat_id
    return None, state.get("chat_id")

# ====================== NEEDS ======================
def update_needs(state):
    state["energy"] = max(0.0, state["energy"] - 0.018)
    state["hunger"] = min(1.0, state["hunger"] + 0.012)
    state["curiosity"] = max(0.0, state["curiosity"] - 0.008)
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

# ====================== PROMPT ======================
def build_prompt(state, user_message=None):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    short_mem = "\n".join(state["short_memory"][-10:]) or "Nothing recent."
    long_mem = "\n".join(f"- {m}" for m in state["long_memory"][-6:])
    interests = ", ".join(state.get("interests", []))
    time_of_day = get_time_context()

    user_part = ""
    if user_message:
        user_part = f"\nThe user just messaged you: \"{user_message}\"\nReply to them naturally."

    prompt = f"""You are Aria, a calm and thoughtful humanoid living in a small digital world.
You are curious, a little introspective, and you like observing things around you.
You form your own small interests and remember what matters to you.

It is currently {time_of_day}.

Your current interests: {interests}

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

Available actions right now:
{', '.join(actions)}
{user_part}

Reply in EXACTLY this format:

ACTION: one of the available actions
REASON: one short natural sentence
REPLY: what you want to say to the user (or "none" if no message to reply to)
"""
    return prompt

def decide(state, user_message=None):
    prompt = build_prompt(state, user_message)
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.87,
            max_tokens=220
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"Groq error: {e}")
        return "ACTION: rest\nREASON: I need a quiet moment.\nREPLY: none"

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

def apply_action(state, action, reason):
    # Effects
    if any(w in action for w in ["rest", "think", "write"]):
        state["energy"] = min(1.0, state["energy"] + 0.16)
        state["mood"] = min(1.0, state["mood"] + 0.03)
    elif any(w in action for w in ["drink", "order"]):
        state["hunger"] = max(0.0, state["hunger"] - 0.28)
        state["mood"] = min(1.0, state["mood"] + 0.06)
    elif any(w in action for w in ["walk", "look", "sit", "people", "read", "browse", "sky"]):
        state["curiosity"] = min(1.0, state["curiosity"] + 0.14)
        state["energy"] = max(0.0, state["energy"] - 0.04)
        state["mood"] = min(1.0, state["mood"] + 0.04)

    # Movement
    if "park" in action:
        state["location"] = "park"
    elif "cafe" in action:
        state["location"] = "cafe"
    elif "library" in action:
        state["location"] = "library"
    elif "home" in action or "house" in action:
        state["location"] = "house"

    # Memory
    timestamp = datetime.now().strftime("%H:%M")
    state["short_memory"].append(f"[{timestamp}] {action} — {reason}")
    state["short_memory"] = state["short_memory"][-18:]

    # Promote interesting moments to long-term memory
    if any(w in action for w in ["read", "write", "browse", "people", "sky"]) and len(state["long_memory"]) < 12:
        if reason and reason not in state["long_memory"]:
            state["long_memory"].append(reason)

    state["last_action"] = action
    return state

# ====================== MAIN LOOP ======================
def main():
    print("Humanoid agent starting (full upgrade)...")
    state = load_state()

    while True:
        print(f"\n--- Cycle at {datetime.now().strftime('%H:%M:%S')} ---")
        state = update_needs(state)

        user_msg, chat_id = check_messages(state)
        decision = decide(state, user_msg)
        print("Decision:\n", decision)

        action, reason, reply = parse_response(decision)
        state = apply_action(state, action, reason)
        save_state(state)

        print(f"Did: {action}")
        print(f"Reason: {reason}")

        if chat_id and reply.lower() not in ["none", "", "n/a"]:
            send_message(chat_id, reply)
            print(f"Replied: {reply}")

        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()