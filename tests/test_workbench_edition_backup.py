"""The local --state bridge must keep the edition binding intact."""

import json

import pytest

from aegean.io.workbench import load_workbench_backup, save_workbench_backup


@pytest.mark.parametrize("header", [{}, {"edition": "bundled"}, {"workspaceId": "custom"},
                                    {"edition": "custom", "workspaceId": "custom"}])
def test_preserve_workspace_markers(tmp_path, header):
    file = tmp_path / "research.json"
    raw = {"kind": "linear-a-workbench-backup", "version": 1, **header,
           "data": {"notes": [{"id": "n"}], "reading-proposals": [{"id": "HT1"}]}}
    backup = load_workbench_backup(raw)
    backup.notes.append({"id": "n2"})
    save_workbench_backup(backup, file)
    saved = json.loads(file.read_text(encoding="utf-8"))
    assert {k: saved[k] for k in ("workspaceId", "edition") if k in saved} == header
    assert len(saved["data"]["notes"]) == 2
    assert saved["data"]["reading-proposals"] == [{"id": "HT1"}]
    assert load_workbench_backup(file).to_dict() == saved


@pytest.mark.parametrize("marker", [None, [], 1, "", "other"])
def test_reject_bad_or_contradictory_markers_before_overwrite(tmp_path, marker):
    path = tmp_path / "state.json"
    path.write_text("previous", encoding="utf-8")
    payload = {"kind": "linear-a-workbench-backup", "version": 1,
               "edition": "bundled", "data": {"workspace-id": marker}}
    with pytest.raises(ValueError, match="workspace marker"):
        save_workbench_backup(payload, path)
    assert path.read_text(encoding="utf-8") == "previous"


def test_preserve_full_edition_and_nested_marker(tmp_path):
    file = tmp_path / "workspace.json"
    edition = "ab" * 32
    payload = {"kind": "linear-a-workbench-backup", "version": 1,
               "edition": edition, "workspaceId": edition,
               "data": {"workspace-id": edition, "notes": [{"id": "first"}]}}
    save_workbench_backup(load_workbench_backup(payload), file)
    saved = json.loads(file.read_text(encoding="utf-8"))
    assert saved["workspaceId"] == saved["edition"] == saved["data"]["workspace-id"] == edition
