import time
from adafruit_servokit import ServoKit
import multiprocessing as mp

def servo_worker(servo_queue, stop_event):
    kit = ServoKit(channels=16)

    try:
        while not stop_event.is_set():
            try:
                # no timeout needed, just wait for something to happen
                # expect a json thing: { "servo":: <n>, "angle": <angle> }
                angle = servo_queue.get()

                kit.servo[0].angle = max(0, min(180, angle))  # Clamp between 0 and 180
            except mp.queues.Empty:
                continue
    finally:
        kit.servo[0].angle = 90  # Reset to neutral position on exit    
