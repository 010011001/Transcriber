"""Generation service for post-transcription content generation."""
import logging
from contextlib import contextmanager
from typing import Optional, Dict, Any, List

from app.config.prompts import ACTION_PROMPTS, CONTENT_TYPE_ACTIONS
from app.models import (
    AnalysisResult,
    GenerationType,
    SuggestedAction,
)
from app.repositories.task_repository import (
    get_analysis,
    get_generated_content,
    get_task_transcript,
    save_analysis,
    save_generated_content,
)
from app.services.ollama_processor import OllamaProcessor
from app.services.exceptions import ProcessingError, NotFoundError, OllamaProcessorError

logger = logging.getLogger(__name__)


@contextmanager
def _ollama_error_handler(context: str):
    """Context manager for consistent Ollama error handling."""
    try:
        yield
    except OllamaProcessorError as e:
        logger.error(f"Ollama error during {context}: {e}")
        raise ProcessingError(f"{context} failed: {str(e)}")
    except Exception as e:
        logger.error(f"Unexpected error during {context}: {e}")
        raise ProcessingError(f"{context} failed: {str(e)}")


def analyze_transcript(task_id: str) -> Dict[str, Any]:
    """Analyze a transcript to detect content type and suggest relevant actions.

    Args:
        task_id: Task ID to analyze

    Returns:
        Dictionary with analysis result
    """
    transcript = get_task_transcript(task_id)
    if not transcript:
        raise NotFoundError(f"Transcript not found for task {task_id}")

    with _ollama_error_handler("analysis"):
        processor = OllamaProcessor()
        analysis_data, _, _ = processor.analyze_transcript(transcript)

        content_type = analysis_data.get("content_type", "unknown")
        confidence = analysis_data.get("confidence", 0.0)
        detected_context = analysis_data.get("detected_context", "")

        if confidence < 0.4:
            content_type = "unknown"

        analysis_actions = analysis_data.get("suggested_actions", [])
        suggested_actions = [
            SuggestedAction(
                id=a.get("id", ""),
                label=a.get("label", ""),
                description=a.get("description", ""),
                card_description=a.get("card_description", ""),
            )
            for a in analysis_actions
        ]

        result = AnalysisResult(
            content_type=content_type,
            confidence=confidence,
            detected_context=detected_context,
            suggested_actions=suggested_actions,
        )

        save_analysis(task_id, result.model_dump_json())

        return result.model_dump()


def generate_action_content(task_id: str, action_id: str) -> Dict[str, Any]:
    """Execute a specific content generation action by action ID.

    Args:
        task_id: Task ID to generate content for
        action_id: Action ID to execute

    Returns:
        Dictionary with generated content
    """
    if action_id not in ACTION_PROMPTS:
        raise NotFoundError(f"Unknown action_id: {action_id}")

    transcript = get_task_transcript(task_id)
    if not transcript:
        raise NotFoundError(f"Transcript not found for task {task_id}")

    action_config = ACTION_PROMPTS[action_id]
    method = action_config["method"]
    
    if method not in ["summarise", "extract_action_items", "generate_proposal", "generic"]:
        raise ProcessingError(f"Unknown method: {method}")

    with _ollama_error_handler("generation"):
        processor = OllamaProcessor()
        prompt_template = action_config["template"]
        prompt = prompt_template.format(transcript=transcript)

        if method == "summarise":
            result_text, _, _ = processor.summarise(transcript)
        elif method == "extract_action_items":
            result_text, _, _ = processor.extract_action_items(transcript)
        elif method == "generate_proposal":
            result_text, _, _ = processor.generate_proposal(transcript)
        else:
            result_text, _, _ = processor._generate(prompt)

        output_path = save_generated_content(task_id, action_id, result_text)

        return {
            "task_id": task_id,
            "action_id": action_id,
            "content": result_text,
            "output_path": output_path,
        }


def generate_content(task_id: str, action_type: GenerationType, canonical_video_id: Optional[str] = None) -> Dict[str, Any]:
    """Generate content from a completed transcription.

    Args:
        task_id: Task ID to generate content for
        action_type: Type of content to generate

    Returns:
        Dictionary with generated content
    """
    transcript = get_task_transcript(task_id)
    if not transcript:
        raise NotFoundError(f"Transcript not found for task {task_id}")

    if action_type not in [GenerationType.SUMMARY, GenerationType.PROPOSAL, GenerationType.BRIEF]:
        raise ProcessingError(f"Unknown action type: {action_type}")

    with _ollama_error_handler("generation"):
        processor = OllamaProcessor()

        if action_type == GenerationType.SUMMARY:
            result_text, _, _ = processor.generate_summary(transcript)
        elif action_type == GenerationType.PROPOSAL:
            result_text, _, _ = processor.generate_proposal(transcript)
        else:
            result_text, _, _ = processor.generate_brief(transcript)

        output_path = save_generated_content(task_id, action_type.value, result_text)

        return {
            "task_id": task_id,
            "action_type": action_type.value,
            "content": result_text,
            "output_path": output_path,
        }
