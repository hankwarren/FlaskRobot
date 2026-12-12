import time
import cv2
import multiprocessing as mp
from flask import Flask, Response, render_template_string, request
from picamera2 import Picamera2
from gpiozero import AngularServo
from gpiozero.pins.pigpio import PiGPIOFactory

# --- HARDWARE PROCESS 1: CAMERA & OPENCV ---
def camera_worker(shared_state):
    picam2 = Picamera2()
    # Configure a fast RGB stream for OpenCV
    config = picam2.create_video_configuration(main={"size": (640, 480), "format": "RGB888"})
    picam2.configure(config)
    picam2.start()

    try:
        while shared_state["running"]:
            # Capture frame as a numpy array
            frame = picam2.capture_array()

            # --- OpenCV Processing Example ---
            # Draw a crosshair and current angle on the video feed
            angle = shared_state["servo_angle"]
            cv2.circle(frame, (320, 240), 20, (0, 255, 0), 2)
            cv2.putText(frame, f"Servo: {angle} deg", (10, 30), 
                        cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)

            # Encode frame to JPEG and store in shared memory
            ret, buffer = cv2.imencode('.jpg', frame)
            if ret:
                shared_state["frame"] = buffer.tobytes()
            
            time.sleep(0.01) # Yield slightly to prevent 100% CPU lock
    finally:
        picam2.stop()

# --- HARDWARE PROCESS 2: SERVO CONTROL ---
def servo_worker(shared_state):
    # Using PiGPIOFactory reduces servo jitter significantly (requires 'sudo pigpiod')
    # Remove pin_factory argument if using standard RPi.GPIO/lgpio
    try:
        factory = PiGPIOFactory()
        servo = AngularServo(18, min_angle=-90, max_angle=90, pin_factory=factory)
    except Exception:
        # Fallback if pigpiod daemon isn't running
        servo = AngularServo(18, min_angle=-90, max_angle=90)

    last_angle = None

    try:
        while shared_state["running"]:
            target_angle = shared_state["servo_angle"]
            if target_angle != last_angle:
                servo.angle = target_angle
                last_angle = target_angle
            time.sleep(0.02) # 50Hz update loop
    finally:
        servo.detach()

# --- FLASK WEB SERVER (MAIN PROCESS) ---
app = Flask(__name__)
shared_state = None # Will be initialized in __main__

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head><title>PiCamera2 + Servo Control</title></head>
<body style="font-family: sans-serif; text-align: center;">
    <h2>Live OpenCV Stream & Servo Control</h2>
    <img src="/video_feed" width="640" height="480" style="border: 1px solid #ccc;"/><br><br>
    <input type="range" min="-90" max="90" value="0" id="slider" oninput="updateServo(this.value)">
    <p>Angle: <span id="angle_val">0</span>°</p>

    <script>
        function updateServo(val) {
            document.getElementById('angle_val').innerText = val;
            fetch('/set_servo?angle=' + val);
        }
    </script>
</body>
</html>
"""

def generate_frames():
    while True:
        frame = shared_state.get("frame")
        if frame is not None:
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')
        time.sleep(0.03) # ~30 FPS stream limit

@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE)

@app.route('/video_feed')
def video_feed():
    return Response(generate_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/set_servo')
def set_servo():
    angle = request.args.get('angle', default=0, type=int)
    # Clamp angle between -90 and 90
    shared_state["servo_angle"] = max(-90, min(90, angle))
    return ("", 204)

if __name__ == '__main__':
    # 'spawn' or 'forkserver' is safer with hardware libraries, though 'fork' works on Linux
    manager = mp.Manager()
    shared_state = manager.dict({
        "running": True,
        "servo_angle": 0,
        "frame": None
    })

    cam_proc = mp.Process(target=camera_worker, args=(shared_state,))
    servo_proc = mp.Process(target=servo_worker, args=(shared_state,))

    cam_proc.start()
    servo_proc.start()

    try:
        # threaded=True allows multiple clients or simultaneous video + slider requests
        # use_reloader=False is CRITICAL so Flask doesn't spawn duplicate hardware processes
        app.run(host='0.0.0.0', port=5000, threaded=True, use_reloader=False)
    finally:
        shared_state["running"] = False
        cam_proc.join()
        servo_proc.join()
