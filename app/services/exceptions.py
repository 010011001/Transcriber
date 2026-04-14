"""Common exception classes for the Transcriber application."""
class TranscriberError(Exception):
    """Base exception class for all Transcriber-related errors."""
    pass


class ValidationError(TranscriberError):
    """Raised when input validation fails."""
    pass


class NotFoundError(TranscriberError):
    """Raised when a requested resource is not found."""
    pass


class ServiceUnavailableError(TranscriberError):
    """Raised when a required service is unavailable."""
    pass


class ProcessingError(TranscriberError):
    """Raised when processing of data fails."""
    pass


class AuthenticationError(TranscriberError):
    """Raised when authentication fails."""
    pass


class AuthorizationError(TranscriberError):
    """Raised when authorization fails."""
    pass


class ConfigurationError(TranscriberError):
    """Raised when there's a configuration error."""
    pass


class StorageError(TranscriberError):
    """Raised when storage operations fail."""
    pass


class NetworkError(TranscriberError):
    """Raised when network operations fail."""
    pass


# Map existing service-specific exceptions to common exceptions
# This helps maintain backward compatibility while standardizing

# From output_manager.py
class OutputManagerError(StorageError):
    """Raised when output manager operations fail."""
    pass


# From downloader.py
class DownloaderError(NetworkError):
    """Raised when downloading fails."""
    pass


# From groq_whisper.py
class GroqWhisperError(ProcessingError):
    """Raised when Groq Whisper transcription fails."""
    pass


# From ollama_processor.py
class OllamaProcessorError(ProcessingError):
    """Raised when Ollama processing fails."""
    pass


# From audio_extractor.py
class AudioExtractorError(ProcessingError):
    """Raised when audio extraction fails."""
    pass