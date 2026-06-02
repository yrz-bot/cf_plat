import argparse
import socket
import threading
import time


def parse_args():
    parser = argparse.ArgumentParser(description="TCP mock serial server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4001)
    parser.add_argument("--mode", choices=["echo", "fixed", "none", "motor"], default="echo")
    parser.add_argument("--response-hex", default="aa bb cc dd 01")
    parser.add_argument("--delay-ms", type=int, default=0)
    return parser.parse_args()


class MotorState:
    def __init__(self):
        self.axis = 1
        self.positions = {1: 0, 2: 0, 3: 0, 4: 0}
        self.busy_until = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0}

    def response(self, data):
        text = data.decode("ascii", errors="ignore")
        if not text.startswith("/1") or not text.endswith("\r"):
            return b"\xff/0\x22\x03\r\n\xff"
        if text == "/1?aS\r":
            busy = self.busy_mask()
            status = 0x20 if busy == 0 else 0x00
            return self.frame(status, str(busy).encode("ascii"))
        if text == "/1?0\r":
            return self.frame(0x20, str(self.positions.get(self.axis, 0)).encode("ascii"))
        if text.startswith("/1aM") and text.endswith("R\r") and len(text) == 7:
            self.axis = int(text[4])
            return self.frame(0x00)
        if "?0R" in text:
            return self.frame(0x23)
        self.apply(text)
        return self.frame(0x00)

    def busy_mask(self):
        now = time.time()
        mask = 0
        for axis, busy_until in self.busy_until.items():
            if busy_until > now:
                mask |= 1 << (axis - 1)
        return mask

    @staticmethod
    def frame(status, payload=b""):
        return b"\xff/0" + bytes([status]) + payload + b"\x03\r\n\xff"

    def apply(self, text):
        import re

        body = text[2:-1]
        if body.endswith("R"):
            body = body[:-1]
        axis = self.axis
        moved = set()
        index = 0
        while index < len(body):
            match = re.match(r"aM([1-5])", body[index:])
            if match:
                axis = int(match.group(1))
                self.axis = axis
                index += len(match.group(0))
                continue
            match = re.match(r"([ZABCE])(-?\d+)", body[index:])
            if match:
                command = match.group(1)
                value = int(match.group(2))
                if command == "Z":
                    self.positions[axis] = 0
                elif command in ("A", "B"):
                    self.positions[axis] = value
                elif command == "C":
                    self.positions[axis] = self.positions.get(axis, 0) + value
                elif command == "E":
                    self.positions[axis] = self.positions.get(axis, 0) - value
                moved.add(axis)
                index += len(match.group(0))
                continue
            match = re.match(r"W[1-5]", body[index:])
            if match:
                index += len(match.group(0))
                continue
            index += 1
        busy_until = time.time() + 0.35
        for axis in moved:
            self.busy_until[axis] = busy_until


def handle_client(conn, addr, args):
    motor = MotorState()
    with conn:
        print("client connected:", addr)
        while True:
            data = conn.recv(4096)
            if not data:
                break
            print("rx:", data.hex(" "))
            if args.mode == "none":
                continue
            if args.delay_ms:
                time.sleep(args.delay_ms / 1000.0)
            if args.mode == "motor":
                response = motor.response(data)
            else:
                response = data if args.mode == "echo" else bytes.fromhex(args.response_hex)
            conn.sendall(response)


def main():
    args = parse_args()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((args.host, args.port))
    sock.listen(20)
    print("mock serial server listening on {}:{}".format(args.host, args.port))
    try:
        while True:
            conn, addr = sock.accept()
            thread = threading.Thread(target=handle_client, args=(conn, addr, args))
            thread.daemon = True
            thread.start()
    finally:
        sock.close()


if __name__ == "__main__":
    main()

