import shutil
import subprocess

import pytest
from PIL import Image

from autopost.media import MediaError, check_caption, prepare_post

from .conftest import make_image


def test_png_to_jpeg(tmp_path):
    src = make_image(tmp_path / "s.png")
    kind, files, warns = prepare_post([src], tmp_path / "out")
    assert kind == "IMAGE" and files[0][0].endswith(".jpg") and warns == []
    with Image.open(files[0][0]) as im:
        assert im.format == "JPEG" and im.size == (1080, 1350)


def test_tall_image_padded(tmp_path):
    src = make_image(tmp_path / "s.png", size=(1080, 1920))
    _, files, warns = prepare_post([src], tmp_path / "out")
    with Image.open(files[0][0]) as im:
        assert abs(im.width / im.height - 0.8) < 0.01
    assert "4:5" in warns[0]


def test_carousel_ratio_warning_and_limit(tmp_path):
    a = make_image(tmp_path / "a.png")
    b = make_image(tmp_path / "b.png", size=(1080, 1080))
    kind, files, warns = prepare_post([a, b], tmp_path / "out")
    assert kind == "CAROUSEL" and len(files) == 2
    assert any("nisbati" in w for w in warns)
    with pytest.raises(MediaError):
        prepare_post([a] * 11, tmp_path / "out2")
    with pytest.raises(MediaError):
        (tmp_path / "x.txt").write_text("x")
        prepare_post([tmp_path / "x.txt"], tmp_path / "out3")


def test_caption_checks():
    assert check_caption("salom #a #b") == []
    assert check_caption(" ".join(f"#t{i}" for i in range(31)))
    assert check_caption("x" * 2201)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg yo'q")
def test_video_checks(tmp_path):
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=1080x1920:d=4",
                    "-f", "lavfi", "-i", "sine=d=4", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(v)], check=True)
    kind, files, warns = prepare_post([v], tmp_path / "out")
    assert kind == "REELS" and warns == []
    w = tmp_path / "w.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=1280x720:d=2",
                    "-c:v", "libx264", str(w)], check=True)
    _, _, warns = prepare_post([w], tmp_path / "out2")
    assert any("3 soniya" in x for x in warns) and any("9:16" in x for x in warns)


def test_real_chopet_slides(tmp_path):
    from pathlib import Path
    slides = sorted(Path("/mnt/project-files/chopet").glob("slayd-*.png"))
    if not slides:
        pytest.skip("slaydlar yo'q")
    kind, files, warns = prepare_post(slides, tmp_path / "out")
    assert kind == "CAROUSEL" and len(files) == len(slides) and warns == []
