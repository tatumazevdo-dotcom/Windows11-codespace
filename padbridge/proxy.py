"""Pad bridge: phone controller -> Windows VM.

Reverse-proxies the dockurr web viewer (HTTP + noVNC websockets), injects
pad.js into every HTML page, takes controller frames from the browser on the
/pad websocket and relays them over TCP to receiver.py inside Windows.

Frame (15 bytes, little endian), same on /pad and on the TCP link:
    B   magic 0x50 ('P')
    I   buttons bitmask, bit i = W3C "standard" gamepad button i (0..16)
    B   left trigger 0..255
    B   right trigger 0..255
    hhhh left x, left y, right x, right y  (-32767..32767, Gamepad API signs:
         y is +down; the receiver flips it for XInput)
"""

import asyncio
import json
import logging
import os
import struct
import time
from pathlib import Path

import aiohttp
from aiohttp import web, WSMsgType

UPSTREAM = os.environ.get("UPSTREAM", "http://windows:8006").rstrip("/")
VM_HOST = os.environ.get("VM_HOST", "windows")
VM_PORT = int(os.environ.get("VM_PORT", "8765"))
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8080"))

FRAME = struct.Struct("<BIBBhhhh")
MAGIC = 0x50
NEUTRAL = FRAME.pack(MAGIC, 0, 0, 0, 0, 0, 0, 0)
SCRIPT_TAG = b'<script src="/__pad/pad.js"></script>'
PAD_JS = Path(__file__).with_name("pad.js")

HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length",
    "content-encoding", "host",
}

log = logging.getLogger("padbridge")


def inject(html: bytes) -> bytes:
    """Put the pad script into an HTML document (once)."""
    if b"/__pad/pad.js" in html:
        return html
    low = html.lower()
    i = low.rfind(b"</body>")
    if i == -1:
        i = low.rfind(b"</html>")
    if i == -1:
        return html + SCRIPT_TAG
    return html[:i] + SCRIPT_TAG + html[i:]


class VMLink:
    """Keeps one TCP connection to the Windows receiver, reconnecting forever."""

    def __init__(self, host, port):
        self.host, self.port = host, port
        self.writer = None
        self.connected = False
        self.last_error = ""

    async def run(self):
        while True:
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port), timeout=5)
                sock = writer.get_extra_info("socket")
                if sock is not None:
                    import socket
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.writer, self.connected, self.last_error = writer, True, ""
                log.info("linked to Windows receiver %s:%s", self.host, self.port)
                # The receiver never talks back; read() returns b"" on close.
                while await reader.read(64):
                    pass
            except Exception as e:  # noqa: BLE001 - keep retrying on anything
                self.last_error = type(e).__name__
            if self.connected:
                log.info("Windows receiver link closed")
            self.writer, self.connected = None, False
            await asyncio.sleep(2)

    def send(self, frame: bytes):
        w = self.writer
        if w is None or w.is_closing():
            return False
        try:
            w.write(frame)
            return True
        except Exception:  # noqa: BLE001
            return False


async def pad_ws(request):
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1024)
    await ws.prepare(request)
    link: VMLink = request.app["vm"]
    request.app["clients"].add(ws)
    last_status = 0.0
    try:
        await ws.send_str(json.dumps({"vm": link.connected}))
        async for msg in ws:
            if msg.type == WSMsgType.BINARY:
                data = msg.data
                if len(data) == FRAME.size and data[0] == MAGIC:
                    link.send(data)
            now = time.monotonic()
            if now - last_status > 1.0:
                last_status = now
                await ws.send_str(json.dumps({"vm": link.connected}))
    finally:
        request.app["clients"].discard(ws)
        link.send(NEUTRAL)  # never leave buttons stuck down
    return ws


async def pad_js(request):
    return web.Response(body=PAD_JS.read_bytes(), content_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


def fwd_headers(request):
    h = {k: v for k, v in request.headers.items() if k.lower() not in HOP}
    h["Accept-Encoding"] = "identity"  # so HTML can be rewritten
    return h


async def proxy_ws(request):
    path = request.rel_url.path_qs
    url = UPSTREAM.replace("http", "ws", 1) + path
    protocols = [p.strip() for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()]
    session: aiohttp.ClientSession = request.app["session"]
    try:
        up = await session.ws_connect(url, protocols=protocols, autoping=True, max_msg_size=0,
                                      compress=0)
    except Exception as e:  # noqa: BLE001
        log.warning("upstream ws %s failed: %s", path, e)
        return web.Response(status=502, text="Windows viewer not ready yet")
    down = web.WebSocketResponse(protocols=[up.protocol] if up.protocol else (),
                                 max_msg_size=0, autoping=True)
    await down.prepare(request)

    async def pump(src, dst):
        async for msg in src:
            if msg.type == WSMsgType.BINARY:
                await dst.send_bytes(msg.data)
            elif msg.type == WSMsgType.TEXT:
                await dst.send_str(msg.data)
            else:
                break

    tasks = [asyncio.create_task(pump(down, up)), asyncio.create_task(pump(up, down))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await up.close()
        await down.close()
    return down


async def proxy_http(request):
    if request.headers.get("Upgrade", "").lower() == "websocket":
        return await proxy_ws(request)
    session: aiohttp.ClientSession = request.app["session"]
    url = UPSTREAM + request.rel_url.path_qs
    body = await request.read() if request.can_read_body else None
    try:
        async with session.request(request.method, url, headers=fwd_headers(request),
                                   data=body, allow_redirects=False) as r:
            headers = {k: v for k, v in r.headers.items() if k.lower() not in HOP}
            ctype = r.headers.get("Content-Type", "")
            if "text/html" in ctype:
                data = inject(await r.read())
                headers["Cache-Control"] = "no-cache"
                return web.Response(status=r.status, body=data, headers=headers)
            resp = web.StreamResponse(status=r.status, headers=headers)
            await resp.prepare(request)
            async for chunk in r.content.iter_chunked(65536):
                await resp.write(chunk)
            await resp.write_eof()
            return resp
    except aiohttp.ClientError as e:
        return web.Response(status=502, content_type="text/html", text=(
            "<html><head><meta http-equiv='refresh' content='5'></head><body "
            "style='font-family:sans-serif;background:#111;color:#eee'>"
            f"<p>Windows is still starting ({type(e).__name__}). This page retries every 5 seconds.</p>"
            "</body></html>"))


async def on_startup(app):
    app["session"] = aiohttp.ClientSession(auto_decompress=False,
                                           timeout=aiohttp.ClientTimeout(total=None, sock_connect=10))
    app["clients"] = set()
    app["vm"] = VMLink(VM_HOST, VM_PORT)
    app["vm_task"] = asyncio.create_task(app["vm"].run())


async def on_cleanup(app):
    app["vm_task"].cancel()
    await app["session"].close()


def make_app():
    app = web.Application(client_max_size=64 * 1024 * 1024)
    app.router.add_get("/pad", pad_ws)
    app.router.add_get("/__pad/pad.js", pad_js)
    app.router.add_route("*", "/{tail:.*}", proxy_http)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    log.info("pad bridge on :%s -> viewer %s, receiver %s:%s", LISTEN_PORT, UPSTREAM, VM_HOST, VM_PORT)
    web.run_app(make_app(), port=LISTEN_PORT, print=None)
