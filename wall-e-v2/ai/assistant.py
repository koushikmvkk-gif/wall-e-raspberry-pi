"""
WALL-E assistant v2.
Flow: voice text -> (1) extras + movement parser (in wall_e_main.py)
                    (2) vision questions: "what do you see", "can you see a pencil", "who am I", "how many people"
                    (3) optional chat with the local LLM (only when config.CHAT_ENABLED = True)
handle() returns the sentence to speak, or None (= stay silent).
Vision answers come from a FRESH look through BOTH cameras (Camera Module 3 + USB webcam).
"""
import re
import logging

import requests

from vision.labels import (COCO, ALIASES, canonical, is_coco, with_article, plural,
                           GENERIC_WORDS, SELF_WORDS)

logger = logging.getLogger(__name__)

_normalize_object = canonical   # kept for old imports


class ChatLLM:
    """Ollama /api/chat client with conversation history (unchanged from v1)."""
    SYSTEM = (
        "You are WALL-E, a friendly, curious little robot with a camera. "
        "Answer in English, in at most 2 short sentences. "
        "You may be given what your camera currently sees; use it only when relevant and never invent objects."
    )

    def __init__(self, model="llama3.2:3b", base_url="http://localhost:11434", history_turns=6):
        self.model = model
        self.url = f"{base_url}/api/chat"
        self.history = []
        self.history_turns = history_turns

    def chat(self, user_text, scene=""):
        sys_msg = self.SYSTEM + (f"\nCamera sees: {scene}" if scene else "")
        messages = [{"role": "system", "content": sys_msg}] + self.history + \
                   [{"role": "user", "content": user_text}]
        try:
            r = requests.post(self.url, timeout=90, json={
                "model": self.model,
                "messages": messages,
                "stream": False,
                "keep_alive": "30m",
                "options": {"temperature": 0.5, "num_predict": 80, "top_p": 0.9, "repeat_penalty": 1.1},
            })
            r.raise_for_status()
            reply = r.json()["message"]["content"].strip()
        except Exception as e:
            logger.error(f"LLM error: {e}")
            return "Sorry, my brain is a bit slow right now."
        self.history += [{"role": "user", "content": user_text},
                         {"role": "assistant", "content": reply}]
        self.history = self.history[-2 * self.history_turns:]
        return reply


SEE_RE = re.compile(
    r"\b(?:can you see|could you see|do you see|can you spot|do you spot|can you find|do you notice|"
    r"can you detect|is there|are there|look for)\s+"
    r"(?:a |an |the |any |some |my )?([a-z' ]{2,30}?)\s*(?:\?|$|in front|nearby|around|here|there|now)")
GENERAL_RE = re.compile(
    r"\b(?:what (?:do|can|did) you see|what'?s (?:in front|around)|what is (?:this|that|in front)|"
    r"what are (?:these|those)|tell me what you see|look around|describe (?:the )?(?:scene|room|view)|"
    r"can you see(?: anything| something)?\s*$|do you see(?: anything| something)?\s*$)")
WHO_RE = re.compile(r"\b(?:who (?:is this|am i|is that|do you see|can you see)|do you (?:know|recogni[sz]e) me|"
                    r"recogni[sz]e me)\b")
COUNT_RE = re.compile(r"\bhow many (?:people|persons|faces|humans)\b")


def _join(items):
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


class Assistant:
    def __init__(self, llm, perception=None, camera=None, faces=None, motor=None, chat_enabled=False):
        self.llm = llm
        self.perception = perception
        self.camera = camera
        self.faces = faces
        self.motor = motor
        self.chat_enabled = chat_enabled

    def handle(self, text):
        """Return what WALL-E should say, or None to stay silent."""
        t = text.lower().strip()
        if self.perception:
            reply = self._vision_intent(t)
            if reply:
                return reply
        if self.chat_enabled and self.llm:
            scene = self.perception.summary() if self.perception else ""
            return self.llm.chat(text, scene=scene)
        return None

    # ------------------------------------------------------------------ helpers
    def _hazard(self):
        return bool(self.motor and self.motor.floor_hazard())

    @staticmethod
    def _cap(name):
        return name.replace("_", " ").capitalize()

    def _people_text(self, scene):
        """Names + unknown people as a list of phrases."""
        parts = [self._cap(n) for n in sorted(scene["names"])]
        persons = scene["objects"].get("person", 0)
        unknown = max(scene["unknown"], persons - len(scene["names"]))
        if unknown > 0:
            parts.append("an unknown person" if unknown == 1 else f"{unknown} unknown people")
        return parts

    def _objects_text(self, scene):
        parts = []
        for label, n in scene["objects"].most_common():
            if label == "person":
                continue
            parts.append(f"{n} {plural(label, n)}" if n > 1 else with_article(label))
        return parts

    # ------------------------------------------------------------------ vision intents
    def _vision_intent(self, t):
        p = self.perception

        if COUNT_RE.search(t):
            scene = p.scan_scene(include_extended=False)
            n = max(len(scene["names"]) + scene["unknown"], scene["objects"].get("person", 0))
            return "I don't see anyone." if n == 0 else f"I see {n} {'person' if n == 1 else 'people'}."

        if WHO_RE.search(t):
            scene = p.scan_scene(include_extended=False)
            if scene["names"]:
                return "I can see " + _join([self._cap(n) for n in sorted(scene["names"])]) + "."
            if scene["unknown"] or scene["objects"].get("person"):
                return "I can see a person, but I don't know who it is."
            return "I don't see anyone."

        m = SEE_RE.search(t)
        if m:
            subject = m.group(1).strip()
            if subject in SELF_WORDS:
                return self._vision_intent("who am i")
            if subject not in GENERIC_WORDS:
                return self._specific(subject)
            return self._general()

        if GENERAL_RE.search(t):
            return self._general()
        return None

    def _general(self):
        scene = self.perception.scan_scene()
        parts = self._people_text(scene) + self._objects_text(scene)
        if self._hazard():
            parts.append("a drop or stairs near my wheels")
        if not parts:
            return "I can't see anything I recognise."
        return "I can see " + _join(parts) + "."

    def _specific(self, subject):
        # a person's name?
        names = {n: n for n in (self.faces.all_names() if self.faces else []) if not n.startswith("_")}
        key = subject.replace(" ", "_")
        if key in names:
            scene = self.perception.scan_scene(include_extended=False)
            return (f"Yes, I can see {self._cap(key)}." if key in scene["names"]
                    else f"No, I can't see {self._cap(key)} right now.")

        label = canonical(subject)
        if not label:
            return None
        if label == "person":
            scene = self.perception.scan_scene(include_extended=False)
            people = self._people_text(scene)
            return "Yes, I can see " + _join(people) + "." if people else "No, I can't see anyone."

        if not is_coco(label) and not self.perception.extended:
            return f"I can't recognise {with_article(label)} yet."
        scene = self.perception.scan_scene()
        found = scene["objects"].get(label, 0) > 0
        if label == "stairs" and self._hazard():
            found = True
        return f"Yes, I can see {with_article(label)}." if found else f"No, I can't see {with_article(label)} right now."
