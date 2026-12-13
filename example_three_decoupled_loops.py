import io
import threading
import time
from flask import Flask, Response, jsonify, request
from gpiozero import AngularServo
from picamera2 import Picamera2

app = Flask(__name__)

# --- Shared camera state ---
frame_cond = threading.Condition()
latest_frame = None
stop_event = threading.Event()

# --- Shared servo state (latest-wins) ---
servo_cond = threading.Condition()
target_angle = 0.0


def capture_loop():
    global latest_frame
    cam = Picamera2()
    cam.configure(cam.create_video_configuration(main={"size": (640, 480)}))
    cam.start()
    try:
        while not stop_event.is_set():
            buf = io.BytesIO()
            cam.capture_file(buf, format="jpeg")
            with frame_cond:
                latest_frame = buf.getvalue()
                frame_cond.notify_all()
    finally:
        cam.stop()
        cam.close()


def servo_loop():
    servo = AngularServo(
        18,
        min_angle=-90,
        max_angle=90,
        min_pulse_width=0.0005,
        max_pulse_width=0.0025,
    )
    current = 0.0
    servo.angle = current
    step = 2.0  # degrees per tick

    try:
        while not stop_event.is_set():
            with servo_cond:
                goal = target_angle
                if abs(goal - current) < 0.1:
                    servo_cond.wait(timeout=0.2)
                    continue

            delta = goal - current
            if abs(delta) <= step:
                current = goal
            else:
                current += step if delta > 0 else -step

            servo.angle = current
            time.sleep(0.02)
    finally:
        servo.detach()
        servo.close()


def mjpeg_generator():
    last_sent = None
    while not stop_event.is_set():
        with frame_cond:
            frame_cond.wait_for(
                lambda: stop_event.is_set() or (latest_frame is not None and latest_frame is not last_sent)
            )
            if stop_event.is_set():
                break
            frame = latest_frame
        last_sent = frame
        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"
        )


@app.route("/video")
def video():
    return Response(
        mjpeg_generator(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )


@app.route("/servo", methods=["POST"])
def set_servo():
    global target_angle
    data = request.get_json(silent=True) or {}
    try:
        angle = float(data["angle"])
    except (KeyError, TypeError, ValueError):
        return jsonify(error="send JSON {'angle': -90..90}"), 400

    angle = max(-90.0, min(90.0, angle))
    with servo_cond:
        target_angle = angle
        servo_cond.notify()
    return jsonify(target=angle)


if __name__ == "__main__":
    threads = [
        threading.Thread(target=capture_loop, daemon=True),
        threading.Thread(target=servo_loop, daemon=True),
    ]
    for t in threads:
        t.start()
    try:
        app.run(host="0.0.0.0", port=5000, threaded=True, use_reloader=False)
    finally:
        stop_event.set()
        with frame_cond:
            frame_cond.notify_all()
        with servo_cond:
            servo_cond.notify_all()
        for t in threads:
            t.join(timeout=2.0)
