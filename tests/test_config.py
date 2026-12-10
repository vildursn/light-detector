import tomllib
from pathlib import Path

import pytest

from config import Config, load_config


def test_defaults():
    assert load_config() == Config()


def test_file_and_overrides(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text("camera_fov = 70\nheading_offset = 15.5\nmiss_tolerance_seconds = 1\nmin_blob_area = 9\n")
    cfg = load_config(f, {"camera_fov": 60.0, "heading_offset": None})
    assert cfg.camera_fov == 60.0
    assert cfg.heading_offset == 15.5
    assert cfg.miss_tolerance_seconds == 1.0
    assert cfg.min_blob_area == 9


def test_unknown_key_rejected(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text("nope = 1\n")
    with pytest.raises(ValueError, match="nope"):
        load_config(f)


def test_wrong_type_rejected(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('camera_fov = "wide"\n')
    with pytest.raises(ValueError, match="camera_fov"):
        load_config(f)
    with pytest.raises(ValueError, match="min_blob_area"):
        load_config(None, {"min_blob_area": 2.5})


def test_example_file_matches_defaults():
    path = Path(__file__).parent.parent / "config.example.toml"
    assert load_config(path) == Config()
    assert set(tomllib.loads(path.read_text())) <= set(Config.__dataclass_fields__)
