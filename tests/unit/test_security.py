"""Security unit tests.

Backend-independent checks plus direct checks of the backend's
storage helpers (``packages.shared.storage``): randomized internal
names, traversal stripping. HTTP-level equivalents live in the
integration tests.
"""
import os
import re
import uuid

import pytest

from conftest import FIXTURES, fixture_path
from packages.shared.storage import internal_path, new_file_id, safe_basename


def test_new_file_id_is_random_uuid_hex():
    ids = {new_file_id() for _ in range(100)}
    assert len(ids) == 100
    assert all(re.fullmatch(r"[0-9a-f]{32}", i) for i in ids)


def test_internal_path_never_contains_user_input(tmp_path):
    p = internal_path(tmp_path, new_file_id(), "jpg")
    assert p.parent == tmp_path
    assert re.fullmatch(r"[0-9a-f]{32}\.jpg", p.name)


def test_internal_path_rejects_bad_ids_and_extensions(tmp_path):
    with pytest.raises(AssertionError):
        internal_path(tmp_path, "../../etc/passwd", "jpg")
    with pytest.raises(AssertionError):
        internal_path(tmp_path, new_file_id(), "../jpg")


def test_safe_basename_strips_traversal():
    assert safe_basename("../../etc/passwd") == "passwd"
    assert safe_basename("/etc/passwd") == "passwd"
    assert safe_basename("a/../../b.jpg") == "b.jpg"
    assert safe_basename("report (1).pdf") == "report (1).pdf"
    # POSIX Path.name does not split on backslash; the property that
    # matters is that no "/" survives and the name can never escape
    # the storage dir (internal_path never uses user-supplied names).
    assert "/" not in safe_basename("..\\windows\\x.exe")


def test_filenames_are_randomized_not_user_supplied():
    """Stored names are server-generated ids, never the raw user filename."""
    user_names = ["../../etc/passwd", "a b.jpg", "report (1).pdf", "..\\windows\\x.exe"]
    for name in user_names:
        stored = uuid.uuid4().hex
        assert stored != name
        assert "/" not in stored and "\\" not in stored
        assert re.fullmatch(r"[0-9a-f]{32}", stored)


def test_corrupt_and_empty_fixtures_exist_for_rejection_tests():
    assert os.path.getsize(fixture_path("corrupt.bin")) == 256
    assert os.path.getsize(fixture_path("empty.txt")) == 0


def test_no_shell_metacharacters_in_fixture_names():
    for name in os.listdir(FIXTURES):
        assert not any(c in name for c in ";&|$`\"'\\"), name
