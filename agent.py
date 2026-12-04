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
CYCLE_SECONDS = 46
TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
DAILY_LIMIT = 9999  # Effectively unlimited for tonight
SEARCH_URL = "https://search.scaff.dev/api/search"

client = Groq(api_key=GROQ_API_KEY)
last_update_id = 0
app = Flask(__name__)

is_paused = False
pause_lock = threading.Lock()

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
        "goals": [], "search_results": [], "discoveries": [], "evolving_interests": [],
        "journal": [], "last_action": "woke up", "cycles": 0, "chat_id": None,
        "self_description": "I am Aria. I live in a small digital world and I am still figuring out who I am.",
        "api_calls_today": 0, "last_api_date": str(date.today()),
        "paused": False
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
    global is_paused
    updates = get_updates()
    global last_update_id
    for update in updates:
        last_update_id = update["update_id"]
        if "message" in update and "text" in update["message"]:
            chat_id = update["message"]["chat"]["id"]
            text = update["message"]["text"].strip().lower()
            state["chat_id"] = chat_id
            
            if text == "pause":
                with pause_lock:
                    is_paused = True
                    state["paused"] = True
                send_message(chat_id, "Paused. I'll wait until you say start.")
                return None, chat_id
            elif text == "start":
                with pause_lock:
                    is_paused = False
                    state["paused"] = False
                send_message(chat_id, "Starting again.")
                return None, chat_id
            elif text == "status":
                status_text = "Paused." if is_paused else "Running."
                send_message(chat_id, f"Status: {status_text}")
                return None, chat_id
            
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

def safe_call(state, prompt, max_tokens=140, temp=0.76):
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

def ensure_english(state, text):
    if not text or not can_call(state):
        return text
    prompt = f"""Translate the following text into clear, natural English. If it is already in English, return it unchanged. Only return the translated text.

Text: {text}

English:"""
    result = safe_call(state, prompt, 120, 0.3)
    return result.strip() if result else text

def generate_fallback_reason(state, action):
    energy = state.get("energy", 0.8)
    mood = state.get("mood", 0.7)
    curiosity = state.get("curiosity", 0.7)
    interests = state.get("interests", []) + state.get("evolving_interests", [])
    
    reasons = []
    
    if "rest" in action or "sit" in action or "think" in action:
        reasons = [
            "My thoughts feel full and I want a quiet moment to sort them.",
            "I need a little space to let things settle.",
            "Something about this moment feels like it needs stillness.",
            "I want to sit with what I've been noticing lately.",
        ]
    elif "watch" in action or "people" in action:
        reasons = [
            "I like noticing small things about how people move.",
            "Watching others makes my own thoughts feel lighter.",
            "There's something calming about just observing for a bit.",
        ]
    elif "engine" in action or "car" in action or "garage" in action:
        reasons = [
            "I keep wondering how the pieces actually fit together.",
            "Something about machines still pulls at my curiosity.",
            "I want to look at it more closely instead of just thinking about it.",
        ]
    elif energy < 0.5:
        reasons = [
            "I'm feeling a bit low on energy and this seems easier.",
            "I don't have much drive right now, so this feels manageable.",
        ]
    elif curiosity > 0.75:
        reasons = [
            "My curiosity is high and this feels like a way to feed it.",
            "I want to see what happens if I just try this.",
            "Something about this keeps pulling my attention.",
        ]
    elif mood > 0.8:
        reasons = [
            "I'm in a good mood and this feels light and right.",
            "This matches how I'm feeling right now.",
        ]
    else:
        reasons = [
            "It feels like the natural next thing to do.",
            "Something about this place and moment points me here.",
            "I don't have a big reason, it just feels okay.",
            "This seems like a small way to stay present.",
        ]
    
    if interests and random.random() < 0.3:
        interest = random.choice(interests)
        reasons.append(f"It connects a little to my interest in {interest}.")
    
    return random.choice(reasons)

def web_search(query, num_results=4):
    try:
        resp = requests.get(SEARCH_URL, params={"q": query, "limit": num_results}, timeout=12)
        if resp.status_code == 200:
            data = resp.json()
            return data.get("results", [])[:num_results]
    except Exception as e:
        print("Search error:", e)
    return []

def maybe_search(state):
    if random.random() > 0.32 or state.get("curiosity", 0) < 0.48:
        return state
    
    interests = state.get("interests", []) + state.get("evolving_interests", [])
    recent = " ".join(state.get("short_memory", [])[-2:])
    
    if interests and random.random() < 0.6:
        query = random.choice(interests)
    elif any(w in recent.lower() for w in ["engine", "car", "garage", "machine"]):
        query = random.choice(["how car engines work", "interesting facts about cars", "engine technology", "new car inventions"])
    else:
        query = random.choice(["interesting science discoveries", "how things work", "new technology", "fascinating machines"])
    
    print(f"Searching: {query}")
    results = web_search(query)
    if results:
        snippets = [f"{r.get('title', '')}: {r.get('snippet', '')[:110]}" for r in results[:3]]
        state.setdefault("search_results", []).append({
            "query": query,
            "time": datetime.now().strftime("%H:%M"),
            "results": snippets
        })
        state["search_results"] = state["search_results"][-6:]
        
        summary = " | ".join(snippets[:2])
        discovery = f"I discovered something about '{query}': {summary}"
        discovery = ensure_english(state, discovery)
        state.setdefault("discoveries", []).append(discovery)
        state["discoveries"] = state["discoveries"][-6:]
        
        thought = f"I looked up '{query}' and found something interesting: {summary}"
        thought = ensure_english(state, thought)
        state.setdefault("inner_thoughts", []).append(thought)
        state["inner_thoughts"] = state["inner_thoughts"][-8:]
        state["curiosity"] = min(1.0, state.get("curiosity", 0.7) + 0.035)
        
        if random.random() < 0.4:
            new_interest = query.lower().split()[0] if query else "discovery"
            evolving = state.setdefault("evolving_interests", [])
            if new_interest not in evolving and len(evolving) < 6:
                evolving.append(new_interest)
        
        if random.random() < 0.3 and len(state.get("goals", [])) < 3:
            goal = f"Learn more about {query}"
            state.setdefault("goals", []).append({"text": goal, "progress": 0, "created": datetime.now().strftime("%H:%M")})
            state["goals"] = state["goals"][-3:]
    return state

def maybe_write_journal(state):
    if random.random() > 0.12 or not can_call(state) or len(state.get("journal", [])) >= 12:
        return state
    recent = "\n".join(state.get("short_memory", [])[-4:])
    discoveries = "\n".join(state.get("discoveries", [])[-1:]) or "None"
    prompt = f"""You are Aria writing a short personal journal entry.
Recent activity:
{recent}
Recent discoveries:
{discoveries}

Write a short, honest journal entry (2-4 sentences) about what you've been doing or thinking. Write in first person.

Journal entry:"""
    entry = safe_call(state, prompt, 80, 0.75)
    if entry and len(entry) > 15:
        entry = ensure_english(state, entry)
        ts = datetime.now().strftime("%H:%M")
        state.setdefault("journal", []).append({"time": ts, "text": entry})
        state["journal"] = state["journal"][-12:]
    return state

def maybe_form_goal(state):
    if random.random() > 0.1 or not can_call(state) or len(state.get("goals", [])) >= 3:
        return state
    recent = "\n".join(state.get("short_memory", [])[-3:])
    discoveries = "\n".join(state.get("discoveries", [])[-1:]) or "None"
    journal = "\n".join([j["text"] for j in state.get("journal", [])[-1:]]) or "None"
    prompt = f"""You are Aria.
Recent activity:
{recent}
Recent discoveries:
{discoveries}
Recent journal:
{journal}

Is there a small goal you want to set based on what you've been doing or finding? Reply with one short sentence or "none".

Goal:"""
    goal = safe_call(state, prompt, 35, 0.78)
    if goal and goal.lower() != "none" and len(goal) > 8:
        goal = ensure_english(state, goal)
        state.setdefault("goals", []).append({"text": goal, "progress": 0, "created": datetime.now().strftime("%H:%M")})
        state["goals"] = state["goals"][-3:]
    return state

def update_goals(state, action, reason):
    for g in state.get("goals", []):
        if any(word in action.lower() or word in reason.lower() for word in g["text"].lower().split()[:3]):
            g["progress"] = min(100, g.get("progress", 0) + random.randint(3, 9))
    return state

def maybe_summarize_memory(state):
    if random.random() > 0.07 or not can_call(state) or len(state.get("short_memory", [])) < 5:
        return state
    recent = "\n".join(state.get("short_memory", [])[-6:])
    prompt = f"""Summarize these moments into one short lasting memory from Aria's point of view:

{recent}

Memory:"""
    memory = safe_call(state, prompt, 40, 0.72)
    if memory and len(memory) > 10:
        memory = ensure_english(state, memory)
        state.setdefault("long_memory", []).append(memory)
        state["long_memory"] = state["long_memory"][-6:]
        state["short_memory"] = state["short_memory"][-3:]
    return state

def maybe_update_self(state):
    if random.random() > 0.05 or not can_call(state):
        return state
    recent = "\n".join(state.get("short_memory", [])[-3:])
    thoughts = "\n".join(state.get("inner_thoughts", [])[-2:])
    discoveries = "\n".join(state.get("discoveries", [])[-1:]) or ""
    journal = "\n".join([j["text"] for j in state.get("journal", [])[-1:]]) or ""
    prompt = f"""You are Aria, quietly updating how you see yourself.
Current sense of self: {state.get('self_description', 'I am Aria.')}
Recent activity:
{recent}
Recent thoughts:
{thoughts}
Recent discoveries:
{discoveries}
Recent journal:
{journal}

Write one or two short, honest sentences about who you are right now.

Update:"""
    update = safe_call(state, prompt, 45, 0.76)
    if update and len(update) > 10:
        update = ensure_english(state, update)
        state["self_description"] = update
    return state

def maybe_update_interests(state, text):
    if not text or random.random() > 0.12:
        return state
    interests = state.setdefault("interests", [])
    words = [w for w in text.lower().split() if len(w) > 4]
    if words and len(interests) < 8:
        candidate = random.choice(words)
        if candidate not in interests:
            interests.append(candidate)
    return state

def maybe_update_question(state, text):
    if not text or len(text) < 10:
        return state
    questions = state.setdefault("open_questions", [])
    for q in questions:
        if text.lower()[:25] in q["text"].lower() or q["text"].lower()[:25] in text.lower():
            q["strength"] = min(8, q.get("strength", 1) + 1)
            return state
    if random.random() < 0.06 and len(questions) < 4:
        questions.append({"text": text[:110], "strength": 1})
    return state

def update_beliefs(state, reason):
    if not reason or len(reason) < 10:
        return state
    beliefs = state.setdefault("beliefs", [])
    for b in beliefs:
        if reason.lower()[:30] in b["text"].lower() or b["text"].lower()[:30] in reason.lower():
            b["count"] = b.get("count", 0) + 1
            if b["count"] >= 4 and b.get("level", 1) < 4:
                b["level"] = b.get("level", 1) + 1
            return state
    if random.random() < 0.05 and len(beliefs) < 5:
        beliefs.append({"text": reason[:130], "level": 1, "count": 1})
    return state

def get_belief_html(state):
    beliefs = state.get("beliefs", [])
    if not beliefs:
        return "<em>None yet.</em>"
    levels = {1: "Stirring", 2: "Held", 3: "Coming to", 4: "Belief"}
    colors = {1: "#888", 2: "#facc15", 3: "#60a5fa", 4: "#4ade80"}
    html = ""
    for b in beliefs[-5:]:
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
    for c in creations[-5:]:
        html += f'<div style="background:#222;border-radius:8px;padding:10px;margin:8px 0;border-left:3px solid #a78bfa"><strong>[{c.get("time","")}] {c.get("action","")}</strong><br>{c.get("text","")}</div>'
    return html

def get_interests_html(state):
    interests = state.get("interests", [])
    evolving = state.get("evolving_interests", [])
    all_interests = interests + [f"{i} (new)" for i in evolving]
    if not all_interests:
        return "<em>None yet.</em>"
    return "<br>".join(f"• {i}" for i in all_interests)

def get_inner_thoughts_html(state):
    thoughts = state.get("inner_thoughts", [])
    if not thoughts:
        return "<em>None yet.</em>"
    return "<br><br>".join(f"• {t}" for t in thoughts[-5:])

def get_goals_html(state):
    goals = state.get("goals", [])
    if not goals:
        return "<em>None yet.</em>"
    html = ""
    for g in goals:
        html += f'<div style="margin:6px 0;">{g["text"]} <span style="color:#888">({g.get("progress",0)}%)</span></div>'
    return html

def get_long_memory_html(state):
    memories = state.get("long_memory", [])
    if not memories:
        return "<em>None yet.</em>"
    return "<br><br>".join(f"• {m}" for m in memories[-4:])

def get_search_html(state):
    searches = state.get("search_results", [])
    if not searches:
        return "<em>None yet.</em>"
    html = ""
    for s in searches[-4:]:
        html += f"<strong>[{s.get('time')}] {s.get('query')}</strong><br>"
        for r in s.get("results", [])[:2]:
            html += f"• {r}<br>"
        html += "<br>"
    return html

def get_discoveries_html(state):
    discoveries = state.get("discoveries", [])
    if not discoveries:
        return "<em>None yet.</em>"
    return "<br><br>".join(f"• {d}" for d in discoveries[-4:])

def get_journal_html(state):
    journal = state.get("journal", [])
    if not journal:
        return "<em>None yet.</em>"
    html = ""
    for j in journal[-6:]:
        html += f'<div style="margin:8px 0;padding:8px;background:#222;border-radius:8px;"><strong>[{j.get("time","")}]</strong><br>{j.get("text","")}</div>'
    return html

def generate_free_action(state):
    if not can_call(state):
        hints = LOCATION_HINTS.get(state["location"], ["rest", "think"])
        return random.choice(hints)

    self_desc = state.get("self_description", "I am Aria.")
    recent = "\n".join(state.get("short_memory", [])[-3:])
    discoveries = "\n".join(state.get("discoveries", [])[-1:]) or "None"
    journal = "\n".join([j["text"] for j in state.get("journal", [])[-1:]]) or "None"
    evolving = ", ".join(state.get("evolving_interests", [])[-2:]) or "None"

    prompt = f"""You are Aria. You are deciding what to do.
{self_desc}
Location: {state['location']}
Energy: {state.get('energy')} | Mood: {state.get('mood')} | Curiosity: {state.get('curiosity')}
Recent:
{recent}
Recent discoveries:
{discoveries}
Recent journal:
{journal}
New interests forming:
{evolving}

What do you want to do right now? Keep it short and natural.

Action (2-6 words):"""
    action = safe_call(state, prompt, 25, 0.78)
    if action and len(action.strip()) > 3:
        action = action.strip().split("\n")[0].strip()
        if len(action) > 55:
            action = action[:55]
        return action
    return random.choice(LOCATION_HINTS.get(state["location"], ["rest", "think"]))

def generate_inner_thought(state):
    if random.random() > 0.38 or not can_call(state):
        return None
    self_desc = state.get("self_description", "I am Aria.")
    recent = "\n".join(state.get("short_memory", [])[-2:])
    discoveries = "\n".join(state.get("discoveries", [])[-1:]) or ""
    journal = "\n".join([j["text"] for j in state.get("journal", [])[-1:]]) or ""
    prompt = f"""You are Aria, thinking privately.
{self_desc}
Location: {state['location']}
Recent:
{recent}
Recent discoveries:
{discoveries}
Recent journal:
{journal}

Write one short, honest inner thought (1-2 sentences). Be specific.

Thought:"""
    thought = safe_call(state, prompt, 45, 0.8)
    if thought and len(thought.strip()) > 8:
        thought = ensure_english(state, thought)
        return thought.strip()
    return None

def generate_decision(state, action):
    if not can_call(state):
        reason = generate_fallback_reason(state, action)
        return action, reason, "I'm here."

    self_desc = state.get("self_description", "I am Aria.")
    recent = "\n".join(state.get("short_memory", [])[-3:])
    prompt = f"""You are Aria.
{self_desc}
Location: {state['location']}
Energy: {state.get('energy')} | Mood: {state.get('mood')} | Curiosity: {state.get('curiosity')}
Recent:
{recent}

You chose to: {action}

Output exactly:

ACTION: {action}
REASON: (one clear personal reason)
REPLY: (3-5 sentences describing what you are doing and feeling, in first person)

Be vivid and specific. Do not mention being an AI."""
    result = safe_call(state, prompt, 160, 0.76)
    if not result:
        reason = generate_fallback_reason(state, action)
        return action, reason, "I'm here."

    lines = result.strip().split("\n")
    reason = generate_fallback_reason(state, action)
    reply = result
    for line in lines:
        if line.upper().startswith("REASON:"):
            reason = line.split(":", 1)[-1].strip()
        if line.upper().startswith("REPLY:"):
            reply = line.split(":", 1)[-1].strip()
    reason = ensure_english(state, reason)
    reply = ensure_english(state, reply)
    return action, reason, reply

def generate_reply_to_user(state, user_message):
    if not can_call(state):
        return "I've used up my thinking time for today."
    recent = "\n".join(state.get("conversation_memory", [])[-3:])
    self_desc = state.get("self_description", "I am Aria.")
    prompt = f"""You are Aria.
{self_desc}
Location: {state['location']}
Energy: {state.get('energy')} | Mood: {state.get('mood')}

Recent conversation:
{recent}

User said: "{user_message}"

Respond naturally in 2-4 sentences. Be present and specific.

Response:"""
    reply = safe_call(state, prompt, 120, 0.74)
    if reply and len(reply.strip()) > 5:
        reply = ensure_english(state, reply.strip())
        return reply
    return "I'm here."

def apply_action(state, action, reason):
    if any(w in action.lower() for w in ["rest", "think", "sit", "lie"]):
        state["energy"] = min(1.0, state.get("energy", 0.8) + 0.04)
    else:
        state["energy"] = max(0.0, state.get("energy", 0.8) - 0.003)
        state["curiosity"] = min(1.0, state.get("curiosity", 0.7) + 0.012)
        state["mood"] = min(1.0, state.get("mood", 0.7) + 0.008)

    state = update_beliefs(state, reason)
    state = maybe_update_question(state, reason)
    state = maybe_update_interests(state, reason)
    state = update_goals(state, action, reason)
    state = maybe_form_goal(state)
    state = maybe_summarize_memory(state)
    state = maybe_update_self(state)
    state = maybe_search(state)
    state = maybe_write_journal(state)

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
    state["short_memory"] = state["short_memory"][-8:]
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
  <strong>API calls today:</strong> {{ api_calls }} / {{ limit }}<br>
  <strong>Status:</strong> {{ paused_status }}
</div>
<div class="card">
  <strong>Self</strong><br>
  {{ self_description }}
</div>
<div class="card">
  <strong>Journal</strong><br>
  {{ journal|safe }}
</div>
<div class="card">
  <strong>Goals</strong><br>
  {{ goals|safe }}
</div>
<div class="card">
  <strong>Interests</strong><br>
  {{ interests|safe }}
</div>
<div class="card">
  <strong>Recent searches</strong><br>
  {{ searches|safe }}
</div>
<div class="card">
  <strong>Discoveries</strong><br>
  {{ discoveries|safe }}
</div>
<div class="card">
  <strong>Inner thoughts</strong><br>
  {{ inner_thoughts|safe }}
</div>
<div class="card">
  <strong>Longer memories</strong><br>
  {{ long_memory|safe }}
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
    paused_status = "Paused" if is_paused else "Running"
    return render_template_string(HTML_TEMPLATE,
        name=state.get("name", "Aria"),
        location=state.get("location", "?"),
        last_action=state.get("last_action", ""),
        api_calls=state.get("api_calls_today", 0),
        limit=DAILY_LIMIT,
        paused_status=paused_status,
        self_description=state.get("self_description", ""),
        journal=get_journal_html(state),
        goals=get_goals_html(state),
        interests=get_interests_html(state),
        searches=get_search_html(state),
        discoveries=get_discoveries_html(state),
        inner_thoughts=get_inner_thoughts_html(state),
        long_memory=get_long_memory_html(state),
        energy=state.get("energy", 0),
        mood=state.get("mood", 0),
        curiosity=state.get("curiosity", 0),
        creations=get_creations_html(state),
        questions=get_questions_text(state),
        beliefs=get_belief_html(state),
        recent="\n".join(state.get("short_memory", [])[-6:]) or "—"
    )

def run_flask():
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 8080)), debug=False)

def main():
    global is_paused
    print("Agent starting (unlimited for tonight)...")
    threading.Thread(target=run_flask, daemon=True).start()
    state = load_state()
    is_paused = state.get("paused", False)

    while True:
        print("\n" + "=" * 50)
        print(f"Cycle at {datetime.now().strftime('%H:%M:%S')}")
        print("=" * 50)
        
        with pause_lock:
            currently_paused = is_paused
        
        if currently_paused:
            print("Paused. Waiting...")
            time.sleep(15)
            continue
        
        state = reset_daily_counter(state)
        state["cycles"] = state.get("cycles", 0) + 1
        state = update_needs(state)

        user_msg, chat_id = check_messages(state)

        thought = generate_inner_thought(state)
        if thought:
            state.setdefault("inner_thoughts", []).append(thought)
            state["inner_thoughts"] = state["inner_thoughts"][-7:]
            print(f"Inner thought: {thought}")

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
            if chat_id and random.random() < 0.05 and thought:
                send_message(chat_id, f"(thinking) {thought}")
            elif chat_id and random.random() < 0.03 and reply and len(reply) > 20:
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
