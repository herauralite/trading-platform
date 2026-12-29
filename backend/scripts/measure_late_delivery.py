"""How late can a request reach the server after its client gave up or was killed? Linux only, loopback only.

    sudo unshare -n python scripts/measure_late_delivery.py [--without-limit]

Needs iptables and its own network namespace, so it cannot touch any real connection. A local server answers one
request. Then packets to it are dropped, the client sends another one and is cancelled or killed, and after a while
packets flow again. The kernel keeps resending what it was given, until TCP_USER_TIMEOUT if that is set.
"""
import asyncio
import fcntl
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import time

PORT = 18080
DROP = ["OUTPUT", "-p", "tcp", "--dport", str(PORT), "-j", "DROP"]
CLIENT = """
import asyncio, httpx, sys
from app.services.matchtrader_api.client import direct_transport
async def main():
    transport = httpx.AsyncHTTPTransport() if sys.argv[2] == "without" else direct_transport()
    async with httpx.AsyncClient(transport=transport, timeout=3) as http:
        await http.get("http://127.0.0.1:18080/first")
        print("ready", flush=True)
        sys.stdin.readline()
        late = asyncio.create_task(http.get("http://127.0.0.1:18080/late"))
        await asyncio.sleep(0.3)
        if sys.argv[1] == "cancelled":
            late.cancel()
            await asyncio.wait({late})
        print("given up", flush=True)
        await asyncio.sleep(600)
asyncio.run(main())
"""


def loopback_up():
    if len(open("/proc/net/dev").read().splitlines()) != 3:
        sys.exit("Run this in its own network namespace: sudo unshare -n python ...")
    with socket.socket() as s:
        fcntl.ioctl(s, 0x8914, struct.pack("16sH14s", b"lo", 0x41, b""))      # SIOCSIFFLAGS, up and running


async def measure(how, down, limit):
    arrived = {}

    async def serve(reader, writer):
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                arrived[head.split()[1]] = time.monotonic()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
        except (asyncio.IncompleteReadError, OSError):
            pass

    server = await asyncio.start_server(serve, "127.0.0.1", PORT)
    client = await asyncio.create_subprocess_exec(sys.executable, "-c", CLIENT, how, limit, stdin=-1, stdout=-1,
                                                  cwd=Path(__file__).parents[1])
    await client.stdout.readline()
    subprocess.run(["iptables", "-A", *DROP], check=True)
    try:
        client.stdin.write(b"\n")
        await client.stdout.readline()
        if how == "killed":
            client.send_signal(signal.SIGKILL)
            await client.wait()
        gone = time.monotonic()
        await asyncio.sleep(down)
    finally:
        subprocess.run(["iptables", "-D", *DROP], check=True)
    while b"/late" not in arrived and time.monotonic() < gone + down * 2.5 + 5:
        await asyncio.sleep(0.2)
    late = f"arrived {arrived[b'/late'] - gone:.1f} s later" if b"/late" in arrived else "never arrived"
    print(f"{how}, network down {down} s, {limit} the limit: {late}", flush=True)
    if client.returncode is None:
        client.kill()
        await client.wait()
    server.close()


async def main():
    limit = "without" if "--without-limit" in sys.argv else "with"
    for down in (4, 22, 40):
        for how in ("cancelled", "killed"):
            await measure(how, down, limit)


if __name__ == "__main__":
    loopback_up()
    asyncio.run(main())
