"""Run against the local demo. Sends five synthetic messages to Mailpit."""

import json
import time
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "http://127.0.0.1:8000"
MAIL = "http://127.0.0.1:8025/api/v1"


def fetch(request):
    with urlopen(request, timeout=80) as response:
        return response.read()


def find(message_id):
    query = urlencode({"query": f"message-id:{message_id}"})
    return json.loads(fetch(f"{MAIL}/search?{query}"))["messages"]


def verify(case):
    email = f"Tester+{case['id']}@Example.com"
    body = json.dumps({"email": email, "message": case["message"]}).encode()
    request = Request(f"{API}/api/v1/messages", body, {"Content-Type": "application/json"})
    receipt = json.loads(fetch(request))
    assert set(receipt) == {"request_id", "status"} and receipt["status"] == "accepted"
    message_id = receipt["request_id"] + "@router.example.com"
    deadline = time.monotonic() + 5
    while not (matches := find(message_id)) and time.monotonic() < deadline:
        time.sleep(0.2)
    [match] = matches
    raw = fetch(f"{MAIL}/message/{match['ID']}/raw")
    mail = BytesParser(policy=policy.default).parsebytes(raw)
    assert mail.get_all("Reply-To") == [email]
    assert mail["Message-ID"] == f"<{message_id}>"
    assert mail["From"] == "router@example.com"
    assert not mail["Cc"] and not mail["Bcc"]
    assert mail.get_content_type() == "text/plain" and mail.get_content_charset() == "utf-8"
    assert mail.get_content().replace("\r\n", "\n") == case["message"] + "\n"
    time.sleep(max(0, deadline - time.monotonic()))
    assert len(find(message_id)) == 1
    expected = case["expected"]
    print(case["id"], message_id, mail["To"], flush=True)
    return (
        mail.get_all("To") == [expected.replace("_", "-") + "@example.com"]
        and mail["Subject"] == f"[WSKZ] {expected}"
    )


if __name__ == "__main__":
    assert json.loads(fetch(f"{API}/health/ready")) == {"status": "ready"}
    assert b"swagger" in fetch(f"{API}/api/v1/docs").lower()
    assert "/api/v1/messages" in json.loads(fetch(f"{API}/api/v1/openapi.json"))["paths"]
    cases = Path("docs/eval/cases.jsonl").read_text().splitlines()[:5]
    checks = [verify(json.loads(row)) for row in cases]
    print(sum(checks), "/", len(checks))
    raise SystemExit(0 if all(checks) else 1)
