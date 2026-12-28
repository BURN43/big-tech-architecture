#!/usr/bin/env python3
"""Waits until local example servers accept connections. Usage: python3 wait_port.py PORT [PORT ...]   Exit 0 = all up, 2 = not within 15 s.
A fixed pause is too short on a busy computer and makes a test fail by chance."""
import socket, sys, time


def wait_port(port, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return True
        except OSError:
            time.sleep(0.05)
    return False


if __name__ == "__main__":
    down = [p for p in sys.argv[1:] if not wait_port(int(p))]
    if down:
        print("example server not started on port " + ", ".join(down), file=sys.stderr)
    sys.exit(2 if down else 0)
