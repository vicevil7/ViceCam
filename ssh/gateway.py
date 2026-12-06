"""ViceCam SSH forced command: only fixed loopback destinations, no shell."""
import os
import re
import select
import socket
import stat
import sys
from pathlib import Path

PORTS = (18764, 18765, 18766, 18767, 18768, 18769)
KEY = Path.home() / 'vicecam-server/0.1.0/secrets/control.key'

def control_key(path=KEY):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or stat.S_IMODE(s.st_mode) != 0o600 or s.st_size > 128:
            raise ValueError('key metadata')
        data = os.read(fd, 129).strip()
    finally:
        os.close(fd)
    if not re.fullmatch(rb'[a-f0-9]{64}', data):
        raise ValueError('key format')
    return data

def write_all(fd, data):
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        if n <= 0:
            raise OSError('write')
        view = view[n:]

def relay(port, src=0, dst=1):
    if port not in PORTS:
        return 64
    with socket.create_connection(('127.0.0.1', port), timeout=5) as conn:
        conn.settimeout(180)
        while True:
            ready, _, _ = select.select([src, conn], [], [], 180)
            if not ready:
                return 0
            # EOF on SSH input means the owning client has closed.
            if src in ready:
                data = os.read(src, 65536)
                if not data:
                    return 0
                conn.sendall(data)
            if conn in ready:
                data = conn.recv(65536)
                if not data:
                    return 0
                write_all(dst, data)

def main():
    command = os.environ.get('SSH_ORIGINAL_COMMAND', '')
    try:
        if command == 'vicecam-key-v1':
            write_all(1, control_key() + b'\n')
            return 0
        for port in PORTS:
            if command == f'vicecam-relay-v1-{port}':
                return relay(port)
        return 64
    except (OSError, ValueError):
        return 74

if __name__ == '__main__':
    sys.exit(main())
