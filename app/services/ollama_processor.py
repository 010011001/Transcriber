"""Ollama processor service for LLM-based transcript processing."""
import logging
import os
from typing import Optional, Tuple

import ollama

logger = logging.getLogger(__name__)


class OllamaProcessorError(Exception):
    """Custom exception for Ollama processing errors."""
    pass


class OllamaProcessor:
    """Service for processing transcripts using Ollama LLM."""

    MODEL = "minimax-m2.7:cloud"

    def __init__(self, host: Optional[str] = None):
        """Initialize the Ollama processor.

        Args:
            host: Ollama host URL. Defaults to OLLAMA_HOST env var.
        """
        self.host = host or os.getenv("OLLAMA_HOST", "http://host.docker.internal:11434")
        self.client = ollama.Client(host=self.host)

    def _generate(self, prompt: str, system: Optional[str] = None) -> Tuple[str, int, int]:
        """Generate text using Ollama.

        Args:
            prompt: The prompt to send to the model.
            system: Optional system prompt.

        Returns:
            Tuple of (generated text, prompt_tokens, eval_tokens).

        Raises:
            OllamaProcessorError: If generation fails.
        """
        try:
            options = {
                "temperature": 0.7,
                "num_predict": 4096,  # Increased for detailed summaries
            }

            if system:
                response = self.client.generate(
                    model=self.MODEL,
                    prompt=prompt,
                    system=system,
                    options=options,
                )
            else:
                response = self.client.generate(
                    model=self.MODEL,
                    prompt=prompt,
                    options=options,
                )

            # Calculate total tokens used (prompt eval + response eval)
            prompt_tokens = response.get("prompt_eval_count", 0)
            eval_tokens = response.get("eval_count", 0)
            total_tokens = prompt_tokens + eval_tokens

            logger.info(f"Ollama generation complete. Tokens: prompt={prompt_tokens}, response={eval_tokens}, total={total_tokens}")

            return response["response"].strip(), prompt_tokens, eval_tokens

        except Exception as e:
            logger.error(f"Ollama generation error: {e}")
            raise OllamaProcessorError(f"Failed to generate response: {str(e)}")

    def summarise(self, transcript: str) -> Tuple[str, int, int]:
        """Generate a comprehensive summary of the transcript.

        Args:
            transcript: The transcript text to summarize.

        Returns:
            Tuple of (detailed summary text, prompt_tokens, eval_tokens).

        Raises:
            OllamaProcessorError: If summarization fails.
        """
        logger.info("Generating detailed summary with Ollama")

        prompt = f"""You are a professional analyst tasked with creating a comprehensive summary of a transcript.

Please analyze the following transcript and create a detailed, well-structured summary that includes:

1. **Overview** - A brief introduction setting the context and main topic
2. **Key Points** - Numbered list of the most important points discussed (be specific and detailed)
3. **Main Discussion Areas** - Organize by major themes or topics covered
4. **Important Details** - Any specific data, names, numbers, or facts mentioned
5. **Conclusions/Takeaways** - What conclusions were reached or what was decided

Be thorough and capture nuances. Do not summarize briefly - provide depth on each point.

Transcript:
{transcript}

Detailed Summary:"""

        system = """You are an expert analyst specializing in creating comprehensive, detailed summaries.
Your summaries should be thorough, well-structured with clear sections, and capture all important details.
Use markdown formatting with headers, bullet points, and numbered lists where appropriate.
Do not be brief - depth is more important than brevity for summaries."""

        return self._generate(prompt, system)

    def clean_transcript(self, transcript: str) -> Tuple[str, int, int]:
        """Clean and format the transcript by removing filler words and fixing grammar.

        Args:
            transcript: The transcript text to clean.

        Returns:
            Tuple of (cleaned transcript text, prompt_tokens, eval_tokens).

        Raises:
            OllamaProcessorError: If cleaning fails.
        """
        logger.info("Cleaning and organizing transcript with Ollama")

        prompt = f"""Please clean up and organize the following transcript by:
1. Removing filler words like "um", "uh", "like", "you know", "so", "basically", etc.
2. Fixing grammar, punctuation, and capitalization
3. Improving readability while keeping the original meaning
4. Maintaining the speaker's natural speaking style
5. Breaking into logical paragraphs by topic or speaker turns
6. Adding clear separators between different speaker segments if multiple speakers are detected
7. Preserving any technical terms, names, or specific data

Format the output with:
- Clear paragraph breaks for readability
- Consistent punctuation and capitalization
- Preserved meaning and intent of the original

Transcript:
{transcript}

Cleaned and Organized Transcript:"""

        system = """You are a professional editor cleaning up and organizing transcripts.
Structure the output into clear, readable paragraphs.
Remove all filler words while preserving meaning.
Use proper capitalization and punctuation.
If multiple speakers are detected, clearly indicate speaker changes with line breaks or labels like [Speaker 1], [Speaker 2], etc."""

        return self._generate(prompt, system)

    def extract_action_items(self, transcript: str) -> Tuple[str, int, int]:
        """Extract action items from the transcript.

        Args:
            transcript: The transcript text to extract action items from.

        Returns:
            Tuple of (action items list, prompt_tokens, eval_tokens).

        Raises:
            OllamaProcessorError: If extraction fails.
        """
        logger.info("Extracting action items with Ollama")

        prompt = f"""Please extract all action items, tasks, commitments, and todo items from the following transcript.

For each action item, provide:
- The specific task or action to be taken
- Who is responsible (if mentioned)
- Any deadline or timeframe mentioned (if applicable)
- The context or reason for the action

Format each action item clearly. If no action items are found, state "No action items identified in this transcript."

Transcript:
{transcript}

Action Items:"""

        system = """You are a helpful assistant that extracts detailed action items from transcripts.
For each action item, include:
1. The specific task (clear and actionable)
2. Assignee (who is responsible)
3. Any deadline/timeframe mentioned
4. Brief context or purpose

Format as a structured list with clear separation between items.
Use bullet points or numbered lists for clarity."""

        return self._generate(prompt, system)

    def translate(self, transcript: str, language: str) -> Tuple[str, int, int]:
        """Translate the transcript to the specified language.

        Args:
            transcript: The transcript text to translate.
            language: Target language (e.g., "Spanish", "French", "German").

        Returns:
            Tuple of (translated transcript text, prompt_tokens, eval_tokens).

        Raises:
            OllamaProcessorError: If translation fails.
        """
        logger.info(f"Translating transcript to {language} with Ollama")

        prompt = f"""Please translate the following transcript to {language}.
Maintain the original meaning, tone, and formatting.
If there are multiple speakers, maintain the same structure.

Transcript:
{transcript}

Translation in {language}:"""

        system = f"""You are a professional translator. Translate the text to {language} accurately
while maintaining the original meaning, tone, and formatting."""

        return self._generate(prompt, system)
