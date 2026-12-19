"""Offline, in-process FireSafe API regression. Does not run lifespan or write assets."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from main import app


def check(condition, message):
    if not condition:
        raise AssertionError(message)


async def post(path, data, content_type="application/json", expected=200):
    messages = []
    body = data if isinstance(data, bytes) else json.dumps(data).encode()

    async def send(message):
        messages.append(message)

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    scope = {
        "type": "http", "method": "POST", "path": "/api/" + path,
        "query_string": b"", "scheme": "http", "http_version": "1.1",
        "headers": [(b"content-type", content_type.encode())], "server": ("localhost", 8000),
    }
    await app(scope, receive, send)
    check(messages[0]["status"] == expected, f"{path}: {messages[0]['status']} != {expected}")
    return json.loads(b"".join(m.get("body", b"") for m in messages))


async def convert(path):
    content = (
        b'--FireSafeX\r\nContent-Disposition: form-data; name="file"; filename="plan.dxf"\r\n'
        b'Content-Type: application/octet-stream\r\n\r\n' + path.read_bytes() + b'\r\n--FireSafeX--\r\n'
    )
    result = await post("conversion/dxf", content, "multipart/form-data; boundary=FireSafeX")
    plan = result["plan"]
    exits = sorted(d["id"] for d in plan["doors"] if d.get("isExit"))
    print(path.name, {k: len(plan[k]) for k in ("walls", "rooms", "doors", "windows", "stairs", "elevators")}, exits)
    return plan, exits


async def main():
    sample, _ = await convert(ROOT / "frontend/public/samples/firesafe-floor.dxf")
    check(len(sample["rooms"]) == 6, "Review sample geometry")
    plan, exits = await convert(ROOT / "library-read-w8gxpvqj/120户型图(1).dxf")
    check(exits == ["D16", "D17"], f"Review new exit IDs {exits} before comparing")
    await post("simulation/run", {"fire_x": 1, "fire_z": 1}, expected=400)
    await post("simulation/run", {"plan": plan, "fire_x": 1, "fire_z": 1, "total_people": 501}, expected=422)
    args = dict(plan=plan, fire_x=47.71, fire_z=-26.93, total_people=24, slow_ratio=.18, seed=42)
    people = (await post("simulation/occupants", args))["occupants"]
    check(len(people) == 24, "Unexpected population")
    first = None
    for blocked, reference in [([], 24), (["D16"], 8), (exits, 0)]:
        result = await post("simulation/run", dict(
            **args, intensity="中等", max_seconds=150, occupants_override=people,
            blocked_door_ids=blocked, escapable_window_ids=[],
        ))
        frames = result["frames"]
        if first is None:
            first = frames[0]["agents"]
        check(first == frames[0]["agents"], "Starting positions changed")
        n = result["evacuatedTotal"]
        check(n + result["trappedTotal"] == result["totalPeople"] == 24, "Population mismatch")
        check(all(row["count"] == 0 for row in result["exitBreakdown"] if row["id"] in blocked), "Used closed exit")
        check(sum(row["count"] for row in result["exitBreakdown"]) == n, "Exit totals disagree")
        print("blocked", blocked, "evacuated", n, "duration", result["durationSeconds"], "last frame", frames[-1]["t"])
        check(n == reference, f"dbd6e1a reference {reference}, actual {n}. Review algorithm and fixture changes.")
    print("OK: in-process API checks only. MySQL, MinIO and browsers are outside this check.")


if __name__ == "__main__":
    asyncio.run(main())
