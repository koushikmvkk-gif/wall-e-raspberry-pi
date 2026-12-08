"""
WALL-E face training (enrolment).  Stop wall_e_main.py first (the camera can only be used by one program).

  python3 train_faces.py capture Koushik      LIVE window: SPACE = take a photo, A = auto-take 12, Q = finish (then trains)
  python3 train_faces.py import dataset       import a folder like dataset/<name>/*.jpg (old capture-script photos) and train
  python3 train_faces.py add Koushik          no screen? capture ~12 pictures automatically (turn your head slightly)
  python3 train_faces.py add Koushik --photos ~/Pictures/k   learn from existing photos instead (folder of .jpg)
  python3 train_faces.py build                rebuild faces/face_db.npz from every photo in faces/
  python3 train_faces.py list                 show who is known and how many samples each person has
  python3 train_faces.py remove Koushik       forget a person
  python3 train_faces.py test                 live window: boxes + names (press q)

"Training" here means building a face-embedding database: the SFace network turns every face into a
128-number fingerprint, and WALL-E compares what it sees with the saved fingerprints. More samples
(different angles / light) = more reliable recognition.
"""
import os
import shutil
import sys
import time

import cv2

import config as cfg
from vision.perception import FaceRecognizer, safe_name, IMG_EXT


def load_recognizer():
    return FaceRecognizer(cfg.FACES_DIR, cfg.FACE_DB, cfg.FACE_MATCH_THRESHOLD)


def cmd_add(args):
    if not args:
        print("Usage: train_faces.py add <name> [--photos FOLDER] [--samples N]")
        return
    name = args[0]
    rec = load_recognizer()
    if "--photos" in args:
        folder = os.path.expanduser(args[args.index("--photos") + 1])
        frames = []
        for fn in sorted(os.listdir(folder)):
            if fn.lower().endswith(IMG_EXT):
                img = cv2.imread(os.path.join(folder, fn))
                if img is not None:
                    frames.append(img)
        n = rec.enroll_samples(name, frames)
        print(f"Learned {n} of {len(frames)} photos for {safe_name(name)}")
        return
    samples = int(args[args.index("--samples") + 1]) if "--samples" in args else 12
    from vision.perception import Camera
    cam = Camera(size=cfg.CAMERA_SIZE)
    try:
        print(f"Look at the camera. Capturing {samples} pictures in 3 seconds...")
        time.sleep(3)
        frames = []
        prompts = ["straight", "slightly left", "slightly right", "chin up a little", "chin down a little", "smile"]
        for i in range(samples):
            print(f"  {i + 1}/{samples}  look {prompts[i % len(prompts)]}")
            time.sleep(1.2)
            frames.append(cam.read())
        n = rec.enroll_samples(name, frames)
        print(f"Learned {n} of {samples} pictures for {safe_name(name)} "
              f"({'OK' if n >= 6 else 'too few: improve the light and try again'})")
    finally:
        cam.stop()


def _single_good_face(rec, frame):
    """-> (box or None, message). Accept only ONE clear, big enough face."""
    faces = rec._detect(frame)
    if not len(faces):
        return None, "no face"
    if len(faces) > 1:
        return None, "more than one face"
    x, y, w, h = faces[0][:4].astype(int)
    if faces[0][14] < 0.8:
        return None, "face not clear"
    if w < 0.12 * frame.shape[1]:
        return None, "come closer"
    return (x, y, x + w, y + h), "OK"


def cmd_capture(args):
    """Live capture window for ONE person. Run it once per person (Koushik, then Chandana, ...)."""
    if not args:
        print("Usage: train_faces.py capture <name>")
        return
    name = safe_name(args[0])
    rec = load_recognizer()
    folder = os.path.join(cfg.FACES_DIR, name)
    os.makedirs(folder, exist_ok=True)
    from vision.perception import Camera
    cam = Camera(size=cfg.CAMERA_SIZE)
    saved, auto_target, last_auto = 0, 0, 0.0
    tips = ["straight", "slightly left", "slightly right", "chin up a little", "chin down a little", "smile"]
    print(f"Capturing for '{name}'.  SPACE = photo   A = auto-take 12   Q = finish.   Aim for 15+ photos, vary angle/light.")
    try:
        while True:
            frame = cam.read()
            if frame is None:
                continue
            box, msg = _single_good_face(rec, frame)
            now = time.time()
            take = False
            if saved < auto_target and box and now - last_auto > 1.0:
                take, last_auto = True, now
            view = frame.copy()
            col = (0, 255, 0) if box else (0, 0, 255)
            if box:
                cv2.rectangle(view, box[:2], box[2:], col, 2)
            tip = tips[saved % len(tips)]
            cv2.putText(view, f"{name}: {saved} photos | {msg} | look {tip}", (8, 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
            cv2.imshow("WALL-E capture", view)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("a"):
                auto_target, last_auto = saved + 12, 0.0
            if key == ord(" "):
                take = True
            if take:
                if box:
                    saved += 1
                    path = os.path.join(folder, f"{name}_{int(now * 1000)}.jpg")
                    cv2.imwrite(path, frame)
                    print(f"  photo {saved} saved")
                else:
                    print(f"  not saved: {msg}")
    finally:
        cam.stop()
        cv2.destroyAllWindows()
    print(f"{saved} new photos for {name}. Training...")
    counts = rec.rebuild()
    print("Trained:", ", ".join(f"{n} ({c} samples)" for n, c in counts.items()) or "nobody")
    if counts.get(name, 0) < 8:
        print(f"WARNING: only {counts.get(name, 0)} usable samples for {name}. Capture more (good light, face the camera).")


def cmd_import(args):
    """Import dataset/<name>/*.jpg (the layout of the old capture script) and train."""
    if not args:
        print("Usage: train_faces.py import <folder>   (folder contains one sub-folder per person)")
        return
    root = os.path.expanduser(args[0])
    n_img = 0
    for person in sorted(os.listdir(root)):
        src = os.path.join(root, person)
        if not os.path.isdir(src):
            continue
        dst = os.path.join(cfg.FACES_DIR, safe_name(person))
        os.makedirs(dst, exist_ok=True)
        for fn in os.listdir(src):
            if fn.lower().endswith(IMG_EXT):
                shutil.copy2(os.path.join(src, fn), os.path.join(dst, fn))
                n_img += 1
    print(f"Copied {n_img} photos. Training...")
    cmd_build(None)


def cmd_build(_):
    rec = load_recognizer()
    counts = rec.rebuild()
    print("Database rebuilt:", counts or "no faces found")


def cmd_list(_):
    rec = load_recognizer()
    if not rec.known:
        print("Nobody saved yet")
    for n, e in rec.known.items():
        print(f"  {n}: {len(e)} samples")


def cmd_remove(args):
    rec = load_recognizer()
    print("Removed" if args and rec.remove(args[0]) else "Not found")


def cmd_test(_):
    from vision.perception import Camera
    rec = load_recognizer()
    cam = Camera(size=cfg.CAMERA_SIZE)
    try:
        print("Press q to quit")
        while True:
            frame = cam.read()
            if frame is None:
                continue
            for p in rec.recognize(frame):
                x1, y1, x2, y2 = p["box"]
                cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
                cv2.putText(frame, f"{p['name']} {p['score']:.2f}", (x1, max(15, y1 - 8)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
            cv2.imshow("WALL-E faces", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        cam.stop()
        cv2.destroyAllWindows()


COMMANDS = {"capture": cmd_capture, "import": cmd_import, "add": cmd_add, "build": cmd_build, "list": cmd_list, "remove": cmd_remove, "test": cmd_test}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(1)
    COMMANDS[sys.argv[1]](sys.argv[2:])
