"""One-shot setup shared by Compose startup and offline evaluation."""

import hashlib
import signal
import sys
import tempfile
import time
import warnings

import httpx

from app.config import MODELS, OLLAMA, routing_mode

MANIFEST = {
    "qwen": "8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7",
    "basal": "6df1eb800ca9a9e7fa9ec34af8eb0a55048d2f07a02cca1f2a8cc517ca988f7b",
}
FILENAME = "basal-2.0-mini-Q8_0-decision.gguf"
SOURCE = (
    "https://huggingface.co/Remek/basal-2.0-mini-GGUF/resolve/"
    "b6b79ac00da308d93b39c6ca500792ce2ee83a6f/" + FILENAME
)
SIZE = 1_699_570_624
SHA256 = "1d7750a7fc77fb08082236623fce4f999f28f0e8c726a05b84bf82ba7993103c"


def import_basal(client: httpx.Client) -> httpx.Response:
    blob = f"/api/blobs/sha256:{SHA256}"
    check = client.head(blob)
    if check.status_code == 404:
        with tempfile.TemporaryFile() as file:
            digest = hashlib.sha256()
            with httpx.stream("GET", SOURCE, follow_redirects=True, timeout=90) as download:
                download.raise_for_status()
                for chunk in download.iter_bytes(1024 * 1024):
                    digest.update(chunk)
                    file.write(chunk)
            if file.tell() != SIZE or digest.hexdigest() != SHA256:
                raise RuntimeError("Basal file size or SHA-256 mismatch")
            file.seek(0)
            headers = {"Content-Type": "application/octet-stream", "Content-Length": str(SIZE)}
            upload = client.post(blob, content=file, headers=headers).raise_for_status()
            if upload.status_code != 201:
                raise RuntimeError("Basal blob upload failed")
    else:
        check.raise_for_status()
    return client.post(
        "/api/create",
        json={"model": MODELS["basal"], "files": {FILENAME: f"sha256:{SHA256}"}, "stream": False},
    )


def provision(client, mode):
    for attempt in range(1, 4):
        print(f"Preparing {MODELS[mode]} (attempt {attempt})", file=sys.stderr)
        try:
            if mode == "basal":
                result = import_basal(client)
            else:
                result = client.post("/api/pull", json={"model": MODELS[mode], "stream": False})
            if result.raise_for_status().json().get("status") != "success":
                raise RuntimeError("Model registration failed")
            return
        except httpx.HTTPError as error:
            if isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (
                401,
                403,
                404,
            ):
                raise
            if attempt == 3:
                raise
            time.sleep(attempt * 2)


def tags(client):
    response = client.get("/api/tags", timeout=2).raise_for_status()
    return {item["name"]: item["digest"] for item in response.json()["models"]}


def prepare(client, mode, *, evaluation=False):
    name = MODELS[mode]
    digest = tags(client).get(name)
    if mode == "basal" and digest and digest != MANIFEST["basal"]:
        if evaluation:
            raise RuntimeError(
                "Unexpected Basal alias. Run make basal to restore the pinned model."
            )
        digest = None
    if not digest:
        provision(client, mode)
        digest = tags(client)[name]
    if digest != MANIFEST[mode]:
        warnings.warn(f"New {name} manifest. Repeat compatibility checks.")
    info = client.post("/api/show", json={"model": name}).raise_for_status().json()
    capability = "tools" if mode == "qwen" else "decision"
    if capability not in info.get("capabilities", []):
        raise RuntimeError(f"{name} requires {capability} support")
    print(f"Ready: {name} ({digest})", file=sys.stderr)
    return digest


if __name__ == "__main__":
    signal.alarm(1800)
    with httpx.Client(base_url=OLLAMA, timeout=1800) as client:
        prepare(client, routing_mode())
