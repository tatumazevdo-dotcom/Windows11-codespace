"""receiver.py mapping + socket path with vgamepad mocked. Run: python3 tests/test_receiver.py"""
import socket, struct, sys, threading, time, types
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "oem"))
import receiver as R

calls = []
class FakeGP:
    def __init__(self): self.buttons = 0; self.lt = self.rt = 0; self.l = self.r = (0, 0)
    def reset(self): self.buttons = 0
    def update(self): calls.append((self.buttons, self.lt, self.rt, self.l, self.r))
    def press_button(self, button): self.buttons |= button
    def release_button(self, button): self.buttons &= ~button
    def left_trigger(self, value): assert 0 <= value <= 255; self.lt = value
    def right_trigger(self, value): assert 0 <= value <= 255; self.rt = value
    def left_joystick(self, x_value, y_value): assert -32768 <= x_value <= 32767 and -32768 <= y_value <= 32767; self.l = (x_value, y_value)
    def right_joystick(self, x_value, y_value): self.r = (x_value, y_value)
vg = types.SimpleNamespace(VX360Gamepad=FakeGP)

def frame(btns, lt=0, rt=0, lx=0, ly=0, rx=0, ry=0):
    m = 0
    for b in btns: m |= 1 << b
    return R.FRAME.pack(0x50, m, lt, rt, lx, ly, rx, ry)

X = R.XUSB
# Every standard button index -> expected XInput bit (Xbox Series X|S labels)
expect = {0: X["A"], 1: X["B"], 2: X["X"], 3: X["Y"], 4: X["LEFT_SHOULDER"], 5: X["RIGHT_SHOULDER"],
          8: X["BACK"], 9: X["START"], 10: X["LEFT_THUMB"], 11: X["RIGHT_THUMB"],
          12: X["DPAD_UP"], 13: X["DPAD_DOWN"], 14: X["DPAD_LEFT"], 15: X["DPAD_RIGHT"], 16: X["GUIDE"]}
for i, bit in expect.items():
    assert R.map_frame(frame([i]))["buttons"] == bit, i
assert R.map_frame(frame([6, 7]))["buttons"] == 0          # triggers are analog only
assert R.map_frame(frame([17]))["buttons"] == 0            # Share: ignored
assert R.map_frame(frame(range(18)))["buttons"] == sum(expect.values())
print("ok  all 17 standard buttons map to XInput; triggers-as-buttons and Share ignored")

s = R.map_frame(frame([], lt=128, rt=255, lx=-32767, ly=-32767, rx=32767, ry=32767))
assert (s["lt"], s["rt"]) == (128, 255)
assert (s["lx"], s["ly"]) == (-32767, 32767)                # stick up in browser = +Y in XInput
assert (s["rx"], s["ry"]) == (32767, -32767)
print("ok  analog triggers kept, stick Y inverted for XInput")

pad = R.Pad(vg)
pad.apply(R.map_frame(frame([0, 12], lt=200))); assert pad.gp.buttons == X["A"] | X["DPAD_UP"] and pad.gp.lt == 200
pad.apply(R.map_frame(frame([1]))); assert pad.gp.buttons == X["B"] and pad.gp.lt == 0
pad.apply(R.NEUTRAL); assert pad.gp.buttons == 0
print("ok  press/release diffs applied to vgamepad")

# Socket path: split frames, junk byte, then idle timeout releases everything
a, b = socket.socketpair()
pad2 = R.Pad(vg); got = []
def on_frame(s): pad2.apply(s); got.append(s["buttons"])
def on_idle(): pad2.apply(R.NEUTRAL); got.append("idle")
t = threading.Thread(target=R.read_frames, args=(b, on_frame, on_idle), daemon=True); t.start()
f = frame([0]); a.sendall(b"\x00\x01" + f[:5]); time.sleep(0.05); a.sendall(f[5:] + frame([3]))
time.sleep(R.TIMEOUT_S + 0.6)
a.close(); t.join(2)
assert got[:2] == [X["A"], X["Y"]] and got[2] == "idle" and pad2.gp.buttons == 0, got
print("ok  stream resync, split frames, idle timeout -> neutral")
