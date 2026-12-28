"""Manual import with "replace" ticked: whatever the batch asks (volumes shifted by one, two swapped, a client that
refuses, a disk that stops), every file is still there afterwards, and nothing is hidden without its replacement."""
import errno
import os

import pytest
import test_manual_import
from test_manual_import import CSRF, as_user

lib = test_manual_import.lib
S = "Hana Saga"


def vol(n):
    return f"{S} T{n:02d}.cbz"


def batch(*choices, replace=True, folder=S):
    return {"items": [{"root": "manga:fr", "path": path, "target": {"folder": folder}, "volume": v, "replace": replace}
                      for path, v in choices]}


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_text() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture()
def shelf(lib):
    main, _, root, qb, _ = lib
    client = as_user(main, "admin")

    def put(*names, folder=S):
        for p in sorted(root.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
        qb["files"]["h1"] = []
        for name in names:
            path = root / name if "/" in name or name.startswith("new") else root / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"was {name}")
        return sorted(tree(root).values())

    def send(body):
        r = client.post("/api/admin/manual-import", json=body, headers=CSRF)
        assert r.status_code == 200, r.text
        return r.json()
    return root, qb, client, put, send


@pytest.mark.parametrize("backwards", [False, True])
def test_volumes_shifted_by_one(shelf, backwards):
    root, _, client, put, send = shelf
    before = put(vol(1), vol(2), vol(3), vol(4))
    choices = [(f"{S}/{vol(n)}", n + 1) for n in (1, 2, 3)]
    body = batch(*(reversed(choices) if backwards else choices))
    shown = client.post("/api/admin/manual-import/plan", json=body, headers=CSRF).json()["items"]
    assert {p["path"]: p["to"] for p in shown} == {f"{S}/{vol(n)}": f"{S}/{vol(n + 1)}" for n in (1, 2, 3)}
    assert [p["owned"] for p in shown if p["replace"]] == [[vol(4)]]  # the only file really replaced
    report = send(body)
    assert (report["moved"], report["replaced"], report["skipped"]) == (3, 1, [])
    assert tree(root / S) == {vol(2): f"was {vol(1)}", vol(3): f"was {vol(2)}", vol(4): f"was {vol(3)}",
                              f"{vol(4)}.replaced": f"was {vol(4)}"}
    assert sorted(tree(root).values()) == before


def test_two_volumes_swapped_and_a_ring_of_three(shelf):
    root, _, _, put, send = shelf
    before = put(vol(1), vol(2))
    assert send(batch((f"{S}/{vol(1)}", 2), (f"{S}/{vol(2)}", 1)))["moved"] == 2
    assert tree(root / S) == {vol(1): f"was {vol(2)}", vol(2): f"was {vol(1)}"}
    before = put(vol(1), vol(2), vol(3))
    assert send(batch((f"{S}/{vol(1)}", 2), (f"{S}/{vol(2)}", 3), (f"{S}/{vol(3)}", 1)))["moved"] == 3
    assert tree(root / S) == {vol(1): f"was {vol(3)}", vol(2): f"was {vol(1)}", vol(3): f"was {vol(2)}"}
    assert sorted(tree(root).values()) == before


@pytest.mark.parametrize("stop", range(1, 5))
@pytest.mark.parametrize("choices", [((1, 2), (2, 1)), ((1, 2), (2, 3), (3, 4))])
def test_a_disk_that_stops_in_the_middle_loses_and_hides_nothing(shelf, monkeypatch, choices, stop):
    import tidy
    root, _, _, put, send = shelf
    before = put(*[vol(n) for n in (1, 2, 3, 4)])
    whole, real, calls = tree(root), tidy.rename_on_disk, []

    def rename(src, dst):
        calls.append(src)
        if len(calls) == stop:  # that one only: the way back works
            raise OSError(errno.EIO, "read error")
        real(src, dst)
    monkeypatch.setattr(tidy, "rename_on_disk", rename)
    report = send(batch(*[(f"{S}/{vol(a)}", b) for a, b in choices]))
    after = tree(root)
    assert sorted(after.values()) == before
    if len(calls) >= stop:
        assert report["skipped"]
    if len(choices) == 2 and stop <= 3:  # a swap is made whole or not at all
        assert after == whole and report["moved"] == 0
    for name, text in after.items():  # a hidden file has its replacement in sight
        if name.endswith(".replaced"):
            assert name.split(".cbz")[0] + ".cbz" in after, (name, text)


def test_a_replacement_the_client_refuses_leaves_the_old_file_in_place(shelf, lib, monkeypatch):
    main = lib[0]
    root, qb, _, put, send = shelf
    put(vol(1), "New.Rel/Hana v1 HQ.cbz")
    qb["files"]["h1"] = ["New.Rel/Hana v1 HQ.cbz"]
    whole = tree(root)

    async def refused(h, old, new):
        raise ValueError("this client cannot rename")
    monkeypatch.setattr(main.svc.qbit, "rename_file", refused)
    report = send(batch(("New.Rel/Hana v1 HQ.cbz", 1)))
    assert report["moved"] == report["replaced"] == 0 and report["skipped"][0]["reason"] == "refused"
    assert tree(root) == whole


def test_a_second_and_third_replacement_keep_every_older_file(shelf):
    root, _, _, put, send = shelf
    before = put(vol(1), "new1.cbz", "new2.cbz", "new3.cbz")
    for n in (1, 2, 3):
        assert send(batch((f"new{n}.cbz", 1)))["replaced"] == 1
    assert tree(root / S) == {vol(1): "was new3.cbz", f"{vol(1)}.replaced": f"was {vol(1)}",
                              f"{vol(1)}.2.replaced": "was new1.cbz", f"{vol(1)}.3.replaced": "was new2.cbz"}
    assert sorted(tree(root).values()) == before


def test_two_files_for_one_volume_and_no_replace(shelf):
    root, _, _, put, send = shelf
    before = put(vol(1), "new1.cbz", "new2.cbz")
    send(batch(("new1.cbz", 1), ("new2.cbz", 1)))  # both kept in sight: only the old one is replaced
    assert set(tree(root / S)) == {vol(1), f"{S} T01+2.cbz", f"{vol(1)}.replaced"}
    assert sorted(tree(root).values()) == before
    before = put(vol(1), vol(2), vol(3))
    send(batch((f"{S}/{vol(1)}", 2), (f"{S}/{vol(2)}", 3), replace=False))
    assert sorted(tree(root).values()) == before and not [n for n in tree(root) if n.endswith(".replaced")]


def test_a_file_moved_to_another_series_and_replaced_by_another(shelf):
    root, _, _, put, send = shelf
    before = put(vol(1), "new1.cbz")
    body = batch(("new1.cbz", 1))
    body["items"] += batch((f"{S}/{vol(1)}", 1), folder="Kumo no Hana")["items"]
    assert send(body)["moved"] == 2
    assert tree(root) == {f"{S}/{vol(1)}": "was new1.cbz", "Kumo no Hana/Kumo no Hana T01.cbz": f"was {vol(1)}"}
    assert sorted(tree(root).values()) == before


def test_a_folder_that_cannot_be_written_is_reported(shelf):
    root, _, client, put, send = shelf
    put("new1.cbz")
    os.chmod(root, 0o555)
    try:
        report = send(batch(("new1.cbz", 1)))
    finally:
        os.chmod(root, 0o755)
    assert report["moved"] == 0 and report["skipped"] == [{"path": "new1.cbz", "reason": "error"}]
    assert tree(root) == {"new1.cbz": "was new1.cbz"}


def test_the_reason_of_a_file_that_did_not_move_is_known_to_the_page():
    from pathlib import Path
    app = Path(__file__).parent.parent / "app"
    text = "\n".join(p.read_text() for p in (app / "static").rglob("*.js")) + (app / "i18n.py").read_text()
    assert "replace_failed" in text


def test_nothing_is_imported_while_a_tidy_runs(shelf):
    import tidy
    root, _, client, put, _ = shelf
    put("new1.cbz")
    tidy.state["running"] = True
    try:
        assert client.post("/api/admin/manual-import", json=batch(("new1.cbz", 1)), headers=CSRF).status_code == 409
    finally:
        tidy.state["running"] = False
    assert tree(root) == {"new1.cbz": "was new1.cbz"}
