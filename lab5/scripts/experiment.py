"""Run independent C++ processes and verify all frames received by the clients."""
import argparse
import asyncio
import csv
import platform
import random
import re
from collections import Counter
from pathlib import Path
from statistics import mean
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 20
SERVER_EVENT = re.compile(r"user=(\w+) .* op=(\w+) id=(\d+) status=(\w+)(.*)")
ROUTE_VALUE = re.compile(r"route_us=(\d+(?:\.\d+)?)")


async def receive(client, pending, observations):
    async for raw in client.stdout:
        stamp = perf_counter_ns()
        version, kind, request, body = raw.decode("utf-8").rstrip("\r\n").split("\t", 4)[1:]
        if version != "1":
            raise RuntimeError("Unexpected protocol version")
        request = int(request)
        reader = observations[client]
        if kind == "MESSAGE":
            sender, destination, message = body.split("\t", 2)
            key = (sender, request)
            expected, ack, delivery = pending[key]
            if reader != destination or expected != (destination, message) or delivery.done():
                raise RuntimeError(f"Wrong or duplicate delivery: {raw!r}")
            delivery.set_result(stamp)
        elif kind == "OK" and body == "SEND":
            _, ack, _ = pending[reader, request]
            ack.set_result(stamp)
        elif kind == "OK" and body == "LOGOUT":
            continue
        else:
            raise RuntimeError(f"Unexpected response: {raw!r}")


async def run_once(args, count, repeat):
    names = [f"user{i + 1:02d}" for i in range(count)]
    seed = 1000 + args.student_id * 97
    rng = random.Random(seed)
    data = {
        name: [
            f"msg-{i + 1:04d}-" + "".join(rng.choices("abcdef0123456789", k=55))
            for i in range(args.messages)
        ] for name in names
    }
    label = f"n{count}_r{repeat}"
    common = ("--host", "127.0.0.1", "--student-id", str(args.student_id),
              "--timeout-ms", "15000", "--run-id", label)
    if args.port is not None:
        common += ("--port", str(args.port),)
    server_log = args.output / f"{label}-server.txt"
    processes, readers, log_files, pending, observations = [], [], [], {}, {}
    loop = asyncio.get_running_loop()

    async def spawn(binary, path, *extra):
        log = path.open("wb")
        log_files.append(log)
        child = await asyncio.create_subprocess_exec(
            str(args.bin / binary), *common, *extra, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=log,
        )
        processes.append(child)
        return child

    try:
        server = await spawn("server.exe", server_log, "--max-sessions", str(count))
        if not (await asyncio.wait_for(server.stdout.readline(), LIMIT)).startswith(b"READY\t"):
            raise RuntimeError(f"Server startup failed: {server_log}")
        clients = [
            await spawn("client.exe", args.output / f"{label}-{name}.txt",
                        "--id", name, "--count", str(args.messages))
            for name in names
        ]
        connect_times = []
        for name, client in zip(names, clients):
            line = (await asyncio.wait_for(client.stdout.readline(), LIMIT)).decode().strip()
            fields = line.split("\t")
            if len(fields) != 3 or fields[:2] != ["READY", name]:
                raise RuntimeError(f"Login failed for {name}: {line!r}")
            connect_times.append(float(fields[2]))
            observations[client] = name
            readers.append(asyncio.create_task(receive(client, pending, observations)))

        begin = perf_counter_ns()

        async def send_all(index, client):
            name, destination = names[index], names[(index + 1) % count]
            rows = []
            for request, message in enumerate(data[name], 2):
                ack, delivery = loop.create_future(), loop.create_future()
                key = (name, request)
                pending[key] = ((destination, message), ack, delivery)
                start = perf_counter_ns()
                client.stdin.write(f"/send {destination} {message}\n".encode())
                await client.stdin.drain()
                ack_stamp, delivery_stamp = await asyncio.gather(ack, delivery)
                del pending[key]
                rows.append({
                    "clients": count, "run": repeat, "sender": name,
                    "recipient": destination, "request_id": request,
                    "ack_ms": (ack_stamp - start) / 1e6,
                    "delivery_ms": (delivery_stamp - start) / 1e6,
                    "operation_ms": (max(ack_stamp, delivery_stamp) - start) / 1e6,
                })
            return rows

        work = asyncio.gather(*(send_all(i, client) for i, client in enumerate(clients)))
        try:
            await asyncio.wait([work, *readers], timeout=LIMIT, return_when=asyncio.FIRST_COMPLETED)
            for reader in readers:
                if reader.done():
                    reader.result()
                    raise RuntimeError("Client quit during measurement")
            if not work.done():
                raise TimeoutError(f"{label}: incomplete experiment")
            rows = [row for group in work.result() for row in group]
        finally:
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
        duration_ms = (perf_counter_ns() - begin) / 1e6

        for client in clients:
            client.stdin.write(b"/logout\n")
            await client.stdin.drain()
            client.stdin.close()
        await asyncio.wait_for(asyncio.gather(*readers), LIMIT)
        codes = await asyncio.wait_for(asyncio.gather(*(child.wait() for child in processes)), LIMIT)
        if any(codes):
            raise RuntimeError(f"Unclean shutdown: {codes}")
    finally:
        for reader in readers:
            if not reader.done():
                reader.cancel()
        for child in processes:
            if child.returncode is None:
                child.kill()
        await asyncio.gather(*(child.wait() for child in processes), *readers, return_exceptions=True)
        for handle in log_files:
            handle.close()

    volume = Counter()
    route = {}
    errors = Counter()
    for line in server_log.read_text(encoding="utf-8", errors="replace").splitlines():
        fields = SERVER_EVENT.search(line)
        if not fields:
            continue
        user, action, request, status, tail = fields.groups()
        if status == "ERROR" or action == "ERROR":
            errors["timeouts" if "10060" in tail else "errors"] += 1
        if status != "OK":
            continue
        size = re.search(r"bytes=(\d+)", tail)
        if size and (action == "MESSAGE" or action == "RECV" and "type=SEND " in tail
                     or action == "OK" and 2 <= int(request) <= args.messages + 1):
            volume[action] += int(size.group(1))
        if action == "ROUTE":
            route[user, int(request)] = float(ROUTE_VALUE.search(tail)[1])
    if len(route) != count * args.messages or sum(errors.values()) or not all(volume.values()):
        raise RuntimeError(f"Server log disagrees with client measurements: {label}")
    for row in rows:
        row["route_us"] = route[row["sender"], row["request_id"]]

    return {
        "clients": count, "run": repeat, "student_id": args.student_id, "seed": seed,
        "messages_per_client": args.messages, "sent": len(rows), "acks": len(rows),
        "delivered": len(rows), "errors": errors["errors"], "timeouts": errors["timeouts"],
        "duration_ms": duration_ms, "mean_ack_ms": mean(row["ack_ms"] for row in rows),
        "mean_delivery_ms": mean(row["delivery_ms"] for row in rows),
        "mean_operation_ms": mean(row["operation_ms"] for row in rows),
        "mean_route_us": mean(route.values()), "mean_connect_us": mean(connect_times),
        "send_bytes": volume["RECV"], "delivery_bytes": volume["MESSAGE"],
        "ack_bytes": volume["OK"], "total_bytes": sum(volume.values()),
        "messages_per_s": len(rows) * 1000 / duration_ms,
        "wire_kib_per_s": sum(volume.values()) * 1000 / (1024 * duration_ms),
    }, rows


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


async def main(args):
    summaries, messages = [], []
    for clients in args.clients:
        for run in range(1, args.repeats + 1):
            summary, detail = await run_once(args, clients, run)
            summaries.append(summary)
            messages.extend(detail)
            print(f"{clients} clients, run {run}: {summary['delivered']} delivered, "
                  f"{summary['duration_ms']:.3f} ms", flush=True)
    write_csv(args.output / "runs.csv", summaries)
    write_csv(args.output / "messages.csv", messages)
    (args.output / "environment.txt").write_text(
        platform.platform() + "\n" + platform.machine() + "\nPython " +
        platform.python_version() + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, default=ROOT / "build" / "Release")
    parser.add_argument("--output", type=Path, default=ROOT / "data")
    parser.add_argument("--student-id", type=int, default=4)
    parser.add_argument("--port", type=int)
    parser.add_argument("--clients", type=int, nargs="+", default=[3, 5])
    parser.add_argument("--messages", type=int, default=100)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if not (0 <= args.student_id <= 999 and all(2 <= n <= 64 for n in args.clients)
            and 1 <= args.messages <= 9999 and args.repeats >= 1):
        parser.error("Use STUDENT_ID 0..999, 2..64 clients, 1..9999 messages and at least one repeat.")
    args.bin = args.bin.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    asyncio.run(main(args))
