import json

import pytest

from core.project import Project, ProjectError, Step, list_templates, new_project_from_template


def test_roundtrip(tmp_path):
    project = Project(
        name="测试",
        rename_dir="game",
        seed_filenames=["cglist.csv"],
        steps=[
            Step.for_provider("from_cglist_csv", cglist_csv_filepath="{rename_dir}/data/main/cglist.csv"),
            Step.for_provider("duplicate_lower"),
        ],
    )
    path = project.save(tmp_path / "a.hxproj")
    loaded = Project.load(path)
    assert loaded.to_json() == project.to_json()
    assert loaded.resolved_rename_dir() == tmp_path / "game"
    assert loaded.resolved_hxnames_file() == tmp_path / "HxNames.lst"
    assert not (tmp_path / "a.hxproj.tmp").exists()


def test_expand_placeholders(tmp_path):
    project = Project(rename_dir="game", path=tmp_path / "p.hxproj")
    assert project.expand("{rename_dir}/data/main.csv") == str(tmp_path / "game" / "data" / "main.csv")
    assert project.expand(["{project_dir}/x"]) == [str(tmp_path / "x")]
    assert project.expand(True) is True
    with pytest.raises(ProjectError):
        Project().expand("{rename_dir}/x")


def test_step_params_follow_signature_and_reject_unknown():
    step = Step.for_provider("from_cglist_csv", cglist_csv_filepath="a.csv")
    assert list(step.params) == ["cglist_csv_filepath", "file_encoding"]
    assert step.round == 2
    with pytest.raises(ProjectError):
        Step.for_provider("from_cglist_csv", nope=1)


def test_steps_for_round_puts_every_round_steps_last():
    project = Project(steps=[
        Step.for_provider("duplicate_lower"),
        Step(provider="from_cglist_csv", round=2),
        Step(provider="from_soundlist_csv", round=2, enabled=False),
        Step(provider="scan_unhashed_directory", round=1),
    ])
    assert [s.provider for s in project.steps_for_round(2)] == ["from_cglist_csv", "duplicate_lower"]
    assert project.rounds() == [1, 2]


def test_validate_reports_problems():
    project = Project(rename_dir="x", steps=[
        Step(provider="nope"),
        Step(provider="from_cglist_csv", params={"bogus": 1}),
        Step(provider="from_soundlist_csv", enabled=False),
    ])
    issues = project.validate()
    assert any("未知的 provider" in i for i in issues)
    assert any("未知参数 bogus" in i for i in issues)
    assert any("缺少参数 cglist_csv_filepath" in i for i in issues)
    assert not any("soundlist" in i for i in issues)  # 停用的步骤不检查必填参数


def test_load_rejects_bad_files(tmp_path):
    bad = tmp_path / "bad.hxproj"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(ProjectError):
        Project.load(bad)
    bad.write_text(json.dumps({"format_version": 99}), encoding="utf-8")
    with pytest.raises(ProjectError):
        Project.load(bad)
    bad.write_text(json.dumps({"format_version": 1, "steps": [{"provider": "x", "round": 0}]}), encoding="utf-8")
    with pytest.raises(ProjectError):
        Project.load(bad)


def test_missing_inputs(tmp_path):
    (tmp_path / "game").mkdir()
    project = Project(rename_dir="game", path=tmp_path / "p.hxproj")
    step = Step.for_provider("from_cglist_csv", cglist_csv_filepath="{rename_dir}/cglist.csv")
    assert project.missing_inputs(step) == [str(tmp_path / "game" / "cglist.csv")]
    (tmp_path / "game" / "cglist.csv").write_text("")
    assert project.missing_inputs(step) == []


def test_dracu_template():
    assert "dracu" in list_templates()
    project = new_project_from_template("dracu", rename_dir="D:/dumps")
    assert project.validate() == []
    assert project.rounds() == [1, 2, 3, 4]
    assert project.steps[-1].provider == "duplicate_lower" and project.steps[-1].round is None
    assert "cglist.csv" in project.seed_filenames
    cglist = next(s for s in project.steps if s.provider == "from_cglist_csv")
    assert cglist.params["cglist_csv_filepath"] == "{rename_dir}/data/main/cglist.csv"
    assert cglist.note


def test_step_status_and_prerequisites(tmp_path):
    from core.project import STATUS_DISABLED, STATUS_INVALID, STATUS_READY, STATUS_WAITING

    (tmp_path / "game").mkdir()
    project = Project(rename_dir="game", path=tmp_path / "p.hxproj")
    step = Step.for_provider("from_cglist_csv", cglist_csv_filepath="{rename_dir}/cglist.csv")
    assert project.step_status(step)[0] == STATUS_WAITING
    (tmp_path / "game" / "cglist.csv").write_text("")
    assert project.step_status(step) == (STATUS_READY, [])
    step.params["cglist_csv_filepath"] = ""
    assert project.step_status(step) == (STATUS_INVALID, ["缺少参数 cglist_csv_filepath"])
    step.enabled = False
    assert project.step_status(step)[0] == STATUS_DISABLED

    pbds = Step.for_provider("scan_fgimage_pbds", fgimage_dir="{rename_dir}")
    project.steps = [pbds]
    assert project.missing_prerequisites(pbds) == ["scan_fgimage_stands"]
    project.steps.insert(0, Step.for_provider("scan_fgimage_stands", fgimage_dir="{rename_dir}"))
    assert project.missing_prerequisites(pbds) == []


def test_steps_compare_by_identity():
    a = Step.for_provider("duplicate_lower")
    b = Step.from_json(a.to_json())
    steps = [a, b]
    assert steps.index(b) == 1
    steps.remove(b)
    assert steps == [a]
