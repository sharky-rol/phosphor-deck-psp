# Dump the native 480x272 PSP framebuffer from a live PPSSPP via the
# WebSocket debugger (memory.read returns base64 fragmented across frames,
# so accumulate until the JSON closes). Usage:
#   python tools/qa/fb_dump.py <out.png> [vram_off=0x88000]
import base64
import json
import sys
import time

sys.path.insert(0, __file__.rsplit("\\", 2)[0])
from wsdbg import connect, send, recv  # noqa: E402


def read_bytes(s, addr, size, timeout=90.0):
    # drain backlog (version reply, input.analog broadcasts) so the
    # accumulated buffer holds ONLY this response's fragments
    t0 = time.time()
    while time.time() - t0 < 4:
        try:
            recv(s, 1.0)
        except Exception:
            pass
    send(s, {"event": "memory.read", "address": addr, "size": size, "ticket": 42})
    acc = ""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            acc += recv(s, min(15, timeout - (time.time() - t0)))
        except Exception:
            if time.time() - t0 >= timeout:
                break
            continue   # frame-level timeouts are normal mid-transfer
        try:
            j = json.loads(acc.strip())
        except Exception:
            continue
        if j.get("ticket") == 42:
            return j
    return None


def main():
    out = sys.argv[1]
    off = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x88000
    s = connect()
    send(s, {"event": "version", "ticket": 0})
    j = read_bytes(s, 0x04000000 + off, 512 * 272 * 4)
    s.close()
    if not j or "base64" not in j:
        print("FAILED:", (j or {}).get("message"))
        return
    data = base64.b64decode(j["base64"])
    print("got", len(data), "bytes")
    from PIL import Image
    img = Image.frombytes("RGBA", (512, 272), data, "raw")
    img = img.crop((0, 0, 480, 272)).resize((960, 544), Image.NEAREST)
    img.save(out)
    print("wrote", out)


if __name__ == "__main__":
    main()
