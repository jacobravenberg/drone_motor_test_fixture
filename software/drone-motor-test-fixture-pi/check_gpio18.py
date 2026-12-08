"""Send a brief scope-test signal on BCM18 with the ESC physically disconnected."""
import fcntl
from pathlib import Path
import tempfile
import time


def main():
    answer = input("Close the fixture app and unplug the ESC signal lead from the Pi. "
                   "Type DISCONNECTED to confirm: ")
    if answer.strip() != "DISCONNECTED":
        return

    lock_path = Path(tempfile.gettempdir()) / "drone-motor-test-fixture-hardware.lock"
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Close the fixture window before running the scope test.")

        import pigpio
        pi = pigpio.pi("127.0.0.1")
        if not pi.connected:
            raise SystemExit("Could not connect to local pigpiod.")
        try:
            if pi.set_servo_pulsewidth(18, 1000) != 0:
                raise RuntimeError("pigpiod rejected the test pulse")
            pulse = pi.get_servo_pulsewidth(18)
            print(f"Daemon reports {pulse} us on BCM18. Scope physical pin 12 "
                  "relative to pin 14 for the next 10 seconds.", flush=True)
            time.sleep(10)
        finally:
            try:
                if pi.set_servo_pulsewidth(18, 0) != 0:
                    raise RuntimeError("PWM stop failed. Shut down and power off the Pi before reconnecting.")
                print("Test PWM turned off.", flush=True)
            finally:
                pi.stop()


if __name__ == "__main__":
    main()
