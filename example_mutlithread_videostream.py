import threading
import time
import cv2
from flask import Flask, Response, render_template_string

app = Flask(__name__)

class VideoCamera:
    """Reads frames from the camera in a dedicated background thread."""
    def __init__(self, src=0):
        self.video = cv2.VideoCapture(src)
        self.lock = threading.Lock()
        self.frame = None
        self.running = True
        
        # Start the background frame-grabbing thread
        self.thread = threading.Thread(target=self._update, daemon=True)
        self.thread.start()

    def _update(self):
        while self.running:
            success, image = self.video.read()
            if success:
                # Encode the frame as JPEG once so all clients share the work
                ret, jpeg = cv2.imencode('.jpg', image)
                if ret:
                    with self.lock:
                        self.frame = jpeg.tobytes()
            time.sleep(0.01)  # Prevent 100% CPU usage

    def get_frame(self):
        with self.lock:
            return self.frame

    def __del__(self):
        self.running = False
        self.video.release()

# Initialize the camera globally so all Flask threads share one hardware instance
camera = VideoCamera(0)  # Use 0 for webcam, or replace with 'video.mp4'

def generate_frames():
    """Generator function that yields MJPEG frames to each connected client."""
    while True:
        frame = camera.get_frame()
        if frame is not None:
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')
        time.sleep(0.03)  # Cap stream at ~30 FPS per client

@app.route('/')
def index():
    # Simple HTML page embedding the stream
    return render_template_string("""
        <html>
            <head><title>Multithreaded Video Stream</title></head>
            <body>
                <h1>Live Stream</h1>
                <img src="{{ url_for('video_feed') }}" width="640" height="480" />
                <p>Open this page in multiple tabs to test concurrency.</p>
            </body>
        </html>
    """)

@app.route('/video_feed')
def video_feed():
    # Each client gets their own thread running this generator
    return Response(
        generate_frames(),
        mimetype='multipart/x-mixed-replace; boundary=frame'
    )

if __name__ == '__main__':
    # threaded=True is default in modern Flask, explicitly set here for clarity
    app.run(host='0.0.0.0', port=5000, threaded=True)
