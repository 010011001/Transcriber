"""Generation routes for post-transcription content generation."""
import json
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException

from app.config import settings
from app.models import (
    ActionType,
    AnalysisResult,
    GenerationRequest,
    GenerationResponse,
    GenerationType,
    SuggestedAction,
    TaskStatus,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/generate", tags=["generation"])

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
    ],
}

# Action ID to Ollama method and prompt template mapping
ACTION_PROMPTS = {
    "meeting_summary": {
        "method": "summarise",
        "template": """You are a professional meeting analyst. Create a well-structured meeting summary from the following transcript.

Generate a comprehensive meeting summary with these sections:

## Meeting Overview
Brief introduction setting the context, date/time if mentioned, and main purpose.

## Key Discussion Points
Major topics discussed, organized by theme or sequence.

## Decisions Made
Any decisions, agreements, or conclusions reached during the meeting.

## Action Items
Tasks, commitments, or follow-ups identified (who is responsible for what if mentioned).

## Next Steps
Any planned future actions, meetings, or deadlines mentioned.

Be thorough but well-organized. Use markdown formatting.

Transcript:
{transcript}

Meeting Summary:""",
    },
    "action_items": {
        "method": "extract_action_items",
        "template": """Please extract all action items, tasks, commitments, and todo items from the following transcript.

For each action item, provide:
- The specific task or action to be taken
- Who is responsible (if mentioned)
- Any deadline or timeframe mentioned (if applicable)
- The context or reason for the action

Format each action item clearly. If no action items are found, state "No action items identified in this transcript."

Transcript:
{transcript}

Action Items:""",
    },
    "follow_up_email": {
        "method": "generic",
        "template": """Write a professional follow-up email based on the following meeting transcript or discussion.

The email should:
- Summarize key points discussed
- Highlight any decisions made
- Outline action items and who is responsible
- Be professional, concise, and actionable
- Include appropriate greeting and sign-off

Transcript:
{transcript}

Follow-up Email:""",
    },
    "project_proposal": {
        "method": "generate_proposal",
        "template": """You are a professional business analyst. Based on the following transcript, create a comprehensive business proposal document.

Structure the proposal as follows:

## Executive Summary
Brief overview of the proposal's purpose and key benefits.

## Problem Statement
The challenge or opportunity identified from the discussion.

## Proposed Solution
Detailed description of the proposed approach, solution, or initiative.

## Key Benefits
Expected outcomes, advantages, and value proposition.

## Implementation Plan
High-level steps or phases for implementation if discussed.

## Resource Requirements
Budget, team, or resources mentioned or implied.

## Timeline
Any timelines, milestones, or deadlines discussed.

## Risk Considerations
Potential challenges or risks identified and how to mitigate them.

Use professional, persuasive language. Format as a complete proposal document.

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
- Key tasks and activities
- Deliverables at phase end
- Dependencies on previous phases

Use a table format where possible for clarity.

Transcript:
{transcript}

Phase Breakdown:""",
    },
    "tech_stack": {
        "method": "generic",
        "template": """Based on the following transcript, recommend an appropriate technology stack.

For each technology recommended, provide:
- Technology name and category (frontend, backend, database, etc.)
- Justification for why it was chosen
- Alternative considerations if any

Include rationale tied to the requirements or context from the transcript.

Also include:
- Architecture overview
- Integration considerations
- Scalability notes

Transcript:
{transcript}

Tech Stack Recommendation:""",
    },
    "study_notes": {
        "method": "generic",
        "template": """Create structured study notes based on the following transcript (lecture or educational content).

Structure as follows:

## Overview
Brief summary of the topic.

## Key Topics
Main concepts covered.

## Detailed Notes
In-depth explanation of each topic with headers.

## Important Definitions
Key terms and their definitions.

## Examples
Any examples given.

## Summary
Quick recap of key points.

Use clear headers, bullet points, and numbered lists for easy studying.

Transcript:
{transcript}

Study Notes:""",
    },
    "key_concepts": {
        "method": "generic",
        "template": """Extract and explain the key concepts from the following transcript.

For each concept provide:
- Concept name
- Clear definition
- Why it matters or how it applies

Format as a structured list with clear separation between concepts.

Transcript:
{transcript}

Key Concepts:""",
    },
    "quiz_questions": {
        "method": "generic",
        "template": """Based on the following transcript, create 10 quiz questions with answers.

Include a mix of:
- Multiple choice questions
- True/false questions
- Short answer questions

Format as:
Q1: [question]
A: [answer]

Q2: [question]
A: [answer]

... and so on.

Make questions test understanding, not just memorization.

Transcript:
{transcript}

Quiz Questions:""",
    },
    "blog_summary": {
        "method": "generic",
        "template": """Create a concise summary of the following blog post or article transcript.

Structure as follows:

## Summary
2-3 paragraph overview of the main content.

## Key Points
3-5 bullet points of the most important takeaways.

## Who Should Read This
Target audience indication.

Keep it concise and informative.

Transcript:
{transcript}

Blog Summary:""",
    },
    "key_takeaways": {
        "method": "generic",
        "template": """Extract the key takeaways from the following transcript.

Format as a numbered list of concise, actionable takeaways.

Each takeaway should:
- Be a single clear point
- Be understandable without the full transcript
- Be relevant and valuable

Limit to the 5-10 most important points.

Transcript:
{transcript}

Key Takeaways:""",
    },
    "social_posts": {
        "method": "generic",
        "template": """Create 3 social media posts based on the following transcript:

1. **LinkedIn Post** - Professional tone, 150-300 words, include relevant hashtags
2. **Twitter/X Post** - Concise, engaging, max 280 characters
3. **General Post** - Suitable for Facebook or general social media

Label each clearly.

Transcript:
{transcript}

Social Posts:""",
    },
    # News commentary actions
    "news_summary": {
        "method": "generic",
        "template": """Create a news summary from the following transcript.

Structure as follows:

## Main Story
The core news event or story being discussed.

## Key Facts
Verified facts mentioned - who, what, when, where, why.

## Timeline of Events
Chronological sequence of events if applicable.

## People/Organizations Involved
Named individuals and organizations relevant to the story.

## Context
Background information that helps understand why this matters.

Be factual and distinguish between confirmed facts and speculation/opinions.

Transcript:
{transcript}

News Summary:""",
    },
    "key_facts": {
        "method": "generic",
        "template": """Extract and separate verified facts from opinions/speculation in the following transcript.

Format as two sections:

## Verified Facts
Bullet list of concrete facts that can be verified - events, statements, data points, named entities. Do not include interpretation.

## Opinions/Speculation
Bullet list of opinions, speculation, or commentary that are not verifiable facts. Include who expressed them if identifiable.

Be objective and don't editorialize.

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
        "template": """Identify the most interesting, memorable, or important moments from the following podcast transcript.

Create a sequential or timestamped list describing:
- The moment (what happened)
- Who was involved
- Why it was notable or memorable
- Any breakthroughs, surprises, or particularly insightful points

Organize in order of appearance or by significance. Include timecodes if provided.

Select the 5-8 most compelling moments.

Transcript:
{transcript}

Key Moments:""",
    },
    "show_notes": {
        "method": "generic",
        "template": """Create professional show notes for the following podcast episode.

Include:
- Episode title/topic
- Guest(s) with brief bio paragraph
- Timestamps for main sections/topics (if determinable)
- Key topics covered (bullet list)
- Resources, links, or references mentioned (collect all mentioned)
- Any sponsors or callouts mentioned
- Social media handles or follow requests
- Recommended episode intro that could be used

Make these ready-to-publish show notes.

Transcript:
{transcript}

Show Notes:""",
    },
    # Sales pitch actions
    "pitch_summary": {
        "method": "generic",
        "template": """Summarize the sales pitch from the following transcript.

Include:
- Product or service being pitched (name if mentioned)
- Target audience or ideal customer described
- Core value proposition (the main "why")
- Key features highlighted
- Pricing tiers or range mentioned
- Competitive differentiation
- Call to action (what they're asking the audience to do)

Be concise and informative.

Transcript:
{transcript}

Pitch Summary:""",
    },
    "feature_list": {
        "method": "generic",
        "template": """Extract and structure all features and benefits mentioned in the following sales pitch transcript.

For each feature:
- Feature name
- Benefit/explanation of why it matters
- Any technical specs or details provided

Organize by category if multiple product areas discussed. Include pricing tiers if mentioned.

Format as a structured list that could be used as a product spec sheet.

Transcript:
{transcript}

Feature List:""",
    },
    "competitor_analysis": {
        "method": "generic",
        "template": """Analyze competitor mentions and comparisons in the following sales pitch transcript.

For each competitor mentioned:
- Competitor name (or description if not named)
- What was said about them
- How this pitch positions against them
- Any specific claims or comparisons made

Also note:
- Any unsubstantiated claims
- Missing context for comparisons
- Pricing comparisons if mentioned

Be factual and note when claims are not verified.

Transcript:
{transcript}

Competitor Analysis:""",
    },
    # Legal/financial actions
    "document_summary": {
        "method": "generic",
        "template": """Create a plain English summary of the following legal or financial document transcript.

Your summary should:
- Explain the document's purpose in simple terms
- Avoid jargon - translate legal/financial terms to plain language
- State the key parties involved
- Summarize the main points and obligations
- Note any important deadlines or dates
- Flag anything that seems unusual or concerning

This is for a non-expert audience. Make it understandable.

Transcript:
{transcript}

Document Summary:""",
    },
    "key_clauses": {
        "method": "generic",
        "template": """Extract and explain the most important clauses and terms from the following legal or financial document transcript.

For each key clause:
- State the clause in plain English
- Explain why it matters or what it means in practice
- Note any obligations or restrictions it creates
- Flag anything that seems unusual or potentially problematic

Focus on clauses that:
- Create obligations
- Restrict actions
- Define important terms
- Carry penalties or consequences
- Are unusual for this type of document

Format clearly for easy reference.

Transcript:
{transcript}

Key Clauses:""",
    },
    "risk_points": {
        "method": "generic",
        "template": """Identify potential risks, liabilities, and concerns in the following legal or financial document transcript.

For each risk point:
- Describe the risk in plain language
- Explain the potential consequence
- Note who it affects (which party)
- Suggest what to watch for or how to mitigate

Categorize risks as:
- High severity (seek legal advice immediately)
- Medium severity (review carefully)
- Low severity (be aware)

Be thorough - look for hidden risks, vague language, and concerning provisions.

Transcript:
{transcript}

Risk Points:""",
    },
}


def _get_redis_client():
    import redis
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
    from datetime import date
    import re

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


# IMPORTANT: Specific routes MUST be defined before /{task_id} to avoid route conflicts
@router.post("/analyze/{task_id}", response_model=AnalysisResult)
async def analyze_transcript(task_id: str):
    """Analyze a transcript to detect content type and suggest relevant actions.

    Retrieves the transcript from Redis, sends it to Ollama for analysis,
    stores the result in Redis, and returns structured analysis.
    """
    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail=f"Transcript not found for task {task_id}")

    from app.services.ollama_processor import OllamaProcessor, OllamaProcessorError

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

        return result

    except OllamaProcessorError as e:
        logger.error(f"Ollama analysis error for task {task_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Analysis failed: {str(e)}")
    except Exception as e:
        logger.error(f"Unexpected error analyzing transcript for task {task_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Analysis failed: {str(e)}")


@router.get("/analyze/{task_id}", response_model=AnalysisResult)
async def get_analysis(task_id: str):
    """Retrieve previously stored analysis result for a task."""
    client = _get_redis_client()
    analysis_key = f"task:{task_id}:analysis"

    content = client.get(analysis_key)
    if not content:
        raise HTTPException(status_code=404, detail=f"No analysis found for task {task_id}")

    content_str = content.decode('utf-8') if isinstance(content, bytes) else content

    try:
        data = json.loads(content_str)
        return AnalysisResult(**data)
    except (json.JSONDecodeError, ValueError) as e:
        logger.error(f"Failed to parse analysis JSON for task {task_id}: {e}")
        raise HTTPException(status_code=500, detail="Analysis data corrupted")


@router.post("/{task_id}/action")
async def generate_action_content(task_id: str, request: dict):
    """Execute a specific content generation action by action ID."""
    action_id = request.get("action_id")
    if not action_id:
        raise HTTPException(status_code=400, detail="action_id is required")

    if action_id not in ACTION_PROMPTS:
        raise HTTPException(status_code=400, detail=f"Unknown action_id: {action_id}")

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail=f"Transcript not found for task {task_id}")

    from app.services.ollama_processor import OllamaProcessor, OllamaProcessorError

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
            raise HTTPException(status_code=500, detail=f"Unknown method: {method}")

        output_path = _save_generated_content(task_id, action_id, result_text)

        return {
            "task_id": task_id,
            "action_id": action_id,
            "content": result_text,
            "output_path": output_path,
        }

    except OllamaProcessorError as e:
        logger.error(f"Ollama processing error for action {action_id} on task {task_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")
    except Exception as e:
        logger.error(f"Unexpected error generating {action_id} for task {task_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")


@router.get("/{task_id}/{action_type}", response_model=GenerationResponse)
async def get_generated_content(task_id: str, action_type: GenerationType):
    """Retrieve previously generated content for a task."""
    client = _get_redis_client()
    generated_key = f"task:{task_id}:generated:{action_type.value}"

    content = client.get(generated_key)
    if not content:
        raise HTTPException(status_code=404, detail=f"No {action_type.value} content found for task {task_id}")

    content_str = content.decode('utf-8') if isinstance(content, bytes) else content

    task_key = f"task:{task_id}"
    output_path = client.hget(task_key, f"generated_{action_type.value}_path")
    output_path_str = None
    if output_path:
        output_path_str = output_path.decode('utf-8') if isinstance(output_path, bytes) else output_path

    return GenerationResponse(
        task_id=task_id,
        action_type=action_type,
        content=content_str,
        output_path=output_path_str,
    )


@router.post("/{task_id}", response_model=GenerationResponse)
async def generate_content(task_id: str, request: GenerationRequest):
    """Generate content from a completed transcription.

    Retrieves the transcript from Redis, processes it through Ollama
    with the appropriate prompt, stores the result, and returns it.
    """
    action_type = request.action_type

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail=f"Transcript not found for task {task_id}")

    from app.services.ollama_processor import OllamaProcessor, OllamaProcessorError

    try:
        processor = OllamaProcessor(host=settings.OLLAMA_HOST)

        if action_type == GenerationType.SUMMARY:
            result_text, _, _ = processor.generate_summary(transcript)
        elif action_type == GenerationType.PROPOSAL:
            result_text, _, _ = processor.generate_proposal(transcript)
        elif action_type == GenerationType.BRIEF:
            result_text, _, _ = processor.generate_brief(transcript)
        else:
            raise HTTPException(status_code=400, detail=f"Unknown action type: {action_type}")

        output_path = _save_generated_content(task_id, action_type.value, result_text)

        return GenerationResponse(
            task_id=task_id,
            action_type=action_type,
            content=result_text,
            output_path=output_path,
        )

    except OllamaProcessorError as e:
        logger.error(f"Ollama processing error for task {task_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")
    except Exception as e:
        logger.error(f"Unexpected error generating content for task {task_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Generation failed: {str(e)}")
