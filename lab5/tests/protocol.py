"""Exercise the server on loopback using a minimal independent protocol peer."""
import argparse
import socket
import struct
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

HOST = "127.0.0.1"


def frame(line):
    payload = line.encode("utf-8")
    return struct.pack("!I", len(payload)) + payload


def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise AssertionError("Unexpected end of stream")
        data.extend(part)
    return data


def expect(sock, message):
    size, = struct.unpack("!I", read_exact(sock, 4))
    assert 0 < size <= 65536, size
    received = read_exact(sock, size).decode("utf-8")
    assert received == message, (received, message)


def send(sock, message):
    sock.sendall(frame(message))


def expect_closed(sock):
    try:
        assert sock.recv(1) == b""
    except ConnectionResetError:
        pass


def run(binary, port, output):
    options = ["--host", HOST, "--port", str(port), "--timeout-ms", "1500"]
    output.mkdir(parents=True, exist_ok=True)
    results = []

    def passed(case):
        results.append(case)
        print("PASS:", case)

    with ExitStack() as cleanup:
        log = cleanup.enter_context((output / "protocol-server.txt").open("wb"))
        server = subprocess.Popen([binary / "server.exe", *options, "--max-sessions", "6"],
                                  stdout=subprocess.PIPE, stderr=log)
        cleanup.callback(server.wait, 5)
        cleanup.callback(lambda: server.kill() if server.poll() is None else None)
        cleanup.callback(server.stdout.close)
        assert server.stdout.readline().startswith(b"READY\t")
        occupied = subprocess.run([binary / "server.exe", *options],
                                  capture_output=True, timeout=5)
        assert occupied.returncode and b"bind WSA=10048" in occupied.stderr, occupied.stderr
        (output / "bind-error.txt").write_bytes(occupied.stderr)
        passed("occupied port")

        def connect():
            sock = cleanup.enter_context(socket.create_connection((HOST, port), timeout=4))
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return sock

        alice, bob, carol, duplicate = [connect() for _ in range(4)]
        packet = frame("1\tLOGIN\t1\talice")
        for part in (packet[:1], packet[1:4], packet[4:8], packet[8:]):
            alice.sendall(part)
            time.sleep(0.02)
        expect(alice, "1\tOK\t1\tLOGIN")
        passed("fragmented header and UTF-8 body")

        send(bob, "1\tLOGIN\t1\tbob")
        expect(bob, "1\tOK\t1\tLOGIN")
        send(carol, "1\tLOGIN\t1\tcarol")
        expect(carol, "1\tOK\t1\tLOGIN")
        send(duplicate, "1\tLOGIN\t1\talice")
        expect(duplicate, "1\tERROR\t1\tNAME_IN_USE")
        duplicate.close()
        passed("unique client name")

        alice.sendall(frame("1\tLIST_USERS\t2") + frame("1\tSEND\t3\tbob\tПривет\tмир"))
        expect(alice, "1\tUSERS\t2\talice,bob,carol")
        expect(alice, "1\tOK\t3\tSEND")
        expect(bob, "1\tMESSAGE\t3\talice\tbob\tПривет\tмир")
        send(carol, "1\tLIST_USERS\t2")
        expect(carol, "1\tUSERS\t2\talice,bob,carol")
        passed("coalesced requests, LIST_USERS and private UTF-8 delivery")

        for request, response in [
            ("1\tSEND\t4\tmissing\ttext", "1\tERROR\t4\tNO_SUCH_USER"),
            ("1\tUNKNOWN\t5", "1\tERROR\t5\tUNKNOWN_COMMAND"),
            ("1\tSEND\t6\tbob", "1\tERROR\t6\tBAD_SEND"),
            ("1\tLIST_USERS\t6", "1\tERROR\t6\tBAD_SEQUENCE"),
        ]:
            send(alice, request)
            expect(alice, response)
        passed("unknown recipient, unknown command, invalid fields and repeated request ID")

        carol.shutdown(socket.SHUT_WR)
        carol.close()
        for request in range(7, 37):
            send(alice, f"1\tLIST_USERS\t{request}")
            size, = struct.unpack("!I", read_exact(alice, 4))
            answer = read_exact(alice, size).decode()
            if answer == f"1\tUSERS\t{request}\talice,bob":
                break
            assert answer == f"1\tUSERS\t{request}\talice,bob,carol"
            time.sleep(0.01)
        else:
            raise AssertionError("Disconnected user still registered")
        send(bob, "1\tLOGOUT\t2")
        expect(bob, "1\tOK\t2\tLOGOUT")
        expect_closed(bob)
        send(alice, "1\tLIST_USERS\t37")
        expect(alice, "1\tUSERS\t37\talice")
        send(alice, "1\tLOGOUT\t38")
        expect(alice, "1\tOK\t38\tLOGOUT")
        expect_closed(alice)
        passed("cleanup on EOF and on LOGOUT")

        invalid = connect()
        invalid.sendall(struct.pack("!I", 65537))
        expect_closed(invalid)
        passed("invalid length rejected before reading the body")

        stalled = connect()
        stalled.sendall(b"\x00\x00")
        expect_closed(stalled)
        assert server.wait(timeout=5) == 0
        raw = (output / "protocol-server.txt").read_bytes()
        assert b"BAD_LENGTH" in raw and b"recv WSA=10060" in raw
        passed("partial frame timeout and server shutdown")

    unavailable = subprocess.run([binary / "client.exe", *options[:-1], "4500"],
                                 capture_output=True, timeout=7)
    assert unavailable.returncode and b"connect WSA=10061" in unavailable.stderr, unavailable.stderr
    (output / "connect-error.txt").write_bytes(unavailable.stderr)
    passed("connection refused")
    (output / "protocol-results.txt").write_text("\n".join(results) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--port", type=int, default=20004)
    parser.add_argument("--output", type=Path, default=Path("data"))
    args = parser.parse_args()
    run(args.bin.resolve(), args.port, args.output)
