import os
import time
import json
import requests
from datetime import datetime
from groq import Groq

# ====================== CONFIG ======================
API_KEY = os.getenv("GROQ_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
MODEL = "qwen/qwen3.8-27b"          # or openai/gpt-oss-20b if this one is problematic
STATE_FILE = "agent_state.json"
CYCLE_SECONDS = 45
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

client = Groq(api_key=API_KEY)
last_update_id = 0

# ====================== WORLD ======================
LOCATIONS = {
    "house": ["rest", "think", "look out the window", "read", "go to the park", "go to the cafe"],
    "park": ["walk around", "sit on a bench", "people watch", "go to the cafe", "go home"],
    "cafe": ["order a drink", "sit quietly", "people watch", "write in notebook", "go to the park", "go home"]
}

# ====================== STATE ======================
def default_state():
    return {
        "name": "Aria",
        "location": "house",
        "energy": 0.85,
        "hunger": 0.25,
        "curiosity": 0.65,
        "mood": 0.7,
        "short_memory": [],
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
            "text": text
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
            print(f"Received message: {text}")
            return text, chat_id
    return None, state.get("chat_id")

# ====================== NEEDS & DECISION ======================
def update_needs(state):
    state["energy"] = max(0.0, state["energy"] - 0.02)
    state["hunger"] = min(1.0, state["hunger"] + 0.015)
    state["curiosity"] = max(0.0, state["curiosity"] - 0.01)
    for k in ["energy", "hunger", "curiosity", "mood"]:
        state[k] = round(max(0.0, min(1.0, state[k])), 2)
    return state

def build_prompt(state, user_message=None):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    memory = "\n".join(state["short_memory"][-8:]) or "No recent memories."

    extra = ""
    if user_message:
        extra = f"\nThe user just said: \"{user_message}\"\nRespond naturally to them and also decide your next action."

    prompt = f"""You are {state['name']}, a humanoid living in a small digital world.
You have feelings and make your own choices.

Current status:
- Location: {state['location']}
- Energy: {state['energy']}
- Hunger: {state['hunger']}
- Curiosity: {state['curiosity']}
- Mood: {state['mood']}
- Last action: {state['last_action']}

Recent memory:
{memory}

Available actions: {', '.join(actions)}
{extra}

Reply in EXACTLY this format:

ACTION: one available action
REASON: one short sentence
REPLY: what you want to say to the user (or "none" if no message)
"""
    return prompt

def decide(state, user_message=None):
    prompt = build_prompt(state, user_message)
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.85,
            max_tokens=200
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"Groq error: {e}")
        return "ACTION: rest\nREASON: I need a moment.\nREPLY: none"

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
    # Simple effects (same as before)
    if "rest" in action or "think" in action:
        state["energy"] = min(1.0, state["energy"] + 0.18)
    elif "drink" in action or "order" in action:
        state["hunger"] = max(0.0, state["hunger"] - 0.25)
        state["mood"] = min(1.0, state["mood"] + 0.07)
    elif any(w in action for w in ["walk", "look", "sit", "people", "read", "write"]):
        state["curiosity"] = min(1.0, state["curiosity"] + 0.12)
        state["energy"] = max(0.0, state["energy"] - 0.04)

    if "park" in action:
        state["location"] = "park"
    elif "cafe" in action:
        state["location"] = "cafe"
    elif "home" in action or "house" in action:
        state["location"] = "house"

    timestamp = datetime.now().strftime("%H:%M")
    state["short_memory"].append(f"[{timestamp}] {action} — {reason}")
    state["short_memory"] = state["short_memory"][-15:]
    state["last_action"] = action
    return state

# ====================== MAIN LOOP ======================
def main():
    print("Humanoid agent starting (with Telegram)...")
    state = load_state()

    while True:
        print(f"\n--- Cycle at {datetime.now().strftime('%H:%M:%S')} ---")
        state = update_needs(state)

        user_msg, chat_id = check_messages(state)
        decision = decide(state, user_msg)
        print("Raw decision:\n", decision)

        action, reason, reply = parse_response(decision)
        state = apply_action(state, action, reason)
        save_state(state)

        print(f"Did: {action} | Reason: {reason}")

        # Reply on Telegram if needed
        if chat_id and reply.lower() not in ["none", "", "n/a"]:
            send_message(chat_id, reply)
            print(f"Replied on Telegram: {reply}")

        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main() 