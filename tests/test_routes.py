"""Pytest tests for transcription routes."""
import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from fastapi.testclient import TestClient
from httpx import AsyncClient, ASGITransport

import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.main import app
from app.routes import transcribe
from app.models import TaskStatus


@pytest.fixture
def mock_settings():
    """Mock settings for testing."""
    with patch('app.config.settings') as mock:
        mock.api_key_set = True
        mock.OPENAI_API_KEY = "test-api-key"
        mock.UPLOAD_DIR = Path("/tmp/test_uploads")
        mock.MAX_FILE_SIZE_BYTES = 500 * 1024 * 1024
        mock.WHISPER_MODEL = "whisper-1"
        mock.LOG_LEVEL = "INFO"
        yield mock


@pytest.fixture
def client():
    """Create test client."""
    return TestClient(app)


class TestTranscribeURL:
    """Tests for /transcribe/url endpoint."""

    def test_transcribe_url_missing_api_key(self):
        """Test that missing API key returns 500 error."""
        with patch('app.routes.transcribe.settings') as mock_settings:
            mock_settings.api_key_set = False

            response = TestClient(app).post(
                "/transcribe/url",
                json={"video_url": "https://example.com/video.mp4"}
            )

            assert response.status_code == 500
            assert "API key not configured" in response.json()["detail"]

    def test_transcribe_url_invalid_json(self):
        """Test that invalid JSON returns 422 error."""
        with patch('app.routes.transcribe.settings') as mock_settings:
            mock_settings.api_key_set = True

            response = TestClient(app).post(
                "/transcribe/url",
                content="not valid json",
                headers={"Content-Type": "application/json"}
            )

            assert response.status_code == 422

    def test_transcribe_url_missing_video_url(self):
        """Test that missing video_url returns 422 error."""
        with patch('app.routes.transcribe.settings') as mock_settings:
            mock_settings.api_key_set = True

            response = TestClient(app).post(
                "/transcribe/url",
                json={}
            )

            assert response.status_code == 422

    @patch('app.routes.transcribe.process_url_transcription')
    def test_transcribe_url_success(self, mock_process, mock_settings):
        """Test successful URL transcription request."""
        mock_settings.api_key_set = True
        mock_process.return_value = None

        response = TestClient(app).post(
            "/transcribe/url",
            json={"video_url": "https://example.com/video.mp4"}
        )

        assert response.status_code == 200
        data = response.json()
        assert "task_id" in data
        assert data["status"] == "pending"


class TestTranscribeUpload:
    """Tests for /transcribe/upload endpoint."""

    def test_transcribe_upload_missing_api_key(self):
        """Test that missing API key returns 500 error."""
        with patch('app.routes.transcribe.settings') as mock_settings:
            mock_settings.api_key_set = False

            response = TestClient(app).post(
                "/transcribe/upload",
            )

            assert response.status_code == 500
            assert "API key not configured" in response.json()["detail"]

    def test_transcribe_upload_no_file(self):
        """Test that missing file returns 422 error."""
        with patch('app.routes.transcribe.settings') as mock_settings:
            mock_settings.api_key_set = True

            response = TestClient(app).post("/transcribe/upload")

            assert response.status_code == 422

    @patch('app.routes.transcribe.process_file_transcription')
    @patch('aiofiles.open', new_callable=AsyncMock)
    def test_transcribe_upload_success(self, mock_file_open, mock_process, mock_settings):
        """Test successful file upload request."""
        mock_settings.api_key_set = True
        mock_settings.UPLOAD_DIR = Path("/tmp/test_uploads")
        mock_settings.MAX_FILE_SIZE_BYTES = 500 * 1024 * 1024
        mock_file_open.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
        mock_file_open.return_value.__aexit__ = AsyncMock(return_value=None)
        mock_process.return_value = None

        # Create a fake file to upload
        file_content = b"fake video content"

        response = TestClient(app).post(
            "/transcribe/upload",
            files={"file": ("test.mp4", file_content, "video/mp4")}
        )

        assert response.status_code == 200
        data = response.json()
        assert "task_id" in data
        assert data["status"] == "pending"


class TestStatusEndpoint:
    """Tests for /status/{task_id} endpoint."""

    def test_status_not_found(self):
        """Test that non-existent task returns 404."""
        response = TestClient(app).get("/status/nonexistent-task-id")

        assert response.status_code == 404
        assert "Task not found" in response.json()["detail"]

    def test_status_success(self):
        """Test successful status check."""
        # Add a task to the tasks dict
        task_id = "test-task-123"
        transcribe.tasks[task_id] = {
            "status": TaskStatus.COMPLETED,
            "transcript": "Test transcript",
            "error": None,
            "created_at": 1234567890.0,
            "completed_at": 1234567891.0,
        }

        try:
            response = TestClient(app).get(f"/status/{task_id}")

            assert response.status_code == 200
            data = response.json()
            assert data["task_id"] == task_id
            assert data["status"] == "completed"
            assert data["transcript"] == "Test transcript"
        finally:
            # Cleanup
            if task_id in transcribe.tasks:
                del transcribe.tasks[task_id]


class TestHealthEndpoint:
    """Tests for /health endpoint."""

    def test_health_check(self):
        """Test health check endpoint."""
        response = TestClient(app).get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"


class TestRootEndpoint:
    """Tests for / endpoint."""

    def test_root(self):
        """Test root endpoint."""
        response = TestClient(app).get("/")

        assert response.status_code == 200
        data = response.json()
        assert "name" in data
        assert "version" in data


class TestAudioExtractor:
    """Tests for AudioExtractor service."""

    @patch('subprocess.run')
    def test_extract_audio_from_file_success(self, mock_run):
        """Test successful audio extraction from file."""
        from app.services.audio_extractor import AudioExtractor
        import tempfile

        mock_run.return_value = MagicMock(stdout="", stderr="", returncode=0)

        with tempfile.TemporaryDirectory() as tmpdir:
            extractor = AudioExtractor(Path(tmpdir))

            # Create a fake input file
            input_file = Path(tmpdir) / "input.mp4"
            input_file.write_bytes(b"fake video data")

            output_file = Path(tmpdir) / "output.wav"

            result = extractor.extract_audio_from_file(
                str(input_file),
                str(output_file)
            )

            assert result == str(output_file)
            mock_run.assert_called_once()

    @patch('subprocess.run')
    def test_download_and_extract_audio_success(self, mock_run):
        """Test successful audio download and extraction."""
        from app.services.audio_extractor import AudioExtractor
        import tempfile

        mock_run.return_value = MagicMock(stdout="Downloaded", stderr="", returncode=0)

        with tempfile.TemporaryDirectory() as tmpdir:
            extractor = AudioExtractor(Path(tmpdir))

            output_file = Path(tmpdir) / "audio.wav"

            # Mock the file creation
            output_file.write_bytes(b"fake audio data")

            result = extractor.download_and_extract_audio(
                "https://example.com/video.mp4",
                str(output_file)
            )

            assert result is not None
            mock_run.assert_called_once()


class TestWhisperService:
    """Tests for WhisperService."""

    @patch('openai.OpenAI')
    def test_transcribe_audio_success(self, mock_openai):
        """Test successful audio transcription."""
        from app.services.whisper import WhisperService
        import tempfile

        # Setup mock
        mock_client = MagicMock()
        mock_response = "This is a test transcript"
        mock_client.audio.transcriptions.create.return_value = mock_response
        mock_openai.return_value = mock_client

        with tempfile.TemporaryDirectory() as tmpdir:
            service = WhisperService(api_key="test-key")
            service.client = mock_client

            # Create a fake audio file
            audio_file = Path(tmpdir) / "audio.wav"
            audio_file.write_bytes(b"fake audio data")

            result = service.transcribe_audio(str(audio_file))

            assert result == mock_response
            mock_client.audio.transcriptions.create.assert_called_once()

    @patch('openai.OpenAI')
    def test_transcribe_audio_file_not_found(self, mock_openai):
        """Test transcription with missing file."""
        from app.services.whisper import WhisperService, WhisperTranscriptionError

        service = WhisperService(api_key="test-key")

        with pytest.raises(WhisperTranscriptionError) as exc_info:
            service.transcribe_audio("/nonexistent/file.wav")

        assert "not found" in str(exc_info.value)
