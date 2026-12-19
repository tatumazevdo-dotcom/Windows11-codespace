// node tests/test_padjs.js : browser-side normalization (Xbox Series X|S standard + raw fallback)
const assert = require("assert");
const { normalize, pack, hatToDpad } = require("../padbridge/pad.js");
const B = (n, pressed = []) => Array.from({ length: n }, (_, i) => ({ pressed: pressed.includes(i), value: pressed.includes(i) ? 1 : 0 }));

// Xbox Series X|S on Android Chrome: mapping "standard", 17 buttons + Share at 17
let btns = B(18, [0, 16, 17]); btns[6] = { pressed: false, value: 0.4 }; btns[7] = { pressed: true, value: 1 };
let s = normalize({ mapping: "standard", buttons: btns, axes: [0.5, -1, 0, 1] }, {});
assert.strictEqual(s.layout, "standard");
assert.strictEqual(s.buttons, (1 << 0) | (1 << 7) | (1 << 16));   // A, RT(button), Xbox; Share dropped
assert.strictEqual(s.lt, 102); assert.strictEqual(s.rt, 255);
assert.deepStrictEqual([s.lx, s.ly, s.rx, s.ry], [16384, -32767, 0, 32767]);
console.log("ok  standard: buttons, analog triggers, sticks; Share (17) ignored");

// Raw fallback (xpad order): View=6, Menu=7, Xbox=8, LS=9, RS=10; triggers on axes 2/5 resting at -1
let mem = {};
s = normalize({ mapping: "", buttons: B(11, [1, 6, 7, 8, 9]), axes: [0, 0, -1, 0, 0, -1, 0, 0] }, mem);
assert.strictEqual(s.layout, "raw");
assert.strictEqual(s.buttons, (1 << 1) | (1 << 8) | (1 << 9) | (1 << 16) | (1 << 10));
assert.strictEqual(s.lt, 0); assert.strictEqual(s.rt, 0);
s = normalize({ mapping: "", buttons: B(11), axes: [0, 0, 1, 0.2, -0.3, 0, -1, 1] }, mem);
assert.strictEqual(s.lt, 255); assert.strictEqual(s.rt, 128);
assert.ok(s.buttons & (1 << 14) && s.buttons & (1 << 13));        // dpad left + down from axes 6/7
assert.deepStrictEqual([s.rx, s.ry], [6553, -9830]);
console.log("ok  raw fallback: button remap, -1..1 triggers, axis dpad, right stick on axes 3/4");

// Raw with 0..1 triggers (never below 0): resting 0 must stay 0
mem = {};
s = normalize({ mapping: "", buttons: B(11), axes: [0, 0, 0, 0, 0, 0.5, 0, 0] }, mem);
assert.strictEqual(s.lt, 0); assert.strictEqual(s.rt, 128);
console.log("ok  raw fallback: 0..1 trigger range detected");

// Hat switch on axis 9
assert.deepStrictEqual(hatToDpad(-1), { up: true, down: false, left: false, right: false });
assert.deepStrictEqual(hatToDpad(-1 + 2 / 7 * 2), { up: false, down: false, left: false, right: true });
assert.deepStrictEqual(hatToDpad(1.2857), { up: false, down: false, left: false, right: false });
s = normalize({ mapping: "", buttons: B(11), axes: [0, 0, 0, 0, 0, 0, 0, 0, 0, -1 + 2 / 7 * 4] }, {});
assert.ok(s.buttons & (1 << 13));
console.log("ok  hat-switch dpad");

const buf = Buffer.from(pack({ buttons: 5, lt: 1, rt: 2, lx: -3, ly: 4, rx: 5, ry: -6 }));
assert.strictEqual(buf.length, 15); assert.strictEqual(buf[0], 0x50);
assert.strictEqual(buf.readUInt32LE(1), 5); assert.strictEqual(buf.readInt16LE(7), -3); assert.strictEqual(buf.readInt16LE(13), -6);
console.log("ok  15-byte frame layout matches proxy/receiver struct <BIBBhhhh");
