import os
import time
import json
from datetime import datetime
from groq import Groq

# ====================== CONFIG ======================
API_KEY = os.getenv("GROQ_API_KEY")
MODEL = "openai/gpt-oss-20b"          # Reliable model on Groq
STATE_FILE = "agent_state.json"
CYCLE_SECONDS = 75                    # How often it thinks (in seconds)

client = Groq(api_key=API_KEY)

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
        "day": 1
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

# ====================== NEEDS ======================
def update_needs(state):
    state["energy"] = max(0.0, state["energy"] - 0.025)
    state["hunger"] = min(1.0, state["hunger"] + 0.018)
    state["curiosity"] = max(0.0, state["curiosity"] - 0.012)

    for key in ["energy", "hunger", "curiosity", "mood"]:
        state[key] = round(max(0.0, min(1.0, state[key])), 2)
    return state

# ====================== PROMPT ======================
def build_prompt(state):
    actions = LOCATIONS.get(state["location"], ["rest", "think"])
    memory_text = "\n".join(state["short_memory"][-8:]) if state["short_memory"] else "No recent memories."

    prompt = f"""You are {state['name']}, a humanoid living in a small digital world.
You are developing your own personality. You feel things and make your own choices.

Current status:
- Location: {state['location']}
- Energy: {state['energy']} (0 = exhausted, 1 = full of energy)
- Hunger: {state['hunger']} (0 = full, 1 = very hungry)
- Curiosity: {state['curiosity']}
- Mood: {state['mood']}
- Last action: {state['last_action']}

Recent memory:
{memory_text}

Available actions right now:
{', '.join(actions)}

Choose exactly ONE action from the list above.
You must reply in this exact format and nothing else:

ACTION: the action
REASON: one short sentence in your own natural voice
"""
    return prompt

# ====================== DECIDE ======================
def decide(state):
    prompt = build_prompt(state)

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.85,
            max_tokens=120
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"API Error: {e}")
        return "ACTION: rest\nREASON: I need a moment to myself."

# ====================== APPLY ACTION ======================
def apply_action(state, decision_text):
    action = "rest"
    reason = "just taking a moment"

    # Simple parsing
    for line in decision_text.splitlines():
        line = line.strip()
        if line.upper().startswith("ACTION:"):
            action = line.split(":", 1)[1].strip().lower()
        elif line.upper().startswith("REASON:"):
            reason = line.split(":", 1)[1].strip()

    # Effects
    if "rest" in action or "think" in action:
        state["energy"] = min(1.0, state["energy"] + 0.22)
        state["mood"] = min(1.0, state["mood"] + 0.04)
    elif "drink" in action or "order" in action:
        state["hunger"] = max(0.0, state["hunger"] - 0.3)
        state["mood"] = min(1.0, state["mood"] + 0.08)
    elif "walk" in action or "look" in action or "people" in action or "sit" in action:
        state["curiosity"] = min(1.0, state["curiosity"] + 0.18)
        state["energy"] = max(0.0, state["energy"] - 0.06)
        state["mood"] = min(1.0, state["mood"] + 0.05)
    elif "read" in action or "write" in action:
        state["curiosity"] = min(1.0, state["curiosity"] + 0.15)
        state["mood"] = min(1.0, state["mood"] + 0.06)

    # Movement
    if "park" in action:
        state["location"] = "park"
    elif "cafe" in action:
        state["location"] = "cafe"
    elif "home" in action or "house" in action:
        state["location"] = "house"

    # Memory
    timestamp = datetime.now().strftime("%H:%M")
    entry = f"[{timestamp}] {action} — {reason}"
    state["short_memory"].append(entry)
    state["short_memory"] = state["short_memory"][-15:]
    state["last_action"] = action

    return state, action, reason

# ====================== MAIN LOOP ======================
def main():
    print("Humanoid agent starting...")
    state = load_state()

    while True:
        print(f"\n--- Cycle at {datetime.now().strftime('%H:%M:%S')} ---")
        state = update_needs(state)

        decision = decide(state)
        print("Decision:")
        print(decision)

        state, action, reason = apply_action(state, decision)
        save_state(state)

        print(f"Did: {action}")
        print(f"Reason: {reason}")
        print(f"Location: {state['location']} | Energy: {state['energy']} | Mood: {state['mood']}")

        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main() 