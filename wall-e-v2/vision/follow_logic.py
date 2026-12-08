"""
Pure follow-me maths (no hardware), shared by wall_e_main.py and test_follow.py.

  x_off : -1 (far left) .. 0 (centre) .. +1 (far right)
  state : "far" | "ok" | "near"      gap : 0..1 (how far outside the safe band)
  returns (left, right) motor speeds  -255..255
"""


def face_state(size, c):
    """size = face width / frame width."""
    if size < c.FOLLOW_FACE_FAR:
        return "far", min(1.0, (c.FOLLOW_FACE_FAR - size) / c.FOLLOW_FACE_FAR)
    if size > c.FOLLOW_FACE_NEAR:
        return "near", min(1.0, (size - c.FOLLOW_FACE_NEAR) / c.FOLLOW_FACE_NEAR)
    return "ok", 0.0


def person_state(h_ratio, c):
    """h_ratio = person box height / frame height (used when the face is turned away)."""
    if h_ratio < c.FOLLOW_PERSON_FAR_H:
        return "far", min(1.0, (c.FOLLOW_PERSON_FAR_H - h_ratio) / c.FOLLOW_PERSON_FAR_H)
    if h_ratio > c.FOLLOW_PERSON_NEAR_H:
        return "near", 1.0
    return "ok", 0.0


def follow_drive(x_off, state, gap, c):
    dead = c.FOLLOW_CENTER_DEADZONE
    off = abs(x_off)
    sgn = 1 if x_off > 0 else -1          # +1 = person on the right -> turn right
    if c.FOLLOW_INVERT_TURN:
        sgn = -sgn
    mag = min(1.0, (off - dead) / (1.0 - dead)) if off > dead else 0.0

    def spin():
        s = int(c.FOLLOW_TURN_MIN + (c.FOLLOW_TURN_MAX - c.FOLLOW_TURN_MIN) * mag)
        return sgn * s, -sgn * s

    if state == "far":
        fwd = int(c.FOLLOW_DRIVE_SPEED + (c.FOLLOW_DRIVE_MAX - c.FOLLOW_DRIVE_SPEED) * gap)
        if off > c.FOLLOW_SPIN_THRESHOLD:
            return spin()                  # person far off to the side: turn first
        gain = getattr(c, "FOLLOW_ARC_GAIN", 1.0)
        top = getattr(c, "FOLLOW_ARC_MAX", 0.5)
        arc = int(fwd * min(top, gain * mag))   # drive AND steer gently toward the person (no wobble)
        left, right = fwd + sgn * arc, fwd - sgn * arc
        return max(0, min(255, left)), max(0, min(255, right))
    if mag > 0:
        return spin()
    if state == "near":
        return -c.FOLLOW_DRIVE_SPEED, -c.FOLLOW_DRIVE_SPEED
    return 0, 0
