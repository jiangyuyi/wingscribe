"""
Unit tests for ExifWriter module.

Tests cover:
- Metadata writing
- Tag handling
- Error handling
"""

import pytest
import tempfile
import os
from pathlib import Path
from unittest.mock import patch, MagicMock
from PIL import Image

from src.metadata.exif_writer import ExifWriter


@pytest.fixture
def resolved_exiftool(monkeypatch):
    """Subprocess unit tests must not depend on the host's installed tools."""
    monkeypatch.setattr(ExifWriter, '_resolve_exiftool', lambda self: 'exiftool')


def _capture_argfile(captured_lines):
    def _runner(cmd, check=True, capture_output=True, text=False):
        argfile = Path(cmd[cmd.index("-@") + 1])
        captured_lines.append(argfile.read_text(encoding="utf-8").splitlines())
        return MagicMock(returncode=0)
    return _runner


@pytest.mark.usefixtures('resolved_exiftool')
class TestExifWriter:
    """Test ExifWriter class."""

    @pytest.fixture
    def test_image(self):
        """Create a temporary test image."""
        with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False) as f:
            img = Image.new('RGB', (100, 100), color=(255, 0, 0))
            img.save(f.name)
            yield f.name
        if os.path.exists(f.name):
            os.remove(f.name)

    def test_init(self):
        """Test initialization."""
        writer = ExifWriter("exiftool")
        assert writer.exiftool_path == "exiftool"

    def test_init_default_path(self):
        """Test default exiftool path."""
        writer = ExifWriter()
        assert writer.exiftool_path == "exiftool"

    @patch('subprocess.run')
    def test_write_metadata_success(self, mock_run, test_image):
        """Test successful metadata write."""
        captured = []
        mock_run.side_effect = _capture_argfile(captured)

        writer = ExifWriter("exiftool")
        tags = {
            "XPTitle": "Test Title",
            "XPKeywords": ["bird", "nature"]
        }
        result = writer.write_metadata(test_image, tags)
        assert result is True
        mock_run.assert_called_once()
        lines = captured[0]
        assert "-XPTitle=Test Title" in lines
        assert "-XPKeywords=bird" in lines
        assert "-XPKeywords=nature" in lines
        assert str(test_image) == lines[-1]

    @patch('subprocess.run')
    def test_write_metadata_with_list_tags(self, mock_run, test_image):
        """Test writing metadata with list tags."""
        captured = []
        mock_run.side_effect = _capture_argfile(captured)

        writer = ExifWriter("exiftool")
        tags = {
            "XPKeywords": ["bird", "nature", "wildlife"]
        }
        result = writer.write_metadata(test_image, tags)
        assert result is True
        lines = captured[0]
        assert [l for l in lines if l.startswith("-XPKeywords=")] == [
            "-XPKeywords=bird",
            "-XPKeywords=nature",
            "-XPKeywords=wildlife",
        ]

    @patch('subprocess.run')
    def test_write_metadata_with_none_values(self, mock_run, test_image):
        """Test writing metadata ignores None values."""
        captured = []
        mock_run.side_effect = _capture_argfile(captured)

        writer = ExifWriter("exiftool")
        tags = {
            "XPTitle": "Test",
            "XPKeywords": None
        }
        result = writer.write_metadata(test_image, tags)
        assert result is True
        lines = captured[0]
        assert "-XPTitle=Test" in lines
        assert not any(l.startswith("-XPKeywords=") for l in lines)

    @patch('subprocess.run')
    def test_write_metadata_with_empty_string(self, mock_run, test_image):
        """Test writing metadata handles empty strings."""
        captured = []
        mock_run.side_effect = _capture_argfile(captured)

        writer = ExifWriter("exiftool")
        tags = {
            "XPTitle": "",
            "XPKeywords": "test"
        }
        result = writer.write_metadata(test_image, tags)
        assert result is True
        lines = captured[0]
        assert "-XPTitle=" in lines
        assert "-XPKeywords=test" in lines


class TestExifWriterExiftoolNotFound:
    """Test exiftool not found scenario."""

    @patch('shutil.which')
    def test_write_metadata_exiftool_not_found(self, mock_which, tmp_path, monkeypatch):
        """Test handling when exiftool is not found."""
        mock_which.return_value = None
        monkeypatch.delenv("EXIFTOOL_PATH", raising=False)
        monkeypatch.setattr("src.metadata.exif_writer.APP_ROOT", tmp_path)

        writer = ExifWriter("exiftool")
        result = writer.write_metadata("/tmp/test.jpg", {"XPTitle": "Test"})
        assert result is False

    @patch('shutil.which', return_value=None)
    def test_resolve_exiftool_finds_repo_bundled_binary(self, _mock_which, tmp_path, monkeypatch):
        """Fallback resolves bundled installer/tools/exiftool.exe and prefers tools/exiftool.exe."""
        monkeypatch.delenv("EXIFTOOL_PATH", raising=False)
        monkeypatch.setattr("src.metadata.exif_writer.APP_ROOT", tmp_path)

        repo_bin = tmp_path / "installer" / "tools" / "exiftool.exe"
        repo_bin.parent.mkdir(parents=True)
        repo_bin.write_bytes(b"stub")

        writer = ExifWriter("exiftool")
        assert writer._resolve_exiftool() == str(repo_bin)

        packaged_bin = tmp_path / "tools" / "exiftool.exe"
        packaged_bin.parent.mkdir(parents=True)
        packaged_bin.write_bytes(b"stub")
        assert writer._resolve_exiftool() == str(packaged_bin)

    @patch('shutil.which', return_value=None)
    def test_resolve_exiftool_finds_macos_homebrew_binary(self, _mock_which, tmp_path, monkeypatch):
        """On POSIX (macOS), fallback probes Homebrew exiftool locations."""
        from pathlib import Path

        monkeypatch.delenv("EXIFTOOL_PATH", raising=False)
        monkeypatch.setattr("src.metadata.exif_writer.APP_ROOT", tmp_path)
        monkeypatch.setattr("src.metadata.exif_writer.os.name", "posix")

        orig_is_file = Path.is_file
        monkeypatch.setattr(
            Path,
            "is_file",
            lambda self: str(self).replace("\\", "/") == "/opt/homebrew/bin/exiftool" or orig_is_file(self),
        )

        writer = ExifWriter("exiftool")
        assert writer._resolve_exiftool().replace("\\", "/") == "/opt/homebrew/bin/exiftool"


@pytest.mark.usefixtures('resolved_exiftool')
class TestExifWriterErrorHandling:
    """Test error handling."""

    @patch('subprocess.run')
    def test_write_metadata_subprocess_error(self, mock_run):
        """Test handling subprocess errors."""
        import subprocess
        mock_run.side_effect = subprocess.CalledProcessError(1, "exiftool")

        with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False) as f:
            img = Image.new('RGB', (100, 100), color=(255, 0, 0))
            img.save(f.name)

            writer = ExifWriter("exiftool")
            result = writer.write_metadata(f.name, {"XPTitle": "Test"})
            assert result is False
            mock_run.assert_called_once()

        if os.path.exists(f.name):
            os.remove(f.name)

    @patch('subprocess.run')
    def test_write_metadata_general_error(self, mock_run):
        """Test handling general errors."""
        mock_run.side_effect = Exception("Unknown error")

        with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False) as f:
            img = Image.new('RGB', (100, 100), color=(255, 0, 0))
            img.save(f.name)

            writer = ExifWriter("exiftool")
            result = writer.write_metadata(f.name, {"XPTitle": "Test"})
            assert result is False
            mock_run.assert_called_once()

        if os.path.exists(f.name):
            os.remove(f.name)


@pytest.mark.usefixtures('resolved_exiftool')
class TestExifWriterEncoding:
    """Test encoding handling."""

    @pytest.fixture
    def test_image_encoding(self):
        """Create a temporary test image."""
        with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False) as f:
            img = Image.new('RGB', (100, 100), color=(255, 0, 0))
            img.save(f.name)
            yield f.name
        if os.path.exists(f.name):
            os.remove(f.name)

    @patch('subprocess.run')
    def test_write_metadata_chinese_chars(self, mock_run, test_image_encoding):
        """Test writing metadata with Chinese characters."""
        captured = []
        mock_run.side_effect = _capture_argfile(captured)

        writer = ExifWriter("exiftool")
        tags = {
            "XPTitle": "测试标题",
            "XPKeywords": ["鸟类", "自然"]
        }
        result = writer.write_metadata(test_image_encoding, tags)
        assert result is True
        lines = captured[0]
        assert "-XPTitle=测试标题" in lines
        assert "-XPKeywords=鸟类" in lines
        assert "-XPKeywords=自然" in lines

    @patch('subprocess.run')
    def test_write_metadata_newlines_escaped(self, mock_run, test_image_encoding):
        """Test that newlines are properly escaped."""
        captured = []
        mock_run.side_effect = _capture_argfile(captured)

        writer = ExifWriter("exiftool")
        tags = {
            "XPTitle": "Line1\nLine2"
        }
        result = writer.write_metadata(test_image_encoding, tags)
        assert result is True
        assert "-E" in captured[0]
        assert "-XPTitle=Line1&#xa;Line2" in captured[0]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
