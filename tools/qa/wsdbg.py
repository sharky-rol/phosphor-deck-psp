# Minimal WebSocket client (stdlib only) for PPSSPP's debugger API.
# Usage: python wsdbg.py <event-json> [more-event-jsons...]
import socket, struct, os, base64, json, sys, time

def connect(port=19620):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    key = base64.b64encode(os.urandom(16)).decode()
    req = ("GET /debugger HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\n"
           "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n"
           "Sec-WebSocket-Protocol: debugger.ppsspp.org\r\n\r\n" % (port, key))
    s.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        d = s.recv(4096)
        if not d: raise RuntimeError("handshake closed: %r" % buf[:200])
        buf += d
    return s

def _send_frame(s, opcode, data):
    hdr = bytearray([0x80 | opcode])
    mask = os.urandom(4)
    n = len(data)
    if n < 126: hdr.append(0x80 | n)
    elif n < 65536: hdr += bytearray([0x80 | 126]) + struct.pack(">H", n)
    else: hdr += bytearray([0x80 | 127]) + struct.pack(">Q", n)
    hdr += mask
    s.sendall(bytes(hdr) + bytes(b ^ mask[i & 3] for i, b in enumerate(data)))

def send(s, obj):
    _send_frame(s, 1, json.dumps(obj).encode())

def recv(s, timeout=2.0):
    s.settimeout(timeout)
    def rd(n):
        b = b""
        while len(b) < n:
            d = s.recv(n - len(b))
            if not d: raise RuntimeError("closed")
            b += d
        return b
    message = None
    while True:
        b0, b1 = rd(2)
        ln = b1 & 0x7f
        if ln == 126: ln = struct.unpack(">H", rd(2))[0]
        elif ln == 127: ln = struct.unpack(">Q", rd(8))[0]
        mask = rd(4) if b1 & 0x80 else None
        data = rd(ln)
        if mask: data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        op = b0 & 15
        if op == 8: raise RuntimeError('debugger closed')
        if op == 9: _send_frame(s, 10, data); continue
        if op == 10: continue
        if op == 1 and message is None: message = bytearray(data)
        elif op == 0 and message is not None: message.extend(data)
        else: raise RuntimeError(f'unexpected debugger frame {b0:#x}')
        if b0 & 0x80: return message.decode(errors='replace')

def main():
    events = sys.argv[1:]
    s = connect()
    send(s, {"event": "version", "ticket": 0})
    print("version:", await_ticket(s, 0), flush=True)
    for i, e in enumerate(events):
        obj = json.loads(e)
        obj["ticket"] = i + 1
        send(s, obj)
        try:
            print(e, "->", await_ticket(s, i + 1), flush=True)
        except Exception as ex:
            print(e, "-> ERR", ex, flush=True)
    s.close()

def await_ticket(s, ticket, timeout=4.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            raw = recv(s, timeout - (time.time() - t0))
        except Exception:
            break
        try:
            j = json.loads(raw)
        except Exception:
            continue
        if j.get("ticket") == ticket:
            return raw
    return "TIMEOUT waiting for ticket %s" % ticket

if __name__ == "__main__":
    main()
