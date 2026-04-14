"""Generation service for post-transcription content generation."""
import json
import logging
import redis
from datetime import date
import re
from typing import Optional, Dict, Any, List

from app.config import settings
from app.models import (
    ActionType,
    AnalysisResult,
    GenerationType,
    SuggestedAction,
)
from app.services.ollama_processor import OllamaProcessor
from app.services.exceptions import ProcessingError, NotFoundError, ServiceUnavailableError, OllamaProcessorError

logger = logging.getLogger(__name__)

# Content type to action definitions mapping
CONTENT_TYPE_ACTIONS = {
    "meeting": [
        {"id": "meeting_summary", "label": "📝 Meeting Summary", "description": "Overview, decisions, and next steps from the meeting"},
        {"id": "action_items", "label": "✅ Action Items", "description": "Tasks, owners, and deadlines extracted"},
        {"id": "follow_up_email", "label": "📧 Follow-up Email", "description": "Professional follow-up email based on outcomes"},
    ],
    "discovery_call": [
        {"id": "project_proposal", "label": "📋 Project Proposal", "description": "Full proposal with scope and timeline"},
        {"id": "cost_estimate", "label": "💰 Cost Estimate", "description": "Itemized cost breakdown"},
        {"id": "sow", "label": "📄 Statement of Work", "description": "Formal statement of work document"},
    ],
    "project_discussion": [
        {"id": "build_plan", "label": "🏗️ Build Plan", "description": "Step-by-step build plan with phases"},
        {"id": "phase_breakdown", "label": "📊 Phase Breakdown", "description": "Detailed phases with tasks and deliverables"},
        {"id": "tech_stack", "label": "⚙️ Tech Stack", "description": "Recommended technology stack with justification"},
    ],
    "lecture": [
        {"id": "study_notes", "label": "📚 Study Notes", "description": "Structured study notes with headers"},
        {"id": "key_concepts", "label": "💡 Key Concepts", "description": "Key concepts with definitions"},
        {"id": "quiz_questions", "label": "❓ Quiz Questions", "description": "10 quiz questions with answers"},
    ],
    "blog": [
        {"id": "blog_summary", "label": "📰 Blog Summary", "description": "Concise summary of the article"},
        {"id": "key_takeaways", "label": "🎯 Key Takeaways", "description": "Numbered list of key takeaways"},
        {"id": "social_posts", "label": "📱 Social Posts", "description": "LinkedIn, Twitter/X, and general posts"},
    ],
    "news_commentary": [
        {"id": "news_summary", "label": "📰 News Summary", "description": "Main news story, key facts, and timeline"},
        {"id": "key_facts", "label": "✅ Key Facts", "description": "Bullet list of verified facts vs opinions"},
        {"id": "opinion_analysis", "label": "🎯 Opinion Analysis", "description": "Author's stance and fact vs opinion"},
    ],
    "interview": [
        {"id": "interview_summary", "label": "🎤 Interview Summary", "description": "Guest background, topics, and key moments"},
        {"id": "key_quotes", "label": "💬 Key Quotes", "description": "Notable quotable statements"},
        {"id": "bio_draft", "label": "👤 Bio Draft", "description": "Professional bio based on interview"},
    ],
    "podcast": [
        {"id": "episode_summary", "label": "🎙️ Episode Summary", "description": "Episode overview and main topics"},
        {"id": "key_moments", "label": "⭐ Key Moments", "description": "Most interesting or important moments"},
        {"id": "show_notes", "label": "📋 Show Notes", "description": "Guest bio, topics, and resources"},
    ],
    "sales_pitch": [
        {"id": "pitch_summary", "label": "🎯 Pitch Summary", "description": "Product/service and value propositions"},
        {"id": "feature_list", "label": "⚙️ Feature List", "description": "Features and benefits structured"},
        {"id": "competitor_analysis", "label": "🔍 Competitive Analysis", "description": "Competitor mentions and differentiation"},
    ],
    "legal_financial": [
        {"id": "document_summary", "label": "📄 Document Summary", "description": "Plain English summary avoiding jargon"},
        {"id": "key_clauses", "label": "⚖️ Key Clauses", "description": "Important terms and obligations"},
        {"id": "risk_points", "label": "⚠️ Risk Points", "description": "Potential risks and liabilities"},
    ],
    "unknown": [
        {"id": "meeting_summary", "label": "📝 Meeting Summary", "description": "Overview, decisions, and next steps from the meeting"},
        {"id": "action_items", "label": "✅ Action Items", "description": "Tasks, owners, and deadlines extracted"},
        {"id": "follow_up_email", "label": "📧 Follow-up Email", "description": "Professional follow-up email based on outcomes"},
        {"id": "project_proposal", "label": "📋 Project Proposal", "description": "Full proposal with scope and timeline"},
        {"id": "cost_estimate", "label": "💰 Cost Estimate", "description": "Itemized cost breakdown"},
        {"id": "sow", "label": "📄 Statement of Work", "description": "Formal statement of work document"},
        {"id": "build_plan", "label": "🏗️ Build Plan", "description": "Step-by-step build plan with phases"},
        {"id": "phase_breakdown", "label": "📊 Phase Breakdown", "description": "Detailed phases with tasks and deliverables"},
        {"id": "tech_stack", "label": "⚙️ Tech Stack", "description": "Recommended technology stack with justification"},
        {"id": "study_notes", "label": "📚 Study Notes", "description": "Structured study notes with headers"},
        {"id": "key_concepts", "label": "💡 Key Concepts", "description": "Key concepts with definitions"},
        {"id": "quiz_questions", "label": "❓ Quiz Questions", "description": "10 quiz questions with answers"},
        {"id": "blog_summary", "label": "📰 Blog Summary", "description": "Concise summary of the article"},
        {"id": "key_takeaways", "label": "🎯 Key Takeaways", "description": "Numbered list of key takeaways"},
        {"id": "social_posts", "label": "📱 Social Posts", "description": "LinkedIn, Twitter/X, and general posts"},
        {"id": "news_summary", "label": "📰 News Summary", "description": "Main news story, key facts, and timeline"},
        {"id": "key_facts", "label": "✅ Key Facts", "description": "Bullet list of verified facts vs opinions"},
        {"id": "opinion_analysis", "label": "🎯 Opinion Analysis", "description": "Author's stance and fact vs opinion"},
        {"id": "interview_summary", "label": "🎤 Interview Summary", "description": "Guest background, topics, and key moments"},
        {"id": "key_quotes", "label": "💬 Key Quotes", "description": "Notable quotable statements"},
        {"id": "bio_draft", "label": "👤 Bio Draft", "description": "Professional bio based on interview"},
        {"id": "episode_summary", "label": "🎙️ Episode Summary", "description": "Episode overview and main topics"},
        {"id": "key_moments", "label": "⭐ Key Moments", "description": "Most interesting or important moments"},
        {"id": "show_notes", "label": "📋 Show Notes", "description": "Guest bio, topics, and resources"},
        {"id": "pitch_summary", "label": "🎯 Pitch Summary", "description": "Product/service and value propositions"},
        {"id": "feature_list", "label": "⚙️ Feature List", "description": "Features and benefits structured"},
        {"id": "competitor_analysis", "label": "🔍 Competitive Analysis", "description": "Competitor mentions and differentiation"},
        {"id": "document_summary", "label": "📄 Document Summary", "description": "Plain English summary avoiding jargon"},
        {"id": "key_clauses", "label": "⚖️ Key Clauses", "description": "Important terms and obligations"},
        {"id": "risk_points", "label": "⚠️ Risk Points", "description": "Potential risks and liabilities"},
    ]
}

# Action ID to prompt template mapping
ACTION_PROMPTS = {
    # Meeting actions
    "meeting_summary": {
        "method": "summarise",
        "template": """Summarize the following meeting transcript.

Include:
- Date and participants (if mentioned)
- Main topics discussed
- Key decisions made
- Action items with owners (if mentioned)
- Next steps and follow-ups

Be concise and factual.

Transcript:
{transcript}

Meeting Summary:""",
    },
    "action_items": {
        "method": "extract_action_items",
        "template": """Extract action items from the following meeting transcript.

For each action item include:
- Task description
- Owner/responsible person (if mentioned)
- Due date/deadline (if mentioned)
- Related project or context (if mentioned)

Format as a clear list.

Transcript:
{transcript}

Action Items:""",
    },
    "follow_up_email": {
        "method": "generic",
        "template": """Draft a professional follow-up email based on the following meeting transcript.

Include:
- Thank you for attending
- Summary of key decisions
- Action items with owners
- Next steps and timeline
- Any outstanding questions

Use a friendly but professional tone.

Transcript:
{transcript}

Follow-up Email:""",
    },
    # Discovery call actions
    "project_proposal": {
        "method": "generate_proposal",
        "template": """Create a detailed business proposal based on the following discovery call transcript.

Structure as follows:

## Project Overview
Brief description of the project based on discussion.

## Objectives
What the client wants to achieve.

## Scope of Work
Detailed description of what will be delivered.

## Deliverables
Specific outputs with acceptance criteria.

## Timeline
Estimated schedule with milestones.

## Investment
High-level cost estimate.

## Terms
Payment terms, ownership, etc.

## Next Steps
How to proceed.

Be persuasive and professional. Format as a complete proposal document.

Transcript:
{transcript}

Business Proposal:""",
    },
    "cost_estimate": {
        "method": "generic",
        "template": """Based on the following transcript, create a detailed itemized cost estimate or budget breakdown.

Include:
- Line items for each cost component identified
- Quantities where mentioned
- Unit prices where mentioned or estimated
- Total estimate
- Any assumptions made

Be specific and detailed. If insufficient information is available, estimate based on industry standards and note assumptions.

Transcript:
{transcript}

Cost Estimate:""",
    },
    "sow": {
        "method": "generic",
        "template": """Create a formal Statement of Work (SOW) document based on the following transcript.

Structure as follows:

## Project Overview
Project name, purpose, and high-level description.

## Scope of Work
Detailed description of work to be performed, including what's included and excluded.

## Deliverables
Specific outputs, documents, or results expected.

## Timeline & Milestones
Project phases, key dates, and milestones.

## Acceptance Criteria
How deliverables will be evaluated and accepted.

## Assumptions & Constraints
Any assumptions made or constraints identified.

Use formal language appropriate for a legal or contractual document.

Transcript:
{transcript}

Statement of Work:""",
    },
    "build_plan": {
        "method": "generic",
        "template": """Create a step-by-step build plan based on the following transcript.

Structure as follows:

## Project Overview
Brief description of what needs to be built.

## Phase 1: Foundation
Initial setup and groundwork.

## Phase 2: Core Development
Main development work.

## Phase 3: Integration & Testing
Putting pieces together and testing.

## Phase 4: Deployment
Going live.

## Phase 5: Post-Launch
Maintenance and follow-up.

For each phase, provide:
- Key tasks
- Estimated duration
- Dependencies

Be practical and actionable.

Transcript:
{transcript}

Build Plan:""",
    },
    "phase_breakdown": {
        "method": "generic",
        "template": """Create a detailed phase breakdown with tasks and deliverables per phase based on the following transcript.

For each phase include:
- Phase name and objective
- Start/end (if mentioned)
- Key tasks to complete
- Expected deliverables
- Duration estimate
- Dependencies on other phases

Structure clearly with headers.

Transcript:
{transcript}

Phase Breakdown:""",
    },
    "tech_stack": {
        "method": "generic",
        "template": """Recommend a technology stack based on the following project discussion transcript.

Structure as follows:

## Project Overview
Brief description of what's being built based on transcript.

## Recommended Stack
For each technology category:
- Technology choice
- Reasoning for selection
- Alternatives considered

Categories to cover:
- Frontend framework
- Backend framework
- Database
- Hosting/Deployment
- Monitoring/Analytics
- Additional tools/services

## Implementation Roadmap
High-level steps for implementation.

## Considerations
Security, scalability, maintainability factors.

Be technical and specific.

Transcript:
{transcript}

Technology Stack:""",
    },
    # Lecture actions
    "study_notes": {
        "method": "generic",
        "template": """Create structured study notes from the following lecture transcript.

Organize with clear headers and subheaders:
- Main topics covered
- Key concepts explained
- Important definitions
- Examples provided
- Formulas or equations (if any)
- Summary points

Use bullet points and clear formatting.

Transcript:
{transcript}

Study Notes:""",
    },
    "key_concepts": {
        "method": "generic",
        "template": """Extract and define the key concepts from the following lecture transcript.

For each concept include:
- Term/name
- Clear definition
- Context/example from transcript
- Why it's important/significant

Structure as a glossary or dictionary format.

Transcript:
{transcript}

Key Concepts:""",
    },
    "quiz_questions": {
        "method": "generic",
        "template": """Create 10 quiz questions based on the following lecture transcript.

Include:
- 5 multiple choice questions with 4 options each
- 3 short answer questions
- 2 true/false questions

For each question provide:
- Question text
- Correct answer
- Brief explanation

Cover the main topics discussed.

Transcript:
{transcript}

Quiz Questions:""",
    },
    # Blog actions
    "blog_summary": {
        "method": "summarise",
        "template": """Summarize the following blog/article transcript.

Include:
- Main topic/thesis
- Key arguments or points
- Supporting evidence/examples
- Conclusion/outcome

Be concise and capture the essence.

Transcript:
{transcript}

Blog Summary:""",
    },
    "key_takeaways": {
        "method": "generic",
        "template": """Extract the key takeaways from the following article/blog transcript.

Provide:
- Numbered list of 5-7 main points
- Each point as a clear, actionable statement
- Brief supporting context from transcript

Focus on the most valuable insights.

Transcript:
{transcript}

Key Takeaways:""",
    },
    "social_posts": {
        "method": "generic",
        "template": """Create social media posts based on the following article/blog transcript.

Create:
- 1 LinkedIn post (professional tone, 100-150 words)
- 1 Twitter/X post (engaging, under 280 characters)
- 1 general social post (catchy, under 100 words)

Each should:
- Capture a key insight
- Include a hook to read more
- Use relevant hashtags

Adapt tone for each platform.

Transcript:
{transcript}

Social Posts:""",
    },
    # News commentary actions
    "news_summary": {
        "method": "summarise",
        "template": """Summarize the following news/commentary transcript.

Include:
- Main event/story
- Key facts and figures
- Important people/organizations involved
- Chronological timeline of events
- Current status/outcome

Be factual and chronological.

Transcript:
{transcript}

News Summary:""",
    },
    "key_facts": {
        "method": "generic",
        "template": """Extract key facts from the following news/commentary transcript.

Create a bullet-point list of:
- Verified facts (dates, numbers, names)
- Important quotes (with attribution)
- Key statistics or data points

Separate facts from opinions/statements clearly.

Transcript:
{transcript}

Key Facts:""",
    },
    "opinion_analysis": {
        "method": "generic",
        "template": """Analyze the opinions, biases, and perspectives presented in the following transcript.

Include:
- Author/commentator stance and main argument
- Key points used to support the argument
- Any logical fallacies or questionable assumptions
- How facts and opinions are distinguished (or not)
- Notable quotes that illustrate the perspective

Be analytical and objective in your assessment.

Transcript:
{transcript}

Opinion Analysis:""",
    },
    # Interview actions
    "interview_summary": {
        "method": "generic",
        "template": """Create an interview summary from the following transcript.

Include:
- Guest/subject name and background (what was shared during interview)
- Interviewer's role and context
- Main topics discussed (list them)
- Key insights or revelations
- Memorable moments or statements
- Overall tone and purpose of the interview

Structure clearly with headers.

Transcript:
{transcript}

Interview Summary:""",
    },
    "key_quotes": {
        "method": "generic",
        "template": """Extract the most notable and quotable statements from the following interview transcript.

For each quote include:
- The quote itself (in quotation marks)
- Who said it
- Brief context (1 sentence) about when/why they said it

Select quotes that are:
- Insightful or thought-provoking
- Controversial or surprising
- Particularly well-stated
- Representative of key themes

Limit to 5-7 of the most memorable quotes.

Transcript:
{transcript}

Key Quotes:""",
    },
    "bio_draft": {
        "method": "generic",
        "template": """Write a professional bio for the person interviewed in the following transcript.

Based on the information shared during the interview, create:
- A short bio (100-150 words) suitable for an about page or speaker introduction
- Key background points: profession, experience, notable achievements mentioned
- Areas of expertise demonstrated through the conversation
- Professional tone, third person

If insufficient biographical information was shared, note what additional info would be needed.

Transcript:
{transcript}

Bio Draft:""",
    },
    # Podcast actions
    "episode_summary": {
        "method": "generic",
        "template": """Create an episode summary from the following podcast transcript.

Include:
- Episode title/topic if mentioned
- Guest(s) name and brief intro (what's known from conversation)
- Main topics discussed (structured list)
- Key discussion points under each topic
- Notable stories or examples shared
- How the episode concluded or any calls to action

Make it engaging and representative of the episode content.

Transcript:
{transcript}

Episode Summary:""",
    },
    "key_moments": {
        "method": "generic",
        "template": """Identify the key moments from the following podcast episode transcript.

For each moment include:
- Timestamp or sequential position (if available)
- What happened/said
- Why it was significant or interesting
- Guest involved (if applicable)

Structure as a numbered list of 5-10 highlights.

Transcript:
{transcript}

Key Moments:""",
    },
    "show_notes": {
        "method": "generic",
        "template": """Create comprehensive show notes from the following podcast transcript.

Include:
- Episode title and number (if mentioned)
- Guest(s) name and brief bio
- Topics discussed (structured list)
- Key insights or takeaways
- Resources mentioned (websites, books, tools, etc.)
- Quotes or sound bites
- Call to action (subscribe, next episode, etc.)

Format for readability.

Transcript:
{transcript}

Show Notes:""",
    },
    # Sales pitch actions
    "pitch_summary": {
        "method": "summarise",
        "template": """Summarize the following sales pitch/product presentation transcript.

Include:
- Product/service being pitched
- Target audience/customer
- Key problems addressed
- Main value propositions
- Differentiators from competition
- Pricing/model mentioned
- Call to action

Be concise and focus on business aspects.

Transcript:
{transcript}

Pitch Summary:""",
    },
    "feature_list": {
        "method": "generic",
        "template": """Extract and organize the features from the following sales pitch/product presentation transcript.

For each feature include:
- Feature name/title
- Brief description
- Benefit/value to user
- Any demo/demonstration details

Structure as a clear list with headers.

Transcript:
{transcript}

Feature List:""",
    },
    "competitor_analysis": {
        "method": "generic",
        "template": """Analyze competitor mentions and positioning from the following sales pitch transcript.

Include:
- Competitors mentioned by name
- How the product compares (features, pricing, etc.)
- Competitive advantages claimed
- Weaknesses acknowledged
- Market positioning strategy

Be objective and factual.

Transcript:
{transcript}

Competitor Analysis:""",
    },
    # Legal/Financial actions
    "document_summary": {
        "method": "summarise",
        "template": """Summarize the following legal/financial document transcript in plain English.

Avoid legal jargon and complex terminology.
Focus on:
- Main purpose/agreement
- Key parties involved
- Important terms/conditions
- Rights and obligations
- Financial aspects
- Expiry/termination clauses

Make it accessible to non-experts.

Transcript:
{transcript}

Document Summary:""",
    },
    "key_clauses": {
        "method": "generic",
        "template": """Extract and explain the key clauses from the following legal/financial document transcript.

For each clause include:
- Clause name/title
- What it covers
- Key terms/conditions
- Implications/rights created
- Any obligations imposed

Focus on the most important provisions.

Transcript:
{transcript}

Key Clauses:""",
    },
    "risk_points": {
        "method": "generic",
        "template": """Identify potential risks and liabilities from the following legal/financial document transcript.

Include:
- Financial risks
- Legal/compliance risks
- Operational risks
- Termination risks
- Liability limitations
- Force majeure situations
- Indemnification provisions

Explain each risk clearly.

Transcript:
{transcript}

Risk Points:""",
    },
}


def _get_redis_client():
    """Get Redis client instance."""
    return redis.from_url(settings.REDIS_URL)


def _get_task_transcript(task_id: str) -> Optional[str]:
    """Retrieve transcript from Redis task hash."""
    client = _get_redis_client()
    key = f"task:{task_id}"
    transcript = client.hget(key, "transcript")
    if transcript:
        return transcript.decode('utf-8') if isinstance(transcript, bytes) else transcript
    return None


def _get_task_source_name(task_id: str) -> Optional[str]:
    """Retrieve source_name from Redis task hash."""
    client = _get_redis_client()
    key = f"task:{task_id}"
    source_name = client.hget(key, "source_name")
    if source_name:
        return source_name.decode('utf-8') if isinstance(source_name, bytes) else source_name
    return None


def _save_generated_content(task_id: str, action_type: str, content: str) -> str:
    """Save generated content to Redis and return output path."""
    client = _get_redis_client()
    key = f"task:{task_id}"
    generated_key = f"task:{task_id}:generated:{action_type}"

    # Store generated content in Redis
    client.set(generated_key, content)
    client.expire(generated_key, 604800)  # 7 days

    # Also update task hash with output path
    source_name = _get_task_source_name(task_id) or "transcription"
    safe_source = re.sub(r"[^a-z0-9_-]", "", source_name.lower().replace(" ", "_"))[:50] or "unnamed"
    today = date.today().isoformat()
    output_path = f"{settings.OUTPUT_DIR}/{today}_{safe_source}/{action_type}.txt"

    client.hset(key, f"generated_{action_type}_path", output_path)
    return output_path


def analyze_transcript(task_id: str) -> Dict[str, Any]:
    """Analyze a transcript to detect content type and suggest relevant actions.

    Args:
        task_id: Task ID to analyze

    Returns:
        Dictionary with analysis result
    """
    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise NotFoundError(f"Transcript not found for task {task_id}")

    try:
        processor = OllamaProcessor(host=settings.OLLAMA_HOST)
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

        client = _get_redis_client()
        analysis_key = f"task:{task_id}:analysis"
        client.set(analysis_key, result.model_dump_json())
        client.expire(analysis_key, 604800)

        return result.model_dump()

    except OllamaProcessorError as e:
        logger.error(f"Ollama analysis error for task {task_id}: {e}")
        raise ProcessingError(f"Analysis failed: {str(e)}")
    except Exception as e:
        logger.error(f"Unexpected error analyzing transcript for task {task_id}: {e}")
        raise ProcessingError(f"Analysis failed: {str(e)}")


def get_analysis(task_id: str) -> Dict[str, Any]:
    """Retrieve previously stored analysis result for a task.

    Args:
        task_id: Task ID to get analysis for

    Returns:
        Dictionary with analysis result
    """
    client = _get_redis_client()
    analysis_key = f"task:{task_id}:analysis"

    content = client.get(analysis_key)
    if not content:
        raise NotFoundError(f"No analysis found for task {task_id}")

    content_str = content.decode('utf-8') if isinstance(content, bytes) else content

    try:
        data = json.loads(content_str)
        return data
    except (json.JSONDecodeError, ValueError) as e:
        logger.error(f"Failed to parse analysis JSON for task {task_id}: {e}")
        raise ProcessingError("Analysis data corrupted")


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

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise NotFoundError(f"Transcript not found for task {task_id}")

    try:
        processor = OllamaProcessor(host=settings.OLLAMA_HOST)
        action_config = ACTION_PROMPTS[action_id]
        method = action_config["method"]
        prompt_template = action_config["template"]
        prompt = prompt_template.format(transcript=transcript)

        if method == "summarise":
            result_text, _, _ = processor.summarise(transcript)
        elif method == "extract_action_items":
            result_text, _, _ = processor.extract_action_items(transcript)
        elif method == "generate_proposal":
            result_text, _, _ = processor.generate_proposal(transcript)
        elif method == "generic":
            result_text, _, _ = processor._generate(prompt)
        else:
            raise ProcessingError(f"Unknown method: {method}")

        output_path = _save_generated_content(task_id, action_id, result_text)

        return {
            "task_id": task_id,
            "action_id": action_id,
            "content": result_text,
            "output_path": output_path,
        }

    except OllamaProcessorError as e:
        logger.error(f"Ollama processing error for action {action_id} on task {task_id}: {e}")
        raise ProcessingError(f"Generation failed: {str(e)}")
    except Exception as e:
        logger.error(f"Unexpected error generating {action_id} for task {task_id}: {e}")
        raise ProcessingError(f"Generation failed: {str(e)}")


def get_generated_content(task_id: str, action_type: str) -> Dict[str, Any]:
    """Retrieve previously generated content for a task.

    Args:
        task_id: Task ID to get content for
        action_type: Action type to retrieve

    Returns:
        Dictionary with generated content
    """
    client = _get_redis_client()
    generated_key = f"task:{task_id}:generated:{action_type}"

    content = client.get(generated_key)
    if not content:
        raise NotFoundError(f"No {action_type} content found for task {task_id}")

    content_str = content.decode('utf-8') if isinstance(content, bytes) else content

    task_key = f"task:{task_id}"
    output_path = client.hget(task_key, f"generated_{action_type}_path")
    output_path_str = None
    if output_path:
        output_path_str = output_path.decode('utf-8') if isinstance(output_path, bytes) else output_path

    return {
        "task_id": task_id,
        "action_type": action_type,
        "content": content_str,
        "output_path": output_path_str,
    }


def generate_content(task_id: str, action_type: GenerationType) -> Dict[str, Any]:
    """Generate content from a completed transcription.

    Args:
        task_id: Task ID to generate content for
        action_type: Type of content to generate

    Returns:
        Dictionary with generated content
    """
    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise NotFoundError(f"Transcript not found for task {task_id}")

    try:
        processor = OllamaProcessor(host=settings.OLLAMA_HOST)

        if action_type == GenerationType.SUMMARY:
            result_text, _, _ = processor.generate_summary(transcript)
        elif action_type == GenerationType.PROPOSAL:
            result_text, _, _ = processor.generate_proposal(transcript)
        elif action_type == GenerationType.BRIEF:
            result_text, _, _ = processor.generate_brief(transcript)
        else:
            raise ProcessingError(f"Unknown action type: {action_type}")

        output_path = _save_generated_content(task_id, action_type.value, result_text)

        return {
            "task_id": task_id,
            "action_type": action_type.value,
            "content": result_text,
            "output_path": output_path,
        }

    except OllamaProcessorError as e:
        logger.error(f"Ollama processing error for task {task_id}: {e}")
        raise ProcessingError(f"Generation failed: {str(e)}")
    except Exception as e:
        logger.error(f"Unexpected error generating content for task {task_id}: {e}")
        raise ProcessingError(f"Generation failed: {str(e)}")