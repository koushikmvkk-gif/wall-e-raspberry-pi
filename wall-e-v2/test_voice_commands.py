"""Test voice command parsing (no hardware needed)"""
from ai.voice_command_parser import VoiceCommandParser

parser = VoiceCommandParser()
test_commands = [
    "move forward",
    "move forward for 2 seconds",
    "turn left for 1 second",
    "go back for two seconds",
    "back up slowly",
    "left",
    "stop",
    "explore",
    "follow me",
    "follow Koushik",
    "follow priya please",
    "say hi",
    "hi wall e",
    "say hi to Priya",
    "greet",
    # These should NOT move the robot / trigger anything:
    "that's right",
    "alright",
    "what is left",
    "tell me about how astronauts explore space",
    "hello how are you",
    "I will follow the instructions that are written on the paper please",
]

print("Testing voice command parser...\n")
for cmd in test_commands:
    parsed = parser.parse(cmd)
    print(f"Command: '{cmd}'")
    print(f"  Action: {parsed['action']}   Target: {parsed['target']}   "
          f"Duration: {parsed['duration']}s   Speed: {parsed['speed']}")
    print()
