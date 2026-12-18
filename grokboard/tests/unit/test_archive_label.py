"""Archive filenames follow the terminal status and omit router files."""

from pathlib import Path

from grokboard.archive import NOT_VALIDATED_NAME, VALIDATED_NAME, layer_markers, pack_archive


def _touch(path: Path, text: str = "x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _fixture(root: Path, *, with_board: bool) -> Path:
    run = root / "run"
    _touch(run / "schematic" / "attempt-0" / "board.kicad_sch", "(kicad_sch)")
    _touch(run / "schematic" / "attempt-0" / "erc.json", "{}")
    if with_board:
        board = run / "board" / "attempt-0"
        _touch(board / "board.kicad_pro", "{}")
        _touch(board / "board.kicad_pcb", "(kicad_pcb)")
        _touch(board / "board.dsn", "dsn")
        _touch(board / "board.ses", "ses")
        _touch(board / "drc.json", "{}")
        _touch(board / "render.png", "png")
    return run


def _fake_gerbers(board: Path, output: Path):
    output.mkdir(parents=True, exist_ok=True)
    for marker in layer_markers():
        (output / f"board-{marker}.gbr").write_text("gbr", encoding="utf-8")


def _fake_drill(board: Path, output: Path):
    output.mkdir(parents=True, exist_ok=True)
    (output / "board.drl").write_text("drl", encoding="utf-8")


def test_validated_zip_is_the_only_name(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("grokboard.archive.kicad_tools.export_gerbers", _fake_gerbers)
    monkeypatch.setattr("grokboard.archive.kicad_tools.export_drill", _fake_drill)
    run = _fixture(tmp_path, with_board=True)
    packed = pack_archive(run, "validated")
    assert packed is not None
    assert packed.path.name == VALIDATED_NAME
    assert not (run / "archive" / NOT_VALIDATED_NAME).exists()
    import zipfile

    names = zipfile.ZipFile(packed.path).namelist()
    for suffix in (".kicad_pro", ".kicad_sch", ".kicad_pcb", "erc.json", "drc.json", "render.png"):
        assert any(name.endswith(suffix) for name in names)
    for marker in layer_markers():
        assert any(marker in name for name in names)
    assert any(name.endswith(".drl") for name in names)
    assert not any(name.endswith(".dsn") or name.endswith(".ses") for name in names)


def test_failed_runs_use_the_not_validated_name(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("grokboard.archive.kicad_tools.export_gerbers", _fake_gerbers)
    monkeypatch.setattr("grokboard.archive.kicad_tools.export_drill", _fake_drill)
    schematic = _fixture(tmp_path / "sch", with_board=False)
    packed = pack_archive(schematic, "failed_schematic")
    assert packed is not None
    assert packed.path.name == NOT_VALIDATED_NAME
    assert not (schematic / "archive" / VALIDATED_NAME).exists()

    board = _fixture(tmp_path / "board", with_board=True)
    packed_board = pack_archive(board, "failed_board")
    assert packed_board is not None
    assert packed_board.path.name == NOT_VALIDATED_NAME
    assert not (board / "archive" / VALIDATED_NAME).exists()


def test_refused_without_files_writes_no_zip(tmp_path: Path) -> None:
    run = tmp_path / "empty"
    run.mkdir()
    assert pack_archive(run, "refused") is None
    assert not (run / "archive").exists()


def test_in_progress_does_not_write_validated(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("grokboard.archive.kicad_tools.export_gerbers", _fake_gerbers)
    monkeypatch.setattr("grokboard.archive.kicad_tools.export_drill", _fake_drill)
    run = _fixture(tmp_path, with_board=True)
    assert pack_archive(run, "building_board") is None
    assert not (run / "archive" / VALIDATED_NAME).exists()
