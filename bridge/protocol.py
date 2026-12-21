"""Bounded JSON headers and optional binary payload over SSH stdio."""

import json
import struct

MAX_HEADER = 8 * 1024 * 1024
MAX_BODY = 32 * 1024 * 1024


def read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise EOFError("RemoteDeck session closed")
        data.extend(chunk)
    return bytes(data)


def receive(stream):
    size = struct.unpack("!I", read_exact(stream, 4))[0]
    if not 0 < size <= MAX_HEADER:
        raise ValueError("Invalid protocol header size")
    header = json.loads(read_exact(stream, size))
    body = header.pop("body_size", 0)
    if not isinstance(body, int) or not 0 <= body <= MAX_BODY:
        raise ValueError("Invalid protocol payload size")
    return header, read_exact(stream, body)


def send(stream, header, body=b""):
    data = json.dumps({**header, "body_size": len(body)}, ensure_ascii=False).encode()
    if len(data) > MAX_HEADER or len(body) > MAX_BODY:
        raise ValueError("Protocol message too large")
    stream.write(struct.pack("!I", len(data)))
    stream.write(data)
    stream.write(body)
    stream.flush()
