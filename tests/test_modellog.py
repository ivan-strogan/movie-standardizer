import json

from movie_standardizer import config
from movie_standardizer.ai import modellog


def test_record_writes_one_json_line_with_unicode(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path)
    modellog.record(
        "classify_call1",
        [{"role": "user", "content": '{"0": "Бременские музыканты"}'}],
        thinking="full " * 1000, reply='{"movies": [0]}', started=None,
        think=True, extra={"chunk": 1},
    )
    lines = (tmp_path / "model_calls.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert "Бременские" in lines[0]
    entry = json.loads(lines[0])
    assert entry["kind"] == "classify_call1"
    assert entry["thinking"] == "full " * 1000
    assert entry["chunk"] == 1


def test_record_rotates_past_max_size(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(modellog, "MAX_BYTES", 10)
    modellog.record("a", [], reply="x")
    modellog.record("b", [], reply="y")
    assert (tmp_path / "model_calls.jsonl.1").exists()
    assert json.loads((tmp_path / "model_calls.jsonl").read_text())["kind"] == "b"


def test_record_never_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "file")
    (tmp_path / "file").write_text("not a directory")
    modellog.record("a", [{"role": "user", "content": object()}])
