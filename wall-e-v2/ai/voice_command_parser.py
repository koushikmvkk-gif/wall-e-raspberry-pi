"""
WALL-E Voice Command Parser v2
Turns spoken text into {'action', 'duration', 'speed', 'target'}.
Uses whole-word matching, so "that's right" or "alright" will not make the robot move.

New in v2:
  "follow me"            -> action 'follow', target None  (locks onto the person in front of it)
  "follow Koushik"       -> action 'follow', target 'koushik'  (searches for that person if it loses them)
  "say hi" / "hello" / "hi wall e" -> action 'hi'   ("say hi to Priya" -> target 'priya'): says hello and waves
  "shake hands" / "handshake"      -> action 'handshake'  (arm handshake pose, held for 5 s)
"""
import re
import logging
import config as cfg

logger = logging.getLogger(__name__)

MOVE_VERBS = r"\b(go|move|turn|walk|drive|head|step|rotate|run|come|back up)\b"
DIRECTIONS = [
    ('forward', r"\b(forward|forwards|ahead|straight)\b"),
    ('backward', r"\b(backward|backwards|reverse|back)\b"),
    ('left', r"\bleft\b"),
    ('right', r"\bright\b"),
]
NUMBER_WORDS = {
    'one': '1', 'two': '2', 'three': '3', 'four': '4', 'five': '5',
    'six': '6', 'seven': '7', 'eight': '8', 'nine': '9', 'ten': '10',
}
NOT_A_NAME = {"me", "us", "him", "her", "them", "this", "that", "please", "now", "there", "everyone",
              "everybody", "wall", "wally", "walle", "the", "my", "it"}

HI_ALONE = re.compile(r"^(?:please )?(?:hi|hello|hey)(?: (?:wall e|wally|walle|there))?$")
HI_SAY = re.compile(r"^(?:please )?(?:say (?:hi|hello|hey)|greet)\b(?: to)?(?: (.+))?$")


class VoiceCommandParser:
    """Parse voice commands"""

    def parse(self, command_text):
        raw = command_text.lower().strip()
        text = re.sub(r"[^a-z0-9.\s']", " ", raw)
        text = re.sub(r"\b(all right|alright)\b", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        words = text.split()
        logger.info(f"Parsing command: {raw}")
        result = {'action': None, 'duration': 0, 'speed': None, 'target': None, 'raw_command': raw}
        if not words:
            return result

        # Stop always wins (safety)
        if re.search(r"\b(stop|halt|pause|freeze)\b", text):
            result['action'] = 'stop'
            return result

        # Handshake: "shake hands", "handshake", "give me a handshake", "let's shake hands"
        if re.search(r"\b(shake hands?|handshake|hand shake|shake my hand)\b", text):
            result['action'] = 'handshake'
            return result

        # Greeting
        m = HI_SAY.match(text)
        if m or HI_ALONE.match(text):
            result['action'] = 'hi'
            if m and m.group(1):
                first = m.group(1).split()[0]
                if first not in NOT_A_NAME:
                    result['target'] = first
            return result

        # Follow: "follow me", "follow koushik"
        if len(words) <= 6:
            m = re.search(r"\bfollow\s+(?:the\s+)?([a-z]+)", text)
            if m or re.search(r"\bfollow\b", text):
                result['action'] = 'follow'
                if m and m.group(1) not in NOT_A_NAME:
                    result['target'] = m.group(1)
                return result

        # Explore only for short phrases, so normal chat doesn't trigger it
        if len(words) <= 4 and re.search(r"\b(explore|wander)\b", text):
            result['action'] = 'explore'
            return result

        # Directions need a movement verb ("go left") or to be said alone ("left")
        if re.search(MOVE_VERBS, text) or len(words) == 1:
            best = None
            for action, pattern in DIRECTIONS:
                m = re.search(pattern, text)
                if m and (best is None or m.start() < best[0]):
                    best = (m.start(), action)
            if best:
                result['action'] = best[1]
        if result['action'] is None:
            return result

        # Duration: "for 2 seconds", "two seconds"
        num_text = text
        for word, digit in NUMBER_WORDS.items():
            num_text = re.sub(rf"\b{word}\b", digit, num_text)
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:seconds?|secs?)\b", num_text)
        if m:
            try:
                result['duration'] = min(float(m.group(1)), cfg.MAX_COMMAND_DURATION)
                logger.info(f"Extracted duration: {result['duration']} seconds")
            except ValueError:
                pass

        # Speed: "speed 200", "slowly", "fast"
        m = re.search(r"\bspeed\s+(\d+)\b", text)
        if m:
            result['speed'] = max(0, min(cfg.MAX_MOTOR_SPEED, int(m.group(1))))
        elif re.search(r"\b(slow|slowly)\b", text):
            result['speed'] = 100
        elif re.search(r"\b(fast|quickly|quick)\b", text):
            result['speed'] = 220

        logger.info(f"Matched action: {result['action']}")
        return result

    def is_valid_command(self, parsed_command):
        return parsed_command['action'] is not None
