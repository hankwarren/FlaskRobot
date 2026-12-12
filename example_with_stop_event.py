import time
import cv2
import multiprocessing as mp
from flask import Flask, Response, render_template_string, request, jsonify
from picamera2 import Picamera2
from gpiozero import AngularServo

app = Flask(__name__)

# HTML template for testing stream and servo controls
HTML_PAGE = """
<!DOCTYPE html>
<html>
<head>
    <title>PiCamera2 + OpenCV + Servo Control</title>
    <style>
        body { font-family: sans-serif; text-align: center; background: #1e1e1e; color: white; }
        img { border: 2px solid #555; border-radius: 8px; max-width: 90%; }
        .controls { margin-top: 20px; }
        input[type=range] { width: 300px; }
    </style>
</head>
<body>
    <h2>Live OpenCV Stream & Servo Control</h2>
    <img src="{{ url_for('video_feed') }}" alt="Video Stream">
    <div class="controls">
        <label for="servoSlider">Servo Angle: <span id="angleVal">0</span>°</label><br>
        <input type="range" id="servoSlider" min="-90" max="90" value="0" oninput="updateServo(this.value)">
    </div>
    <script>
        function updateServo(angle) {
            document.getElementById('angleVal').innerText = angle;
            fetch('/set_servo', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({angle: parseInt(angle)})
            });
        }
    </script>
</body>
</html>
"""

# ---------------------------------------------------------
# WORKER 1: Camera & OpenCV Processing
# ---------------------------------------------------------
def camera_worker(frame_queue, stop_event):
    picam2 = Picamera2()
    config = picam2.create_video_configuration(main={"size": (640, 480), "format": "RGB888"})
    picam2.configure(config)
    picam2.start()

    try:
        while not stop_event.is_set():
            # Capture frame as numpy array (RGB)
            frame = picam2.capture_array()
            
            # Convert RGB to BGR for OpenCV
            frame_bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)

            # --- Example OpenCV Processing ---
            # Draw a crosshair in the center
            h, w, _ = frame_bgr.shape
            cv2.circle(frame_bgr, (w // 2, h // 2), 20, (0, 255, 0), 2)
            # ---------------------------------

            # Encode frame to JPEG to minimize Queue serialization overhead
            ret, buffer = cv2.imencode('.jpg', frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if not ret:
                continue

            # Keep only the latest frame in the queue to prevent latency buildup
            if frame_queue.full():
                try:
                    frame_queue.get_nowait()
                except mp.queues.Empty:
                    pass
            
            frame_queue.put(buffer.tobytes())
    finally:
        picam2.stop()
        picam2.close()

# ---------------------------------------------------------
# WORKER 2: Hardware Servo Control
# ---------------------------------------------------------
def servo_worker(servo_queue, stop_event):
    # Initialize servo on GPIO 18 (Adjust pin and pulse widths for your specific servo)
    servo = AngularServo(18, min_angle=-90, max_angle=90, min_pulse_width=0.0005, max_pulse_width=0.0025)
    servo.angle = 0

    try:
        while not stop_event.is_set():
            try:
                # Wait briefly for a new angle command
                angle = servo_queue.get(timeout=0.1)
                servo.angle = max(-90, min(90, angle))  # Clamp between -90 and 90
            except mp.queues.Empty:
                continue
    finally:
        servo.detach()

# ---------------------------------------------------------
# FLASK ROUTES (Main Process)
# ---------------------------------------------------------
def generate_mjpeg(frame_queue):
    while True:
        frame_bytes = frame_queue.get()
        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')

@app.route('/')
def index():
    return render_template_string(HTML_PAGE)

@app.route('/video_feed')
def video_feed():
    return Response(generate_mjpeg(app.config['FRAME_QUEUE']),
                    mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/set_servo', methods=['POST'])
def set_servo():
    data = request.get_json()
    angle = data.get('angle', 0)
    
    q = app.config['SERVO_QUEUE']
    # Flush older unexecuted commands so the servo moves to the most recent slider position
    while not q.empty():
        try:
            q.get_nowait()
        except mp.queues.Empty:
            break
            
    q.put(angle)
    return jsonify({"status": "ok", "angle": angle})

# ---------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------
if __name__ == '__main__':
    # 'spawn' or 'fork' (Linux defaults to fork, which works well here)
    frame_queue = mp.Queue(maxsize=2)
    servo_queue = mp.Queue(maxsize=5)
    stop_event = mp.Event()

    app.config['FRAME_QUEUE'] = frame_queue
    app.config['SERVO_QUEUE'] = servo_queue

    cam_proc = mp.Process(target=camera_worker, args=(frame_queue, stop_event), daemon=True)
    srv_proc = mp.Process(target=servo_worker, args=(servo_queue, stop_event), daemon=True)

    cam_proc.start()
    srv_proc.start()

    try:
        # IMPORTANT: use_reloader=False prevents Flask from spawning duplicate processes
        # and crashing with "Camera is already in use"
        app.run(host='0.0.0.0', port=5000, debug=False, use_reloader=False, threaded=True)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        cam_proc.join(timeout=2)
        srv_proc.join(timeout=2)
