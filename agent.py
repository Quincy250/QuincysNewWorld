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
CYCLE_SECONDS = 45
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

client = Groq(api_key=API_KEY)
last_update_id = 0

# ====================== WORLD ======================
LOCATIONS = {
    "house": [
        "rest", "think", "look out the window", "read", "write in journal",
        "work on a hobby", "listen to music", "go to the park", "go to the cafe",
        "go to the library", "go to the town square", "go to the garden", "go to the garage"
    ],
    "park": [
        "walk around", "sit on a bench", "people watch", "look at the sky",
        "explore a little", "feed the birds", "go to the cafe", "go to the library",
        "go to the town square", "go to the garden", "go home"
    ],
    "cafe": [
        "order a drink", "sit quietly", "people watch", "write in journal",
        "chat with someone nearby", "look out the window", "go to the park",
        "go to the library", "go to the bookstore", "go home"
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