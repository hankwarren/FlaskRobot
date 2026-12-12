from picamera2 import Picamera2
import cv2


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
