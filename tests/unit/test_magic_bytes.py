"""Magic-byte validation tests.

Layer 1 (backend-independent): the fixtures themselves must start with
the magic bytes the API is expected to accept/reject.
Layer 2 (backend): ``packages.shared.magic.detect_format`` — the exact
function the upload path uses — exercised directly against the fixtures.
"""
import os

import pytest

from conftest import fixture_path
from packages.shared.magic import detect_format

EXPECTED_MAGIC = {
    "sample.jpg": bytes.fromhex("FFD8FF"),
    "sample.png": bytes.fromhex("89504E47"),
    "sample.pdf": b"%PDF",
    "sample.xlsx": bytes.fromhex("504B0304"),  # ZIP container
    "sample.docx": bytes.fromhex("504B0304"),
}

# fixture -> (extension passed to detect_format, expected detected format)
EXPECTED_FORMAT = {
    "sample.jpg": ("jpg", "jpg"),
    "sample.png": ("png", "png"),
    "sample.pdf": ("pdf", "pdf"),
    "sample.xlsx": ("xlsx", "xlsx"),
    "sample.docx": ("docx", "docx"),
    "sample.csv": ("csv", "csv"),
}


@pytest.mark.parametrize("name,magic", EXPECTED_MAGIC.items())
def test_fixture_starts_with_expected_magic_bytes(name, magic):
    with open(fixture_path(name), "rb") as f:
        head = f.read(len(magic))
    assert head == magic, f"{name} should start with {magic.hex()}"


def test_corrupt_fixture_matches_no_known_magic():
    known = list(EXPECTED_MAGIC.values())
    with open(fixture_path("corrupt.bin"), "rb") as f:
        head = f.read(8)
    assert not any(head.startswith(m) for m in known)


def test_empty_fixture_has_no_magic_bytes():
    assert os.path.getsize(fixture_path("empty.txt")) == 0


@pytest.mark.parametrize("name,expected", EXPECTED_FORMAT.items())
def test_detect_format_accepts_fixture(name, expected):
    ext, fmt = expected
    with open(fixture_path(name), "rb") as f:
        data = f.read()
    assert detect_format(data, ext) == fmt


def test_detect_format_rejects_corrupt():
    with open(fixture_path("corrupt.bin"), "rb") as f:
        data = f.read()
    assert detect_format(data, "bin") is None


def test_detect_format_rejects_empty():
    assert detect_format(b"", "txt") is None


def test_detect_format_ignores_extension_for_renamed_executable():
    # A JPEG renamed to .pdf must still detect as jpg (magic wins).
    with open(fixture_path("sample.jpg"), "rb") as f:
        data = f.read()
    assert detect_format(data, "pdf") == "jpg"
