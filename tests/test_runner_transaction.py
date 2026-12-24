"""Unit tests for transactional test file writing and rollback."""

from pathlib import Path

import pytest

from diff2test.runner import TestFileTransaction


def test_transaction_rolls_back_file_and_empty_dirs_when_uncommitted(tmp_path: Path) -> None:
    rel = Path("tests/nested/sub/test_mod.py")
    with TestFileTransaction(tmp_path, rel) as tx:
        tx.write("def test_ok(): assert 1 == 1")
        assert (tmp_path / rel).is_file()

    assert not (tmp_path / rel).exists()
    assert not (tmp_path / "tests" / "nested").exists()
    assert not (tmp_path / "tests").exists()


def test_transaction_rolls_back_on_exception(tmp_path: Path) -> None:
    rel = Path("tests/test_err.py")
    with pytest.raises(RuntimeError, match="boom"), TestFileTransaction(tmp_path, rel) as tx:
        tx.write("def test_x(): assert 1 == 1")
        raise RuntimeError("boom")

    assert not (tmp_path / rel).exists()


def test_transaction_commit_and_keep_on_failure_retain_file(tmp_path: Path) -> None:
    rel_ok = Path("tests/test_ok.py")
    with TestFileTransaction(tmp_path, rel_ok) as tx:
        tx.write("def test_ok(): assert 1 == 1")
        tx.commit()
    assert (tmp_path / rel_ok).is_file()

    rel_keep = Path("tests/test_keep.py")
    with TestFileTransaction(tmp_path, rel_keep, keep_on_failure=True) as tx:
        tx.write("def test_fail(): assert 1 == 2")
    assert (tmp_path / rel_keep).is_file()


def test_transaction_refuses_to_overwrite_existing_file(tmp_path: Path) -> None:
    existing = tmp_path / "tests" / "test_existing.py"
    existing.parent.mkdir(parents=True)
    existing.write_text("# precious test\n", encoding="utf-8")

    with (
        pytest.raises(FileExistsError, match="Refusing to overwrite"),
        TestFileTransaction(tmp_path, Path("tests/test_existing.py")),
    ):
        pass

    assert existing.read_text(encoding="utf-8") == "# precious test\n"


def test_transaction_updates_managed_file_and_restores_on_rollback(tmp_path: Path) -> None:
    from diff2test.context_builder import prepend_managed_header

    managed_rel = Path("tests/test_managed.py")
    managed_abs = tmp_path / managed_rel
    managed_abs.parent.mkdir(parents=True)
    original = prepend_managed_header(
        "def test_old(): assert 1 == 1\n",
        "python",
        "0123456789abcdef",
        source_path="src/managed.py",
    )
    managed_abs.write_text(original, encoding="utf-8")

    with TestFileTransaction(
        tmp_path,
        managed_rel,
        allow_update_managed=True,
        expected_source_path="src/managed.py",
    ) as tx:
        tx.write("# diff2test:managed source_sha256=fedcba9876543210\ndef test_bad(): pass\n")

    assert managed_abs.read_text(encoding="utf-8") == original

    updated = prepend_managed_header(
        "def test_new(): assert 2 == 2\n",
        "python",
        "fedcba9876543210",
        source_path="src/managed.py",
    )
    with TestFileTransaction(
        tmp_path,
        managed_rel,
        allow_update_managed=True,
        expected_source_path="src/managed.py",
    ) as tx:
        tx.write(updated)
        tx.commit()

    assert managed_abs.read_text(encoding="utf-8") == updated

    # Manual edit invalidates test_sha256 -> refused even when allow_update_managed=True.
    managed_abs.write_text(updated + "# user edit\n", encoding="utf-8")
    with (
        pytest.raises(FileExistsError, match="Refusing to overwrite"),
        TestFileTransaction(
            tmp_path,
            managed_rel,
            allow_update_managed=True,
            expected_source_path="src/managed.py",
        ),
    ):
        pass

    human_rel = Path("tests/test_human.py")
    (tmp_path / human_rel).write_text("# handwritten\n", encoding="utf-8")
    with (
        pytest.raises(FileExistsError, match="Refusing to overwrite"),
        TestFileTransaction(
            tmp_path,
            human_rel,
            allow_update_managed=True,
            expected_source_path="src/human.py",
        ),
    ):
        pass
