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


class GenerationType(str, Enum):
    """Action types for post-transcription content generation."""
    SUMMARY = "summary"
    PROPOSAL = "proposal"
    BRIEF = "brief"


class ActionType(str, Enum):
    """Action IDs for dynamic content generation."""
    # Meeting actions
    MEETING_SUMMARY = "meeting_summary"
    ACTION_ITEMS = "action_items"
    FOLLOW_UP_EMAIL = "follow_up_email"
    # Discovery call actions
    PROJECT_PROPOSAL = "project_proposal"
    COST_ESTIMATE = "cost_estimate"
    SOW = "sow"
    # Project discussion actions
    BUILD_PLAN = "build_plan"
    PHASE_BREAKDOWN = "phase_breakdown"
    TECH_STACK = "tech_stack"
    # Lecture actions
    STUDY_NOTES = "study_notes"
    KEY_CONCEPTS = "key_concepts"
    QUIZ_QUESTIONS = "quiz_questions"
    # Blog actions
    BLOG_SUMMARY = "blog_summary"
    KEY_TAKEAWAYS = "key_takeaways"
    SOCIAL_POSTS = "social_posts"
    # News commentary actions
    NEWS_SUMMARY = "news_summary"
    KEY_FACTS = "key_facts"
    OPINION_ANALYSIS = "opinion_analysis"
    # Interview actions
    INTERVIEW_SUMMARY = "interview_summary"
    KEY_QUOTES = "key_quotes"
    BIO_DRAFT = "bio_draft"
    # Podcast actions
    EPISODE_SUMMARY = "episode_summary"
    KEY_MOMENTS = "key_moments"
    SHOW_NOTES = "show_notes"
    # Sales pitch actions
    PITCH_SUMMARY = "pitch_summary"
    FEATURE_LIST = "feature_list"
    COMPETITOR_ANALYSIS = "competitor_analysis"
    # Legal/financial actions
    DOCUMENT_SUMMARY = "document_summary"
    KEY_CLAUSES = "key_clauses"
    RISK_POINTS = "risk_points"


class SuggestedAction(BaseModel):
    """A suggested action returned from transcript analysis."""
    id: str = Field(..., description="Unique action identifier")
    label: str = Field(..., description="Display label with emoji")
    description: str = Field(..., description="One line describing what it generates")
    card_description: str = Field(..., description="Specific description of what this generation will produce based on the transcript content")


class AnalysisResult(BaseModel):
    """Result of AI-powered transcript analysis."""
    content_type: str = Field(..., description="One of: meeting, discovery_call, project_discussion, lecture, blog, unknown")
    confidence: float = Field(..., description="Confidence score 0.0 to 1.0")
    detected_context: str = Field(..., description="One sentence describing what the transcript is about")
    suggested_actions: list[SuggestedAction] = Field(default_factory=list, description="List of suggested actions")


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


class GenerationRequest(BaseModel):
    """Request model for generating content from a transcript."""
    action_type: GenerationType = Field(..., description="Type of content to generate")


class GenerationResponse(BaseModel):
    """Response model for generated content."""
    task_id: str = Field(..., description="Unique identifier for the transcription task")
    action_type: GenerationType = Field(..., description="Type of content generated")
    content: str = Field(..., description="Generated content text")
    output_path: Optional[str] = Field(None, description="Path to the saved output file")


class GenerationRequest(BaseModel):
    """Request model for generating content from a transcript."""
    action_type: GenerationType = Field(..., description="Type of content to generate: summary, proposal, or brief")
    transcript: Optional[str] = Field(None, description="Transcript text (optional if task_id provided)")


class GenerationResponse(BaseModel):
    """Response model for generated content."""
    task_id: str = Field(..., description="Task identifier")
    action_type: GenerationType = Field(..., description="Type of content generated")
    content: str = Field(..., description="Generated content text")
    output_path: Optional[str] = Field(None, description="Path to saved output file")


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
