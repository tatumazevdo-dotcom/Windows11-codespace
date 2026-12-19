"""Pad bridge receiver (runs inside Windows).

Listens on TCP 8765 for 15-byte frames from the codespace pad bridge and
drives a virtual Xbox 360 controller through ViGEmBus (vgamepad), so games
see a normal XInput pad.

Frame: <BIBBhhhh  magic 0x50, standard-gamepad button bitmask, LT, RT (0..255),
LX, LY, RX, RY (-32767..32767, Gamepad API signs: +Y is down).
"""

import logging
import os
import socket
import struct
import sys
import threading
import time

PORT = int(os.environ.get("PADBRIDGE_PORT", "8765"))
TIMEOUT_S = 1.5  # no frame for this long -> release everything
FRAME = struct.Struct("<BIBBhhhh")
MAGIC = 0x50

# XInput (XUSB) button bits, same values as vgamepad.XUSB_BUTTON.
XUSB = {
    "DPAD_UP": 0x0001, "DPAD_DOWN": 0x0002, "DPAD_LEFT": 0x0004, "DPAD_RIGHT": 0x0008,
    "START": 0x0010, "BACK": 0x0020, "LEFT_THUMB": 0x0040, "RIGHT_THUMB": 0x0080,
    "LEFT_SHOULDER": 0x0100, "RIGHT_SHOULDER": 0x0200, "GUIDE": 0x0400,
    "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000,
}

# W3C "standard" gamepad button index -> XInput button.
# 6/7 (triggers) are analog and handled separately; 17 (Share on Xbox Series
# X|S) has no XInput equivalent and is ignored.
STD_TO_XUSB = {
    0: XUSB["A"], 1: XUSB["B"], 2: XUSB["X"], 3: XUSB["Y"],
    4: XUSB["LEFT_SHOULDER"], 5: XUSB["RIGHT_SHOULDER"],
    8: XUSB["BACK"],           # View
    9: XUSB["START"],          # Menu
    10: XUSB["LEFT_THUMB"], 11: XUSB["RIGHT_THUMB"],
    12: XUSB["DPAD_UP"], 13: XUSB["DPAD_DOWN"], 14: XUSB["DPAD_LEFT"], 15: XUSB["DPAD_RIGHT"],
    16: XUSB["GUIDE"],         # Xbox button
}


def _axis(v):
    return max(-32768, min(32767, int(v)))


def map_frame(data):
    """bytes -> dict(buttons=xusb mask, lt, rt, lx, ly, rx, ry) in XInput terms."""
    magic, std, lt, rt, lx, ly, rx, ry = FRAME.unpack(data)
    if magic != MAGIC:
        raise ValueError("bad magic")
    mask = 0
    for idx, bit in STD_TO_XUSB.items():
        if std & (1 << idx):
            mask |= bit
    return {
        "buttons": mask, "lt": lt, "rt": rt,
        "lx": _axis(lx), "ly": _axis(-ly),   # XInput: +Y is up
        "rx": _axis(rx), "ry": _axis(-ry),
    }


NEUTRAL = {"buttons": 0, "lt": 0, "rt": 0, "lx": 0, "ly": 0, "rx": 0, "ry": 0}


class Pad:
    """Thin wrapper over vgamepad.VX360Gamepad using only its public API."""

    def __init__(self, vg):
        self.vg = vg
        self.gp = vg.VX360Gamepad()
        self.state = dict(NEUTRAL)
        self.gp.reset()
        self.gp.update()

    def apply(self, s):
        old = self.state["buttons"]
        new = s["buttons"]
        for bit in XUSB.values():
            if (new & bit) and not (old & bit):
                self.gp.press_button(button=bit)
            elif (old & bit) and not (new & bit):
                self.gp.release_button(button=bit)
        self.gp.left_trigger(value=s["lt"])
        self.gp.right_trigger(value=s["rt"])
        self.gp.left_joystick(x_value=s["lx"], y_value=s["ly"])
        self.gp.right_joystick(x_value=s["rx"], y_value=s["ry"])
        self.gp.update()
        self.state = dict(s)


def read_frames(conn, on_frame, on_idle):
    """Read frames from a socket, resyncing on the magic byte."""
    buf = b""
    conn.settimeout(0.25)
    last = time.monotonic()
    idle_sent = False
    while True:
        try:
            chunk = conn.recv(4096)
            if not chunk:
                return
            buf += chunk
        except socket.timeout:
            pass
        while len(buf) >= FRAME.size:
            if buf[0] != MAGIC:
                j = buf.find(bytes([MAGIC]), 1)
                buf = buf[j:] if j != -1 else b""
                continue
            frame, buf = buf[:FRAME.size], buf[FRAME.size:]
            on_frame(map_frame(frame))
            last = time.monotonic()
            idle_sent = False
        if not idle_sent and time.monotonic() - last > TIMEOUT_S:
            on_idle()
            idle_sent = True


def load_vgamepad():
    while True:
        try:
            import vgamepad  # noqa: WPS433
            pad = Pad(vgamepad)
            logging.info("virtual Xbox 360 controller ready")
            return pad
        except Exception as e:  # noqa: BLE001 - driver may still be installing
            logging.warning("vgamepad not ready (%s); retrying in 10 s", e)
            time.sleep(10)


def serve():
    pad = load_vgamepad()
    lock = threading.Lock()

    def on_frame(s):
        with lock:
            pad.apply(s)

    def on_idle():
        with lock:
            pad.apply(NEUTRAL)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", PORT))
    srv.listen(4)
    logging.info("listening on TCP %s", PORT)
    while True:
        conn, addr = srv.accept()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        logging.info("bridge connected from %s", addr)

        def handle(c=conn):
            try:
                read_frames(c, on_frame, on_idle)
            except Exception as e:  # noqa: BLE001
                logging.info("connection ended: %s", e)
            finally:
                c.close()
                on_idle()

        threading.Thread(target=handle, daemon=True).start()


if __name__ == "__main__":
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "receiver.log")
    logging.basicConfig(filename=log_path, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    # Only one copy at a time (scheduled task + manual start).
    lock_sock = socket.socket()
    try:
        lock_sock.bind(("127.0.0.1", PORT + 1))
    except OSError:
        sys.exit(0)
    while True:
        try:
            serve()
        except Exception:  # noqa: BLE001
            logging.exception("receiver crashed; restarting in 5 s")
            time.sleep(5)
