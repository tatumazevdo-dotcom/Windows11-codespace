"""Sandbox tests: proxy against a mock viewer + mock Windows receiver.
Run: python3 tests/test_bridge.py   (needs aiohttp)"""
import asyncio, os, socket, struct, sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "padbridge")); sys.path.insert(0, str(ROOT / "oem"))
import aiohttp
from aiohttp import web

def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

UP, VM, PX = free_port(), free_port(), free_port()
os.environ.update(UPSTREAM=f"http://127.0.0.1:{UP}", VM_HOST="127.0.0.1", VM_PORT=str(VM))
import proxy  # noqa: E402

HTML = b"<!DOCTYPE html><html><head><title>noVNC</title></head><body><div id=screen></div></body></html>"

async def mock_upstream():
    async def index(r):
        return web.Response(body=HTML, content_type="text/html")
    async def asset(r):
        return web.Response(body=b"x" * 200000, content_type="application/javascript")
    async def websockify(r):
        ws = web.WebSocketResponse(protocols=("binary",)); await ws.prepare(r)
        async for m in ws:
            if m.type == aiohttp.WSMsgType.BINARY: await ws.send_bytes(b"echo:" + m.data)
        return ws
    app = web.Application()
    app.router.add_get("/", index); app.router.add_get("/core/rfb.js", asset)
    app.router.add_get("/websockify", websockify)
    run = web.AppRunner(app); await run.setup(); await web.TCPSite(run, "127.0.0.1", UP).start()
    return run

received = []
async def mock_vm():
    async def h(reader, writer):
        while True:
            d = await reader.read(4096)
            if not d: break
            received.append(d)
    return await asyncio.start_server(h, "127.0.0.1", VM)

async def main():
    up = await mock_upstream(); vm = await mock_vm()
    run = web.AppRunner(proxy.make_app()); await run.setup()
    await web.TCPSite(run, "127.0.0.1", PX).start()
    base = f"http://127.0.0.1:{PX}"
    async with aiohttp.ClientSession() as s:
        # 1. HTML injection
        async with s.get(base + "/") as r:
            body = await r.read()
            assert r.status == 200 and b'<script src="/__pad/pad.js"></script></body>' in body, body
            assert int(r.headers["Content-Length"]) == len(body)
        print("ok  html injected before </body>")
        # 2. non-HTML passes through untouched
        async with s.get(base + "/core/rfb.js") as r:
            b = await r.read(); assert b == b"x" * 200000 and b"pad.js" not in b
        print("ok  assets streamed unchanged (200 kB)")
        # 3. pad.js served
        async with s.get(base + "/__pad/pad.js") as r:
            assert r.status == 200 and "getGamepads" in await r.text()
        print("ok  /__pad/pad.js served")
        # 4. noVNC websocket proxied with subprotocol
        async with s.ws_connect(base.replace("http", "ws") + "/websockify", protocols=["binary"]) as ws:
            assert ws.protocol == "binary", ws.protocol
            await ws.send_bytes(b"\x01\x02"); m = await ws.receive(timeout=3)
            assert m.data == b"echo:\x01\x02", m
        print("ok  /websockify relayed both ways, subprotocol 'binary' kept")
        # 5. /pad -> TCP relay
        await asyncio.sleep(2.5)  # let VMLink connect
        frame = proxy.FRAME.pack(0x50, (1 << 0) | (1 << 12), 255, 10, 32767, -32767, 0, 100)
        async with s.ws_connect(base.replace("http", "ws") + "/pad") as ws:
            st = json.loads((await ws.receive(timeout=3)).data)
            assert st == {"vm": True}, st
            await ws.send_bytes(frame)
            await ws.send_bytes(b"garbage")          # dropped
            await asyncio.sleep(0.3)
        await asyncio.sleep(0.3)
        data = b"".join(received)
        assert data == frame + proxy.NEUTRAL, data
        print("ok  /pad frame relayed to VM TCP, junk dropped, neutral frame sent on disconnect")
    # 6. upstream down -> friendly 502
    await up.cleanup()
    async with aiohttp.ClientSession() as s:
        async with s.get(base + "/") as r:
            assert r.status == 502 and "still starting" in await r.text()
    print("ok  upstream down -> retrying 502 page")
    await run.cleanup(); vm.close()

asyncio.run(main())
