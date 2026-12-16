"""v0.5.0 regression tests: same-stem collisions, atomic build/registry,
UTF-8 BOM chapters, missing-audio RSS export, provider payloads, malformed
local state, and version lockstep."""

from __future__ import annotations

import hashlib
import json
import tomllib
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from lanyin import __version__
from lanyin.chapter import parse_chapters, parse_markdown_file, parse_sections
from lanyin.cli import app
from lanyin.config import ConfigError, load_config, save_episodes
from lanyin.export_rss import ExportError, export_series
from lanyin.models import ColumnVoiceLock
from lanyin.tts_minimax import MiniMaxClient, MiniMaxError
from lanyin.voice_lock import VoiceLockError, load_lock, save_lock


def _silent_mp3(frames: int) -> bytes:
    """Tiny valid MP3: silent MPEG1 Layer3 128kbps 44.1kHz frames."""
    return (b"\xff\xfb\x90\x00" + b"\x00" * 413) * frames


class _FakeClient:
    """Returns one silent MP3 chunk per synthesize call from a fixed list."""

    def __init__(self, frame_counts: list[int]) -> None:
        self.frame_counts = frame_counts
        self.calls = 0

    def synthesize(self, text: str, *, voice_id: str) -> bytes:
        chunk = _silent_mp3(self.frame_counts[self.calls])
        self.calls += 1
        return chunk

    def close(self) -> None:
        pass


def _seed_lock(root: Path) -> None:
    save_lock(
        ColumnVoiceLock(
            column_id="demo-column",
            voice_id="v-lock-1",
            voice_prompt="签名音色",
            locked_at=datetime.now(timezone.utc),
        ),
        root=root,
    )


def _setup_column(tmp_path: Path, monkeypatch) -> CliRunner:
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(app, ["init", "Demo Column"]).exit_code == 0
    _seed_lock(tmp_path)
    return runner


# --- m18: same-stem episode collision -----------------------------------------


def test_same_stem_sources_build_distinct_audio(tmp_path: Path, monkeypatch) -> None:
    runner = _setup_column(tmp_path, monkeypatch)
    for rel in ("s1/ep01.md", "s2/ep01.md"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True)
        path.write_text(f"## 章 {rel}\n\n正文 {rel}。\n", encoding="utf-8")
        assert runner.invoke(app, ["add", rel]).exit_code == 0

    fake = _FakeClient([40, 80])
    monkeypatch.setattr("lanyin.tts_minimax.MiniMaxClient", lambda: fake)

    res = runner.invoke(app, ["build"])

    assert res.exit_code == 0, res.output
    assert (tmp_path / "dist" / "s1" / "ep01.mp3").exists()
    assert (tmp_path / "dist" / "s2" / "ep01.mp3").exists()
    registry = json.loads(
        (tmp_path / ".lanyin" / "episodes.json").read_text(encoding="utf-8")
    )
    by_source = {Path(e["source"]).parent.name: e for e in registry}
    assert set(by_source) == {"s1", "s2"}
    audio_paths = {e["audio_path"] for e in by_source.values()}
    assert audio_paths == {"dist/s1/ep01.mp3", "dist/s2/ep01.mp3"}
    for entry in by_source.values():
        audio_file = tmp_path / entry["audio_path"]
        assert entry["size_bytes"] == audio_file.stat().st_size


def test_same_stem_sources_have_distinct_rss_items(tmp_path: Path, monkeypatch) -> None:
    runner = _setup_column(tmp_path, monkeypatch)
    for rel in ("s1/ep01.md", "s2/ep01.md"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True)
        path.write_text(f"## 章 {rel}\n\n正文 {rel}。\n", encoding="utf-8")
        assert runner.invoke(app, ["add", rel]).exit_code == 0

    fake = _FakeClient([40, 80])
    monkeypatch.setattr("lanyin.tts_minimax.MiniMaxClient", lambda: fake)
    assert runner.invoke(app, ["build"]).exit_code == 0

    res = runner.invoke(app, ["export", "rss"])

    assert res.exit_code == 0, res.output
    root = ET.fromstring((tmp_path / "dist" / "rss.xml").read_text(encoding="utf-8"))
    items = root.findall("channel/item")
    assert len(items) == 2
    guids = [item.findtext("guid") for item in items]
    urls = [item.find("enclosure").attrib["url"] for item in items]
    assert len(set(guids)) == 2
    assert len(set(urls)) == 2
    assert set(urls) == {"dist/s1/ep01.mp3", "dist/s2/ep01.mp3"}


def test_root_level_episode_keeps_dist_stem_name(tmp_path: Path, monkeypatch) -> None:
    runner = _setup_column(tmp_path, monkeypatch)
    for rel in ("ep01.md", "a/epA.md", "b/epB.md"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"## 章 {rel}\n\n正文 {rel}。\n", encoding="utf-8")
        assert runner.invoke(app, ["add", rel]).exit_code == 0

    fake = _FakeClient([30, 30, 30])
    monkeypatch.setattr("lanyin.tts_minimax.MiniMaxClient", lambda: fake)
    assert runner.invoke(app, ["build"]).exit_code == 0

    assert (tmp_path / "dist" / "ep01.mp3").exists()
    assert (tmp_path / "dist" / "a" / "epA.mp3").exists()
    assert (tmp_path / "dist" / "b" / "epB.mp3").exists()

    assert runner.invoke(app, ["export", "rss"]).exit_code == 0
    root = ET.fromstring((tmp_path / "dist" / "rss.xml").read_text(encoding="utf-8"))
    guids = [item.findtext("guid") for item in root.findall("channel/item")]
    assert len(guids) == 3
    assert len(set(guids)) == 3


# --- m19: atomic build artifacts ----------------------------------------------


def test_failed_build_preserves_previous_audio(tmp_path: Path, monkeypatch) -> None:
    runner = _setup_column(tmp_path, monkeypatch)
    ep = tmp_path / "ep01.md"
    ep.write_text("## 第一章\n\n甲。\n", encoding="utf-8")
    assert runner.invoke(app, ["add", "ep01.md"]).exit_code == 0
    monkeypatch.setattr("lanyin.tts_minimax.MiniMaxClient", lambda: _FakeClient([40]))
    assert runner.invoke(app, ["build", "ep01.md"]).exit_code == 0

    audio = tmp_path / "dist" / "ep01.mp3"
    first_bytes = audio.read_bytes()
    first_hash = hashlib.sha256(first_bytes).hexdigest()
    first_size = audio.stat().st_size

    ep.write_text("## 第一章\n\n修改后的内容。\n", encoding="utf-8")
    registry_file = tmp_path / ".lanyin" / "episodes.json"
    registry_file.write_text("{ not json", encoding="utf-8")

    monkeypatch.setattr("lanyin.tts_minimax.MiniMaxClient", lambda: _FakeClient([80]))
    res = runner.invoke(app, ["build", "ep01.md"])

    assert res.exit_code == 1
    assert "corrupt episode registry" in " ".join(res.output.split())
    assert hashlib.sha256(audio.read_bytes()).hexdigest() == first_hash
    assert audio.stat().st_size == first_size
    assert [p.name for p in (tmp_path / "dist").iterdir()] == ["ep01.mp3"]
    assert registry_file.read_text(encoding="utf-8") == "{ not json"


def test_save_episodes_is_atomic(tmp_path: Path, monkeypatch) -> None:
    save_episodes([{"source": "keep.md"}], root=tmp_path)
    path = tmp_path / ".lanyin" / "episodes.json"
    before = path.read_text(encoding="utf-8")

    def boom(src, dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr("lanyin.config.os.replace", boom)
    with pytest.raises(OSError, match="simulated replace failure"):
        save_episodes([{"source": "new.md"}], root=tmp_path)

    assert path.read_text(encoding="utf-8") == before
    assert sorted(p.name for p in (tmp_path / ".lanyin").iterdir()) == ["episodes.json"]


def test_successful_rebuild_updates_audio_and_registry(
    tmp_path: Path, monkeypatch
) -> None:
    runner = _setup_column(tmp_path, monkeypatch)
    ep = tmp_path / "ep01.md"
    ep.write_text("## 第一章\n\n短篇。\n", encoding="utf-8")
    assert runner.invoke(app, ["add", "ep01.md"]).exit_code == 0
    monkeypatch.setattr("lanyin.tts_minimax.MiniMaxClient", lambda: _FakeClient([40]))
    assert runner.invoke(app, ["build", "ep01.md"]).exit_code == 0
    audio = tmp_path / "dist" / "ep01.mp3"
    first_size = audio.stat().st_size

    ep.write_text("## 第一章\n\n更长的内容。\n", encoding="utf-8")
    monkeypatch.setattr("lanyin.tts_minimax.MiniMaxClient", lambda: _FakeClient([80]))
    res = runner.invoke(app, ["build", "ep01.md"])

    assert res.exit_code == 0, res.output
    assert audio.stat().st_size > first_size
    entry = json.loads(
        (tmp_path / ".lanyin" / "episodes.json").read_text(encoding="utf-8")
    )[0]
    assert entry["audio_path"] == "dist/ep01.mp3"
    assert entry["size_bytes"] == audio.stat().st_size


# --- m20: UTF-8 BOM markdown --------------------------------------------------


def test_bom_markdown_parses_identically() -> None:
    text = "## 第一章\n正文\n## 第二章\n正文\n"

    assert parse_chapters("\ufeff" + text) == parse_chapters(text)
    assert parse_sections("\ufeff" + text) == parse_sections(text)
    assert [body for _title, body in parse_sections("\ufeff" + text)] == [
        "## 第一章\n正文",
        "## 第二章\n正文",
    ]


def test_bom_file_drops_nothing(tmp_path: Path, monkeypatch) -> None:
    text = "## 第一章\n正文\n## 第二章\n正文\n"
    ep = tmp_path / "ep01.md"
    ep.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))

    chapters = parse_markdown_file(ep)
    assert [c.title for c in chapters] == ["第一章", "第二章"]

    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(app, ["init", "Demo"]).exit_code == 0
    assert runner.invoke(app, ["add", "ep01.md"]).exit_code == 0
    registry = json.loads(
        (tmp_path / ".lanyin" / "episodes.json").read_text(encoding="utf-8")
    )
    assert [c["title"] for c in registry[0]["chapters"]] == ["第一章", "第二章"]


# --- m21: RSS export rejects missing local audio -------------------------------


def test_export_rss_skips_missing_local_audio(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(app, ["init", "Demo"]).exit_code == 0
    save_episodes(
        [{"source": str(tmp_path / "ep01.md"), "audio_path": "dist/ep01.mp3"}],
        root=tmp_path,
    )

    res = runner.invoke(app, ["export", "rss"])

    assert res.exit_code == 1
    assert "no built episodes" in " ".join(res.output.split())
    assert not (tmp_path / "dist" / "rss.xml").exists()


def test_export_rss_keeps_existing_audio_and_remote_entries(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "ep01.mp3").write_bytes(_silent_mp3(5))
    save_episodes(
        [
            {"source": str(tmp_path / "ep01.md"), "audio_path": "dist/ep01.mp3"},
            {"source": "https://example.com/ep02.md", "audio_url": "https://cdn.example.com/ep02.mp3"},
            {"source": str(tmp_path / "ep03.md"), "audio_path": "dist/ep03.mp3"},
        ],
        root=tmp_path,
    )

    out = export_series(root=tmp_path)

    root = ET.fromstring(out.read_text(encoding="utf-8"))
    urls = [item.find("enclosure").attrib["url"] for item in root.findall("channel/item")]
    assert urls == ["dist/ep01.mp3", "https://cdn.example.com/ep02.mp3"]


def test_export_rss_empty_registry_still_fails(tmp_path: Path) -> None:
    from lanyin.config import init_config

    init_config("Demo", root=tmp_path)

    with pytest.raises(ExportError, match="no built episodes"):
        export_series(root=tmp_path)
    assert not (tmp_path / "dist" / "rss.xml").exists()


# --- m22: provider null/non-object payloads ------------------------------------


def _client_for(payload) -> MiniMaxClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=json.dumps(payload).encode("utf-8"),
            headers={"content-type": "application/json"},
        )

    return MiniMaxClient(api_key="sk-test", transport=httpx.MockTransport(handler))


def test_provider_null_data_raises_minimax_error(tmp_path: Path) -> None:
    sample = tmp_path / "voice.mp3"
    sample.write_bytes(b"fake sample")
    payload = {"base_resp": {"status_code": 1004, "status_msg": "invalid api key"}, "data": None}
    client = _client_for(payload)
    try:
        with pytest.raises(MiniMaxError):
            client.synthesize("你好", voice_id="v1")
        with pytest.raises(MiniMaxError):
            client.clone_voice(sample, voice_name="N")
    finally:
        client.close()


@pytest.mark.parametrize("payload", [[1, 2], "oops", None])
def test_provider_non_object_body_raises_minimax_error(
    tmp_path: Path, payload
) -> None:
    sample = tmp_path / "voice.mp3"
    sample.write_bytes(b"fake sample")
    client = _client_for(payload)
    try:
        with pytest.raises(MiniMaxError):
            client.synthesize("你好", voice_id="v1")
        with pytest.raises(MiniMaxError):
            client.clone_voice(sample, voice_name="N")
    finally:
        client.close()


def test_provider_empty_object_and_valid_payload_unchanged(tmp_path: Path) -> None:
    sample = tmp_path / "voice.mp3"
    sample.write_bytes(b"fake sample")
    empty = _client_for({"data": {}})
    try:
        with pytest.raises(MiniMaxError, match="no audio payload"):
            empty.synthesize("你好", voice_id="v1")
        with pytest.raises(MiniMaxError, match="no voice_id"):
            empty.clone_voice(sample, voice_name="N")
    finally:
        empty.close()

    valid = _client_for({"data": {"voice_id": "voice-123"}})
    try:
        assert valid.clone_voice(sample, voice_name="N") == "voice-123"
    finally:
        valid.close()


# --- m23: malformed lanyin.toml ------------------------------------------------


def test_load_config_non_mapping_column_raises_config_error(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "lanyin.toml").write_text('column = "oops"\n', encoding="utf-8")
    (tmp_path / "ep01.md").write_text("## 一\n\n甲\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="invalid lanyin.toml"):
        load_config(tmp_path)

    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    for args in (["add", "ep01.md"], ["export", "rss"]):
        res = runner.invoke(app, args)
        out = " ".join(res.output.split())
        assert res.exit_code == 1
        assert "invalid lanyin.toml" in out
        assert "TypeError" not in out
        assert "Traceback" not in res.output


def test_load_config_non_utf8_raises_config_error(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "lanyin.toml").write_bytes(b"\xff\xfe bad")
    (tmp_path / "ep01.md").write_text("## 一\n\n甲\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="invalid lanyin.toml"):
        load_config(tmp_path)

    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    for args in (["add", "ep01.md"], ["export", "rss"]):
        res = runner.invoke(app, args)
        out = " ".join(res.output.split())
        assert res.exit_code == 1
        assert "invalid lanyin.toml" in out
        assert "UnicodeDecodeError" not in out
        assert "Traceback" not in res.output


def test_load_config_existing_error_paths_unchanged(tmp_path: Path) -> None:
    (tmp_path / "lanyin.toml").write_text(
        '[column]\ncolumn_id = "c1"\ncolumn_name = "Col"\n'
        'chapter_heading_level = 2\nplatform_target = "xiaoyuzhou"\n',
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg is not None
    assert cfg.column_id == "c1"

    (tmp_path / "lanyin.toml").write_text("not = [toml", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid lanyin.toml"):
        load_config(tmp_path)

    (tmp_path / "lanyin.toml").write_text(
        '[column]\ncolumn_id = "c1"\ncolumn_name = "Col"\n'
        'chapter_heading_level = 0\nplatform_target = "xiaoyuzhou"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="invalid lanyin.toml"):
        load_config(tmp_path)


# --- m24: non-UTF-8 voice lock -------------------------------------------------


def test_load_lock_non_utf8_raises_voice_lock_error(
    tmp_path: Path, monkeypatch
) -> None:
    _seed_lock(tmp_path)
    lock_file = tmp_path / ".lanyin" / "voice-lock.json"
    lock_file.write_bytes(b"\xff\xfe bad")

    with pytest.raises(VoiceLockError, match="corrupt voice lock"):
        load_lock(tmp_path)

    monkeypatch.chdir(tmp_path)
    res = CliRunner().invoke(app, ["voice", "show"])
    out = " ".join(res.output.split())
    assert res.exit_code == 1
    assert "corrupt voice lock" in out
    assert "Traceback" not in res.output


def test_voice_lock_existing_paths_unchanged(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    save_lock(
        ColumnVoiceLock(
            column_id="demo-column",
            voice_id="v-lock-1",
            voice_prompt="签名音色",
            locked_at=datetime.now(timezone.utc),
        )
    )
    assert load_lock().voice_id == "v-lock-1"
    assert CliRunner().invoke(app, ["voice", "show"]).exit_code == 0

    (tmp_path / ".lanyin" / "voice-lock.json").write_text("{ not json", encoding="utf-8")
    with pytest.raises(VoiceLockError, match="corrupt voice lock"):
        load_lock()


# --- version lockstep ----------------------------------------------------------


def test_version_lockstep_across_surfaces() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    version = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    pyproject = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))

    assert version == "0.5.0"
    assert pyproject["project"]["version"] == version
    assert __version__ == version

    changelog = (repo_root / "CHANGELOG.md").read_text(encoding="utf-8")
    headings = [line for line in changelog.splitlines() if line.startswith("## [")]
    assert headings
    assert headings[0].startswith(f"## [{version}] ")
    for previous in (
        "## [0.1.0] - 2026-08-08",
        "## [0.2.0] - 2026-09-10",
        "## [0.3.0] - 2026-10-12",
        "## [0.4.0] - 2026-11-10",
    ):
        assert previous in changelog

    site = json.loads((repo_root / "web" / "site.json").read_text(encoding="utf-8"))
    assert isinstance(site["meta"]["content_version"], int)
    assert site["meta"]["content_version"] >= 3
