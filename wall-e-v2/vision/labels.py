"""
Label helpers shared by the assistant, the picker and the main program.
COCO = the 80 things YOLOv8n knows. Anything else (pencil, stairs ...) is an "open vocabulary" label
that is handled by the extended YOLO-World detector.
"""
import re

COCO = {
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog",
    "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
    "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle",
    "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch", "potted plant",
    "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "cell phone",
    "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors",
    "teddy bear", "hair drier", "toothbrush",
}

ALIASES = {
    "phone": "cell phone", "mobile": "cell phone", "smartphone": "cell phone",
    "mug": "cup", "glass": "wine glass", "table": "dining table", "plant": "potted plant",
    "sofa": "couch", "television": "tv", "computer": "laptop", "human": "person",
    "someone": "person", "anyone": "person", "somebody": "person", "people": "person",
    "teddy": "teddy bear", "fridge": "refrigerator", "ball": "sports ball",
    # not in COCO (handled by the extended detector)
    "stair": "stairs", "staircase": "stairs", "steps": "stairs", "stairway": "stairs",
    "glasses": "eyeglasses", "spectacles": "eyeglasses", "specs": "eyeglasses",
    "bin": "trash can", "dustbin": "trash can", "garbage can": "trash can",
    "water bottle": "water bottle", "earphones": "headphones", "headset": "headphones",
}

GENERIC_WORDS = {"anything", "something", "everything", "it", "that", "this", "there", "here"}
SELF_WORDS = {"me", "us", "myself"}


def canonical(name):
    """Spoken object name -> label. Returns None for an empty name."""
    n = re.sub(r"[^a-z ]", "", (name or "").lower()).strip()
    n = re.sub(r"^(a|an|the|any|some|my|your)\s+", "", n).strip()
    if not n:
        return None
    for cand in (n, n[:-1] if n.endswith("s") else None, n[:-2] if n.endswith("es") else None):
        if not cand:
            continue
        if cand in ALIASES:
            return ALIASES[cand]
        if cand in COCO:
            return cand
    if n.endswith("s") and not n.endswith("ss") and len(n) > 3:
        n = n[:-1]
    return n


def is_coco(label):
    return label in COCO


def with_article(label):
    return ("an " if label[0] in "aeiou" else "a ") + label


def plural(label, n):
    return label if n == 1 else (label + "es" if label.endswith(("s", "x", "ch", "sh")) else label + "s")
