import json
from pathlib import Path

from telegram_story import fake
from telegram_story.cli import main
from telegram_story.model import Chat
from telegram_story.reader import ExportReader

FIXTURES = Path(__file__).parent.parent / "fixtures"


def files(root: Path) -> dict[str, bytes | None]:
    """Every file under root. Text files with their content; media by name only, because
    compressed images can differ between zlib versions."""
    return {
        str(p.relative_to(root)): p.read_bytes() if p.suffix in (".json", ".toml") else None
        for p in sorted(root.rglob("*")) if p.is_file() and "book" not in p.relative_to(root).parts
    }


def test_committed_fixtures_match_the_generator(tmp_path):
    # If this fails after changing fake.py, run: uv run telegram-story make-fake fixtures
    fake.make_fake_exports(tmp_path)
    assert files(tmp_path) == files(FIXTURES)


def test_filler_scales_up(tmp_path):
    fake.make_fake_exports(tmp_path, filler=20_000)
    reader = ExportReader(tmp_path / "full_export")
    n = sum(1 for item in reader.items() if not isinstance(item, Chat))
    assert n == 112 + 20_000
    assert reader.problems == {} and reader.unknown_keys == {}


def test_inspect_prints_counts_but_no_content(capsys):
    code = main(["inspect", str(FIXTURES / "full_export"), str(FIXTURES / "main_export")])
    out = capsys.readouterr().out
    assert code == 0
    assert "32 of 32 match" in out
    assert "account info:      found" in out
    assert "from you 36 · from them 48 · sender unclear 0" in out
    # Nothing that identifies a person or says what was written.
    secrets = ["Sam", "Fake", "Alex", "Jordan", "Taylor", "Robin", "Old Friends", "Weather",
               "Hey! Sorry", "good night", "Funny Pics", "+000", str(fake.ME.id),
               str(fake.MAIN.id), "photo_1@", ".ogg"]
    for s in secrets:
        assert s not in out, s
    assert str(FIXTURES) not in out  # folder names only, never full paths
    assert "[1] full_export" in out


def test_inspect_flags_missing_account_info(tmp_path, capsys):
    data = json.loads((FIXTURES / "full_export" / "result.json").read_text(encoding="utf-8"))
    del data["personal_information"]
    (tmp_path / "result.json").write_text(json.dumps(data), encoding="utf-8")
    assert main(["inspect", str(tmp_path)]) == 0
    assert "MISSING" in capsys.readouterr().out


def test_inspect_flags_main_chat_from_another_account(tmp_path, capsys):
    data = json.loads((FIXTURES / "main_export" / "result.json").read_text(encoding="utf-8"))
    data["id"] = 1
    (tmp_path / "result.json").write_text(json.dumps(data), encoding="utf-8")
    main(["inspect", str(FIXTURES / "full_export"), str(tmp_path)])
    assert "NOT FOUND in the full export" in capsys.readouterr().out


def test_bad_path_is_a_clean_error(capsys):
    assert main(["inspect", "/nonexistent"]) == 1
    assert "No export found" in capsys.readouterr().err
