"""
NSFW Screen Monitor (safe Tkinter + background detection)
- Run this in a normal Python environment (not inside some restricted REPL).
- Requirements: opencv-python, pillow, nudenet, mss
- Notes: Email and monitor settings are read from environment variables.
"""

import cv2
import numpy as np
from PIL import Image
from nudenet import NudeDetector
import mss
import time
import os
import tempfile
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import tkinter as tk
import threading
import traceback

# -------------------------
# Configuration
# -------------------------
# Set these as environment variables. Leave them out to run without email.
EMAIL_SENDER = os.getenv("EMAIL_SENDER")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")  # Gmail app password
EMAIL_RECEIVER = os.getenv("EMAIL_RECEIVER")
EMAIL_COOLDOWN = 300  # seconds between emails

# Which monitor index to capture? set 1,2,... as per sct.monitors
monitor_index = int(os.getenv("MONITOR_INDEX", "1"))

# Detection frequency (seconds)
DETECTION_INTERVAL = 1.0

# Temp file path (used by NudeDetector.detect)
TEMP_IMAGE_PATH = os.path.join(tempfile.gettempdir(), "nsfw_guardian_screen.jpg")

# NudeNet also reports faces, feet and covered areas. Only these count as unsafe.
UNSAFE_LABELS = {
    "FEMALE_BREAST_EXPOSED",
    "FEMALE_GENITALIA_EXPOSED",
    "MALE_GENITALIA_EXPOSED",
    "BUTTOCKS_EXPOSED",
    "ANUS_EXPOSED",
}
MIN_SCORE = 0.5

# -------------------------
# Thread-safe overlay flag
# -------------------------
overlay_visible_event = threading.Event()   # set -> show overlay, clear -> hide

# -------------------------
# Tkinter (GUI) in main thread
# -------------------------
def start_tk_overlay():
    """
    Create a single Tk() and a hidden Toplevel overlay window.
    The overlay visibility is controlled by overlay_visible_event.
    This function must run in the main thread.
    """
    root = tk.Tk()
    root.withdraw()  # hide the main root window

    # Create overlay as Toplevel so we can show/hide without recreating Tk
    overlay = tk.Toplevel(root)
    overlay.attributes('-fullscreen', True)
    overlay.attributes('-topmost', True)
    overlay.configure(bg='black')
    overlay.attributes('-alpha', 1.0)     # fully opaque
    overlay.overrideredirect(True)       # no titlebar or borders
    overlay.withdraw()                   # start hidden

    # Optional: allow manual dismiss with Esc (for debugging)
    def on_escape(event=None):
        overlay_visible_event.clear()
    overlay.bind("<Escape>", on_escape)

    # Periodically check the flag and show/hide overlay accordingly
    def poll():
        try:
            if overlay_visible_event.is_set():
                # If hidden, show
                if not overlay.winfo_viewable():
                    overlay.deiconify()
            else:
                # If shown, hide
                if overlay.winfo_viewable():
                    overlay.withdraw()
        except tk.TclError:
            # Window may be destroyed during shutdown
            return
        root.after(100, poll)

    root.after(100, poll)
    return root, overlay

# -------------------------
# Email helper
# -------------------------
def send_email_alert(confidence):
    if not (EMAIL_SENDER and EMAIL_PASSWORD and EMAIL_RECEIVER):
        return
    subject = "⚠️ NSFW Content Detected"
    body = f"NSFW content was detected on the screen with confidence {confidence:.2f}."

    msg = MIMEMultipart()
    msg['From'] = EMAIL_SENDER
    msg['To'] = EMAIL_RECEIVER
    msg['Subject'] = subject
    msg.attach(MIMEText(body, 'plain'))

    try:
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(EMAIL_SENDER, EMAIL_PASSWORD)
            server.sendmail(EMAIL_SENDER, EMAIL_RECEIVER, msg.as_string())
        print("📧 Email alert sent to guardian.")
    except Exception as e:
        print("❌ Failed to send email:", e)

# -------------------------
# Detection worker (background thread)
# -------------------------
def unsafe_score(detections):
    """Highest score among the unsafe labels, or 0.0 if there are none."""
    scores = [d['score'] for d in detections if d['class'] in UNSAFE_LABELS and d['score'] >= MIN_SCORE]
    return float(max(scores, default=0.0))


def detection_worker(running_event):
    """
    Background loop:
      - capture screen
      - save temp image
      - run NudeDetector.detect
      - toggle overlay flag + send email
    """
    # Initialize detector and screen capture inside thread to avoid startup race
    try:
        classifier = NudeDetector()
    except Exception as e:
        print("Failed to initialize NudeDetector:", e)
        traceback.print_exc()
        running_event.clear()
        return

    sct = mss.mss()
    last_email = 0.0

    # pick monitor safely
    try:
        monitor = sct.monitors[monitor_index]
    except Exception:
        # fallback to main monitor
        monitor = sct.monitors[1]

    print("Detection worker started, monitoring:", monitor_index)

    while running_event.is_set():
        try:
            shot = sct.grab(monitor)
            frame = np.array(shot)
            # Convert BGRA->BGR
            if frame.shape[2] == 4:
                frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)

            # Save a temp JPEG for detector
            try:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                img = Image.fromarray(rgb)
                img.save(TEMP_IMAGE_PATH, format="JPEG", quality=85)
            except Exception as e:
                print("Failed to save temp image:", e)
                traceback.print_exc()
                time.sleep(DETECTION_INTERVAL)
                continue

            # Run detection
            try:
                result = classifier.detect(TEMP_IMAGE_PATH)
            except Exception as e:
                print("Detection call failed:", e)
                traceback.print_exc()
                result = []

            # remove temp file
            try:
                if os.path.exists(TEMP_IMAGE_PATH):
                    os.remove(TEMP_IMAGE_PATH)
            except Exception:
                pass

            # Interpret result
            confidence = unsafe_score(result)
            is_unsafe = confidence > 0
            label = "unsafe" if is_unsafe else "safe"
            print(f"[DETECT] {label.upper()} (confidence={confidence:.2f})")

            if is_unsafe:
                # toggle overlay on and send email (non-blocking)
                overlay_visible_event.set()
                # send email in its own thread to avoid blocking detection
                if time.time() - last_email > EMAIL_COOLDOWN:
                    last_email = time.time()
                    threading.Thread(target=send_email_alert, args=(confidence,), daemon=True).start()
            else:
                overlay_visible_event.clear()

            # Optional: if you want to draw boxes and save preview, you can add code here.
            # Sleep before next capture
            time.sleep(DETECTION_INTERVAL)

        except Exception as e:
            # Catch all to keep worker alive and debug issues
            print("Error in detection loop:", e)
            traceback.print_exc()
            time.sleep(1)

    # End of worker
    print("Detection worker stopped.")

# -------------------------
# Main: start GUI (main thread) and detection thread
# -------------------------
if __name__ == "__main__":
    # Running flag
    running_event = threading.Event()
    running_event.set()

    # Start Tk UI (must be in main thread). This returns root and overlay.
    root, overlay = start_tk_overlay()

    # Start detection worker as background thread
    worker_thread = threading.Thread(target=detection_worker, args=(running_event,), daemon=True)
    worker_thread.start()

    # Run Tk mainloop. Use try/except to allow graceful KeyboardInterrupt.
    try:
        print("NSFW Monitor started. Press Ctrl+C in terminal to stop.")
        root.mainloop()  # this blocks until window closed or root.quit() called
    except KeyboardInterrupt:
        print("KeyboardInterrupt received — shutting down...")
    finally:
        # Stop worker and exit
        running_event.clear()
        overlay_visible_event.clear()
        # Give worker a moment to stop
        time.sleep(0.5)
        try:
            root.quit()
        except Exception:
            pass
        print("Exited cleanly.")
