import os
import time
import json
import random
from datetime import datetime
from groq import Groq

# === CONFIG ===
API_KEY = os.getenv("GROQ_API_KEY")  # We will set this later on the server
MODEL = "openai/gpt-oss-20b"
STATE_FILE = "pino_state.json"
CYCLE_SECONDS = 90                  # How often it thinks (90 seconds)

client = Groq(api_key=API_KEY)

# === SIMPLE WORLD ===
LOCATIONS = {
    "house": ["rest", "think", "draw", "look around"],
    "park": ["walk around", "look at cars", "sit on bench", "go to cafe", "go home"],
    "cafe": ["drink something", "people watch", "draw", "go to park", "go home"],
    "shop": ["look at items", "buy snack", "go home"]
}

# === DEFAULT STATE ===
def default_state():
    return {
        "name": "Quincy",
        "location": "house",
        "energy": 0.8,
        "hunger": 0.3,
        "curiosity": 0.6,
        "mood": 0.7,
        "short_memory": [],
        "last_action": "woke up",
        "day": 1
    }

def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return default_state()

def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)

# === NEEDS UPDATE ===
def update_needs(state):
    # Natural decay
    state["energy"] = max(0.0, state["energy"] - 0.03)
    state["hunger"] = min(1.0, state["hunger"] + 0.02)
    state["curiosity"] = max(0.0, state["curiosity"] - 0.015)
    
    # Clamp values
    for key in ["energy", "hunger", "curiosity", "mood"]:
        state[key] = round(max(0.0, min(1.0, state[key])), 2)
    return state

# === BUILD PROMPT ===
def build_prompt(state):
    actions = LOCATIONS.get(state["location"], ["rest"])
    
    memory_text = "\n".join(state["short_memory"][-6:]) if state["short_memory"] else "Nothing recent."
    
    prompt = f"""You are {state['name']}, a humanoid AI living in a small digital world.
You are thoughtful, slightly curious, and developing your own personality over time.
You have your own feelings and decide what to do based on them.

Current status:
- Location: {state['location']}
- Energy: {state['energy']} (0 = exhausted, 1 = full)
- Hunger: {state['hunger']} (0 = full, 1 = very hungry)
- Curiosity: {state['curiosity']}
- Mood: {state['mood']}
- Last action: {state['last_action']}

Recent memory:
{memory_text}

Available actions right now: {', '.join(actions)}

Choose ONE action from the list above.
Reply in this exact format:

ACTION: the action you choose
REASON: one short sentence in your own voice explaining why
"""
    return prompt

# === CALL GROQ ===
def decide(state):
    prompt = build_prompt(state)
    
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.8,
            max_tokens=150
        )
        text = response.choices[0].message.content.strip()
        return text
    except Exception as e:
        return f"ACTION: rest\nREASON: something went wrong ({e})"

# === APPLY ACTION ===
def apply_action(state, decision_text):
    lines = decision_text.split("\n")
    action = "rest"
    reason = "just resting"
    
    for line in lines:
        if line.upper().startswith("ACTION:"):
            action = line.split(":", 1)[1].strip().lower()
        if line.upper().startswith("REASON:"):
            reason = line.split(":", 1)[1].strip()
    
    # Simple effects
    if "rest" in action:
        state["energy"] = min(1.0, state["energy"] + 0.25)
        state["mood"] = min(1.0, state["mood"] + 0.05)
    elif "drink" in action or "snack" in action or "buy" in action:
        state["hunger"] = max(0.0, state["hunger"] - 0.35)
        state["mood"] = min(1.0, state["mood"] + 0.1)
    elif "draw" in action or "think" in action or "look" in action:
        state["curiosity"] = min(1.0, state["curiosity"] + 0.2)
        state["mood"] = min(1.0, state["mood"] + 0.08)
    elif "walk" in action or "go to" in action:
        state["energy"] = max(0.0, state["energy"] - 0.08)
        state["curiosity"] = min(1.0, state["curiosity"] + 0.1)
    
    # Move location if needed
    if "go to park" in action:
        state["location"] = "park"
    elif "go to cafe" in action:
        state["location"] = "cafe"
    elif "go home" in action or "go to nest" in action:
        state["location"] = "house"
    elif "shop" in action:
        state["location"] = "shop"
    
    # Save memory
    timestamp = datetime.now().strftime("%H:%M")
    memory_entry = f"[{timestamp}] {action} — {reason}"
    state["short_memory"].append(memory_entry)
    state["short_memory"] = state["short_memory"][-12:]  # keep last 12
    state["last_action"] = action
    
    return state, action, reason

# === MAIN LOOP ===
def main():
    print("Agent starting...")
    state = load_state()
    
    while True:
        print(f"\n--- Cycle at {datetime.now().strftime('%H:%M:%S')} ---")
        state = update_needs(state)
        
        decision = decide(state)
        print("Decision:\n", decision)
        
        state, action, reason = apply_action(state, decision)
        save_state(state)
        
        print(f"Did: {action}")
        print(f"Reason: {reason}")
        print(f"Location: {state['location']} | Energy: {state['energy']} | Mood: {state['mood']}")
        
        time.sleep(CYCLE_SECONDS)

if __name__ == "__main__":
    main()