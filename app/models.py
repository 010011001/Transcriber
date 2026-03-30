"""Pydantic models for request/response schemas."""
from enum import Enum
from typing import Optional, List
from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    """Task status enumeration."""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class ProcessAction(str, Enum):
    """Actions for transcript processing."""
    SUMMARISE = "summarise"
    CLEAN = "clean"
    ACTION_ITEMS = "action_items"
    TRANSLATE = "translate"


class VideoURLRequest(BaseModel):
    """Request model for video URL transcription."""
    video_url: str = Field(..., description="URL of the video to transcribe")
    source_name: Optional[str] = Field(None, description="Custom source name for output folder")


class FileTranscribeRequest(BaseModel):
    """Request model for file transcription."""
    source_name: Optional[str] = Field(None, description="Custom source name for output folder")


class UploadResponse(BaseModel):
    """Response model for file upload."""
    task_id: str = Field(..., description="Unique identifier for the transcription task")
    status: TaskStatus = Field(..., description="Current status of the task")
    filename: Optional[str] = Field(None, description="Original filename if uploaded")


class TranscriptionResponse(BaseModel):
    """Response model for completed transcription."""
    task_id: str = Field(..., description="Unique identifier for the transcription task")
    status: TaskStatus = Field(..., description="Current status of the task")
    transcript: Optional[str] = Field(None, description="Transcription result")
    summary: Optional[str] = Field(None, description="Generated summary")
    output_folder: Optional[str] = Field(None, description="Folder path where outputs are saved")
    error: Optional[str] = Field(None, description="Error message if failed")
    duration_seconds: Optional[float] = Field(None, description="Total processing time in seconds")
    groq_tokens: Optional[int] = Field(None, description="Tokens representing the Groq transcript length")
    ollama_tokens: Optional[int] = Field(None, description="Tokens used for Ollama summary generation")


class ProcessRequest(BaseModel):
    """Request model for transcript processing."""
    transcript: str = Field(..., description="Transcript text to process")
    action: ProcessAction = Field(..., description="Action to perform")
    language: Optional[str] = Field(None, description="Target language for translate action")


class ProcessResponse(BaseModel):
    """Response model for transcript processing."""
    result: str = Field(..., description="Processed result")
    action: ProcessAction = Field(..., description="Action that was performed")


class OutputFolder(BaseModel):
    """Model for output folder listing."""
    folder_name: str = Field(..., description="Name of the output folder")
    date: str = Field(..., description="Date portion of folder name")
    source: str = Field(..., description="Source identifier portion of folder name")


class TaskStatusResponse(BaseModel):
    """Response model for task status check."""
    task_id: str = Field(..., description="Unique identifier for the transcription task")
    status: TaskStatus = Field(..., description="Current status of the task")
    step: Optional[str] = Field(None, description="Current processing step")
    transcript: Optional[str] = Field(None, description="Transcription result if completed")
    summary: Optional[str] = Field(None, description="Summary if completed")
    output_folder: Optional[str] = Field(None, description="Output folder path if completed")
    error: Optional[str] = Field(None, description="Error message if failed")
    source_name: Optional[str] = Field(None, description="Source name for output folder")
    created_at: Optional[float] = Field(None, description="Task creation timestamp")
    started_at: Optional[float] = Field(None, description="Task started processing timestamp")
    completed_at: Optional[float] = Field(None, description="Task completion timestamp")
    duration_seconds: Optional[float] = Field(None, description="Total processing time in seconds")
    whisper_time_seconds: Optional[float] = Field(None, description="Whisper transcription time")
    ollama_time_seconds: Optional[float] = Field(None, description="Ollama processing time")
    groq_tokens: Optional[int] = Field(None, description="Tokens representing the Groq transcript length")
    ollama_tokens: Optional[int] = Field(None, description="Tokens used by Ollama")
    queue_position: Optional[int] = Field(None, description="Queue position for pending tasks (1 = next to run)")


class ErrorResponse(BaseModel):
    """Response model for errors."""
    detail: str = Field(..., description="Error message")
