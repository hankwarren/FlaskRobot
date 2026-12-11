from gpiozero import AngularServo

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