import httpx
import pytest

from app.model_init import prepare


def test_reuse_model_without_download():
    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:1.7b", "digest": "abc"}]})
        assert request.url.path == "/api/show"
        return httpx.Response(200, json={"capabilities": ["tools"]})

    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
        with pytest.warns(UserWarning):
            assert prepare(client, "qwen") == "abc"


@pytest.mark.parametrize("value", ["", "0,7", "NaN", "inf", "-0.01", "1.01"])
def test_threshold_validation(monkeypatch, value):
    from app.config import basal_threshold

    monkeypatch.setenv("BASAL_CONFIDENCE_THRESHOLD", value)
    with pytest.raises(ValueError):
        basal_threshold()
    monkeypatch.delenv("BASAL_CONFIDENCE_THRESHOLD")
    assert basal_threshold() == 0.5
    monkeypatch.setenv("BASAL_CONFIDENCE_THRESHOLD", "0")
    assert basal_threshold() == 0


def test_bad_basal_file_is_never_uploaded(monkeypatch):
    from contextlib import nullcontext

    from app.model_init import import_basal

    def missing(request):
        assert request.method == "HEAD"
        return httpx.Response(404)

    download = httpx.Response(
        200, content=b"wrong", request=httpx.Request("GET", "https://example.com")
    )
    monkeypatch.setattr(httpx, "stream", lambda *a, **kw: nullcontext(download))
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(missing)) as client:
        with pytest.raises(RuntimeError, match="SHA-256"):
            import_basal(client)
