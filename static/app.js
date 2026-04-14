/**
 * SoundInk Transcription - Frontend Application
 * Handles transcription, processing, and dashboard with screen switching
 */

const API_BASE = window.location.origin;
const POLL_INTERVAL = 2000;
const DASHBOARD_REFRESH_INTERVAL = 5000;

// ========================================
// State
// ========================================
let currentTaskId = null;
let storedTaskId = null;
let pollTimer = null;
let dashboardTimer = null;
let currentSourceName = '';
let currentSourceUrl = '';
let activeSubmitButton = null;
let currentScreen = 'workspace';
let storedTranscript = null; // Holds transcript for action generation

// ========================================
// Screen Switching
// ========================================
function switchScreen(screenName) {
    if (screenName === 'dashboard') {
        window.location.href = '/dashboard.html';
        return;
    }
    document.querySelectorAll('.screen').forEach(s => s.classList.remove('active'));

    // Show target screen
    const screen = document.getElementById(`screen-${screenName}`);
    if (screen) {
        screen.classList.add('active');
        currentScreen = screenName;
    }

    // Update nav active states
    document.querySelectorAll('.nav-item').forEach(item => {
        if (item.dataset.screen === screenName) {
            item.classList.add('active');
        } else {
            item.classList.remove('active');
        }
    });

    // Start/stop dashboard refresh
    if (screenName === 'dashboard') {
        loadDashboardData();
        startDashboardRefresh();
    } else {
        stopDashboardRefresh();
    }
}

function startDashboardRefresh() {
    stopDashboardRefresh();
    dashboardTimer = setInterval(loadDashboardData, DASHBOARD_REFRESH_INTERVAL);
}

function stopDashboardRefresh() {
    if (dashboardTimer) {
        clearInterval(dashboardTimer);
        dashboardTimer = null;
    }
}

// ========================================
// Tab Switching
// ========================================
function switchTab(tabName) {
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.tab === tabName);
    });
    document.querySelectorAll('.tab-content').forEach(content => {
        content.classList.toggle('active', content.id === `${tabName}-tab`);
    });
}

// ========================================
// Source Type Switching
// ========================================
function switchSource(source) {
    document.querySelectorAll('.toggle-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.source === source);
    });
    document.getElementById('file-section')?.classList.toggle('hidden', source !== 'file');
    document.getElementById('url-section')?.classList.toggle('hidden', source !== 'url');
}

// ========================================
// UI State Functions
// ========================================
function hideAllSections() {
    ['status-section', 'results-section', 'error-section'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.classList.add('hidden');
    });
    const prog = document.getElementById('progress-fill');
    if (prog) prog.style.width = '0%';
}

function resetStatusSteps() {
    ['upload', 'transcribe', 'summarise', 'save', 'done'].forEach(step => {
        const el = document.getElementById(`step-${step}`);
        if (el) el.classList.remove('active', 'completed');
    });
}

function setStatusStep(stepName) {
    resetStatusSteps();
    const step = document.getElementById(`step-${stepName}`);
    if (step) step.classList.add('active');

    // Update worker chips
    const chipMap = { 'upload': 'chip-upload', 'transcribe': 'chip-whisper', 'summarise': 'chip-ollama', 'save': 'chip-save' };
    Object.keys(chipMap).forEach(key => {
        const chip = document.getElementById(chipMap[key]);
        if (chip) {
            chip.classList.remove('active', 'completed');
            if (key === stepName) chip.classList.add('active');
        }
    });

    // Animate progress bar
    const progressMap = { 'upload': '15%', 'transcribe': '45%', 'summarise': '85%', 'save': '95%', 'done': '100%' };
    const fill = document.getElementById('progress-fill');
    if (fill && progressMap[stepName]) fill.style.width = progressMap[stepName];
    const modernFill = document.getElementById('processing-progress-bar');
    if (modernFill && progressMap[stepName]) modernFill.style.width = progressMap[stepName];
    const modernText = document.getElementById('processing-percent');
    if (modernText && progressMap[stepName]) modernText.textContent = progressMap[stepName];
}

function completeStatusStep(stepName) {
    const step = document.getElementById(`step-${stepName}`);
    if (step) {
        step.classList.remove('active');
        step.classList.add('completed');
    }
    const chipMap = { 'upload': 'chip-upload', 'transcribe': 'chip-whisper', 'summarise': 'chip-ollama', 'save': 'chip-save' };
    const chip = document.getElementById(chipMap[stepName]);
    if (chip) {
        chip.classList.remove('active');
        chip.classList.add('completed');
    }
}

function setButtonLoading(button, isLoading) {
    if (!button) return;
    const btnText = button.querySelector('.btn-text');
    const spinner = button.querySelector('.spinner');
    if (isLoading) {
        button.disabled = true;
        if (btnText) btnText.classList.add('hidden');
        if (spinner) spinner.classList.remove('hidden');
    } else {
        button.disabled = false;
        if (btnText) btnText.classList.remove('hidden');
        if (spinner) spinner.classList.add('hidden');
    }
}

function resetAllButtonStates() {
    setButtonLoading(document.getElementById('file-submit'), false);
    setButtonLoading(document.getElementById('url-submit'), false);
    activeSubmitButton = null;
}

function showError(message) {
    hideAllSections();
    resetAllButtonStates();
    stopPolling();
    showErrorModal(message);
}

function showErrorModal(message) {
    const overlay = document.getElementById('error-modal-overlay');
    const msgEl = document.getElementById('error-modal-message');
    if (!overlay || !msgEl) return;
    msgEl.textContent = message || 'An unexpected error occurred.';
    overlay.classList.add('active');
}

function hideErrorModal() {
    const overlay = document.getElementById('error-modal-overlay');
    if (overlay) overlay.classList.remove('active');
}

function resetToUpload() {
    hideErrorModal();
    resetAllButtonStates();
    switchScreen('workspace');
    // Clear file input
    const fileInput = document.getElementById('file-input');
    if (fileInput) fileInput.value = '';
    const fileName = document.getElementById('file-name');
    if (fileName) {
        fileName.textContent = '';
        fileName.classList.remove('has-file');
    }
    // Clear URL input
    const videoUrl = document.getElementById('video-url');
    if (videoUrl) videoUrl.value = '';
    currentTaskId = null;
    storedTaskId = null;
    currentSourceName = '';
    currentSourceUrl = '';
}

function cleanTranscript(text) {
    if (!text) return '';
    text = text.replace(/^Speaker\s+\d+\s*$/gm, '');
    text = text.replace(/^\d{2}:\d{2}(:\d{2})?\s*$/gm, '');
    text = text.replace(/^[-\s]*$/gm, '');
    const sentences = text
        .replace(/\n+/g, ' ')
        .split(/(?<=[.!?])\s+/)
        .filter(s => s.trim().length > 0);
    const paragraphs = [];
    for (let i = 0; i < sentences.length; i += 4) {
        const chunk = sentences.slice(i, i + 4).join(' ');
        if (chunk.trim()) paragraphs.push('<p>' + chunk.trim() + '</p>');
    }
    return paragraphs.join('');
}

function showResults(transcript, summary, outputFolder, sourceName) {
    hideAllSections();
    resetAllButtonStates();
    storedTranscript = transcript;
    const container = document.getElementById('transcript-container');
    if (container) container.innerHTML = cleanTranscript(transcript);
    const editorTitle = document.getElementById('editor-title');
    if (editorTitle) editorTitle.textContent = sourceName || 'Transcription Recording';
    currentSourceName = sourceName || 'transcription';

    // Update subtitle with source type
    const subtitleEl = document.getElementById('result-subtitle');
    if (subtitleEl) {
        subtitleEl.textContent = 'Transcribed from YouTube.';
    }

    // Clear detected context
    const detectedCtx = document.getElementById('detected-context');
    if (detectedCtx) detectedCtx.textContent = '';

    // Clear previous action cards
    const cardsContainer = document.getElementById('action-cards-container');
    if (cardsContainer) cardsContainer.innerHTML = '';

    // Show loading state in synthesis cards track
    const track = document.getElementById('synthesis-cards-track');
    const dots = document.getElementById('synthesis-scroll-dots');
    if (track) {
        track.innerHTML = `
            <div class="synthesis-loading-state">
                <div class="spinner"></div>
                <span>Analyzing content...</span>
            </div>
        `;
    }
    if (dots) dots.innerHTML = '';

    // Trigger AI analysis if we have a task ID
    if (currentTaskId) {
        analyzeTranscript(currentTaskId);
    } else {
        showAllFallbackButtons();
    }

    if (outputFolder) {
        const folderEl = document.getElementById('output-folder');
        if (folderEl) folderEl.textContent = `Saved to outputs/${outputFolder.split('/').pop()}/`;
    }
}

// ========================================
// Dynamic Action Analysis
// ========================================
async function analyzeTranscript(taskId) {
    try {
        // Use our new endpoint for content type detection
        const response = await fetch(`${API_BASE}/generate/detect-type/${taskId}`, {
            method: 'GET',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${localStorage.getItem('soundink_access_token')}`
            }
        });

        if (!response.ok) throw new Error(`HTTP ${response.status}`);

        const detectionResult = await response.json();

        // Convert to the format expected by renderDynamicActionButtons
        const analysis = {
            content_type: detectionResult.content_type,
            confidence: detectionResult.confidence,
            suggested_actions: detectionResult.cards.map(card => ({
                id: card.id,
                label: card.label,
                description: '', // We'll populate this based on content type
                card_description: '' // We'll populate this based on content type
            })),
            all_actions: [] // We can populate this if needed
        };

        renderDynamicActionButtons(analysis);
    } catch (err) {
        // console.error('Analysis error:', err);
        showAllFallbackButtons();
    }
}

function renderDynamicActionButtons(analysis) {
    const track = document.getElementById('synthesis-cards-track');
    const dots = document.getElementById('synthesis-scroll-dots');
    if (!track) return;

    const confidence = analysis.confidence || 0.8;
    const contentType = analysis.content_type || 'unknown';
    const primaryActions = analysis.suggested_actions || [];
    const allActions = analysis.all_actions || [];

    track.innerHTML = '';

    if (primaryActions.length === 0) {
        track.innerHTML = '<div class="synthesis-loading-state"><span>No actions available</span></div>';
        if (dots) dots.innerHTML = '';
        return;
    }

    // Build CTA labels
    const ctaLabels = {
        // Meeting actions
        meeting_summary: 'VIEW SYNTHESIS',
        action_items: 'VIEW ITEMS',
        follow_up_email: 'VIEW EMAIL',
        // Discovery call actions
        project_proposal: 'REVIEW PROPOSAL',
        cost_estimate: 'VIEW ESTIMATE',
        sow: 'VIEW SOW',
        // Project discussion actions
        build_plan: 'VIEW PLAN',
        phase_breakdown: 'VIEW PHASES',
        tech_stack: 'VIEW STACK',
        // Lecture actions
        study_notes: 'VIEW NOTES',
        key_concepts: 'VIEW CONCEPTS',
        quiz_questions: 'VIEW QUIZ',
        // Blog actions
        blog_summary: 'VIEW SUMMARY',
        key_takeaways: 'VIEW TAKEAWAYS',
        social_posts: 'VIEW POSTS',
        // News commentary actions
        news_summary: 'VIEW SUMMARY',
        key_facts: 'VIEW FACTS',
        opinion_analysis: 'VIEW ANALYSIS',
        // Interview actions
        interview_summary: 'VIEW SUMMARY',
        key_quotes: 'VIEW QUOTES',
        bio_draft: 'VIEW BIO',
        // Podcast actions
        episode_summary: 'VIEW SUMMARY',
        key_moments: 'VIEW MOMENTS',
        show_notes: 'VIEW NOTES',
        // Sales pitch actions
        pitch_summary: 'VIEW SUMMARY',
        feature_list: 'VIEW FEATURES',
        competitor_analysis: 'VIEW ANALYSIS',
        // Legal/financial actions
        document_summary: 'VIEW SUMMARY',
        key_clauses: 'VIEW CLAUSES',
        risk_points: 'VIEW RISKS',
    };

    // Build icon map
    const iconMap = {
        // Meeting actions
        meeting_summary: 'description',
        action_items: 'checklist',
        follow_up_email: 'mail',
        // Discovery call actions
        project_proposal: 'description',
        cost_estimate: 'attach_money',
        sow: 'article',
        // Project discussion actions
        build_plan: 'construction',
        phase_breakdown: 'view_kanban',
        tech_stack: 'settings',
        // Lecture actions
        study_notes: 'menu_book',
        key_concepts: 'lightbulb',
        quiz_questions: 'quiz',
        // Blog actions
        blog_summary: 'newspaper',
        key_takeaways: 'flag',
        social_posts: 'share',
        // News commentary actions
        news_summary: 'newspaper',
        key_facts: 'check_circle',
        opinion_analysis: 'analytics',
        // Interview actions
        interview_summary: 'mic',
        key_quotes: 'format_quote',
        bio_draft: 'person',
        // Podcast actions
        episode_summary: 'podcasts',
        key_moments: 'star',
        show_notes: 'note',
        // Sales pitch actions
        pitch_summary: 'campaign',
        feature_list: 'list',
        competitor_analysis: 'compare_arrows',
        // Legal/financial actions
        document_summary: 'description',
        key_clauses: 'gavel',
        risk_points: 'warning',
    };

    // Confidence tiers - but always filter to content-appropriate actions when type is known
    // When content_type is "unknown", only show generic actions (blog_summary, key_takeaways, social_posts)
    const isUnknownType = contentType === 'unknown';

    // Generic actions that work for any content type
    const genericActionIds = ['blog_summary', 'key_takeaways', 'social_posts'];

    if (isUnknownType) {
        // For unknown content type, filter to only generic actions
        const unknownActions = primaryActions.filter(a => genericActionIds.includes(a.id));
        if (unknownActions.length > 0) {
            unknownActions.forEach((action) => {
                track.appendChild(createActionCard(action, ctaLabels, iconMap, false));
            });
        } else if (allActions.length > 0) {
            // If no generic actions in primary, get them from all_actions
            const fallbackActions = allActions.filter(a => genericActionIds.includes(a.id));
            fallbackActions.forEach((action) => {
                track.appendChild(createActionCard(action, ctaLabels, iconMap, false));
            });
        }
    } else if (confidence >= 0.8) {
        // High confidence: show only detected type's cards
        primaryActions.forEach((action) => {
            track.appendChild(createActionCard(action, ctaLabels, iconMap, false));
        });
    } else if (confidence >= 0.6 && confidence < 0.8) {
        // Medium-high confidence: show primary + collapsed More Options
        primaryActions.forEach((action) => {
            track.appendChild(createActionCard(action, ctaLabels, iconMap, false));
        });
        // Add More Options expandable
        const otherActions = allActions.filter(a => !primaryActions.some(p => p.id === a.id));
        if (otherActions.length > 0) {
            track.appendChild(createMoreOptionsCard(otherActions, ctaLabels, iconMap));
        }
    } else if (confidence >= 0.4 && confidence < 0.6) {
        // Medium-low confidence: show all cards grouped with suggested badge
        // First, add suggested section label
        const suggestedLabel = document.createElement('div');
        suggestedLabel.className = 'synthesis-group-label';
        suggestedLabel.innerHTML = '<span class="suggested-badge">Suggested</span> for this content';
        track.appendChild(suggestedLabel);

        primaryActions.forEach((action) => {
            track.appendChild(createActionCard(action, ctaLabels, iconMap, true));
        });

        // Add divider and Other Options section
        if (allActions.length > primaryActions.length) {
            const otherLabel = document.createElement('div');
            otherLabel.className = 'synthesis-group-label';
            otherLabel.textContent = 'Other Options';
            track.appendChild(otherLabel);

            const otherActions = allActions.filter(a => !primaryActions.some(p => p.id === a.id));
            otherActions.forEach((action) => {
                track.appendChild(createActionCard(action, ctaLabels, iconMap, false));
            });
        }
    } else {
        // Low confidence (< 0.4): show generic actions only
        const detectedCtx = document.getElementById('detected-context');
        if (detectedCtx) {
            detectedCtx.textContent = 'Showing general purpose options';
        }
        const lowConfidenceActions = allActions.filter(a => genericActionIds.includes(a.id));
        lowConfidenceActions.forEach((action) => {
            track.appendChild(createActionCard(action, ctaLabels, iconMap, false));
        });
    }

    // Render dots based on visible cards (excluding group labels)
    if (dots) {
        dots.innerHTML = '';
        const visibleCards = track.querySelectorAll('.synthesis-card:not(.more-options-card)');
        visibleCards.forEach((_, i) => {
            const dot = document.createElement('div');
            dot.className = 'scroll-dot' + (i === 0 ? ' active' : '');
            dot.dataset.index = i;
            dot.addEventListener('click', () => scrollToCard(i));
            dots.appendChild(dot);
        });
    }

    // Setup scroll arrows
    setupScrollArrows();

    // Arrow event listeners
    document.getElementById('scroll-left')?.addEventListener('click', () => scrollLeft());
    document.getElementById('scroll-right')?.addEventListener('click', () => scrollRight());

    // Track scroll to update dots
    track.addEventListener('scroll', updateScrollDots);

    // CTA click delegation
    track.querySelectorAll('.synthesis-card-cta').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            const actionId = btn.dataset.action;
            handleSynthesisCardClick(actionId);
        });
    });

    // More options expand/collapse
    track.querySelectorAll('.more-options-toggle').forEach(toggle => {
        toggle.addEventListener('click', (e) => {
            e.stopPropagation();
            const moreCard = toggle.closest('.more-options-card');
            const moreContent = moreCard.querySelector('.more-options-content');
            const isExpanded = moreCard.classList.toggle('expanded');
            toggle.innerHTML = isExpanded ? '▲ Less Options' : '▼ More Options';
            moreContent.style.display = isExpanded ? 'flex' : 'none';
        });
    });
}

function createActionCard(action, ctaLabels, iconMap, isHighlighted) {
    const card = document.createElement('div');
    card.className = 'synthesis-card' + (isHighlighted ? ' highlighted' : '');
    card.dataset.action = action.id;
    card.innerHTML = `
        <div class="synthesis-card-header">
            <div class="synthesis-card-icon">
                <span class="material-symbols-outlined">${iconMap[action.id] || 'article'}</span>
            </div>
            <div class="synthesis-card-external">
                <span class="material-symbols-outlined" style="font-size:1rem;">open_in_new</span>
            </div>
        </div>
        <div class="synthesis-card-title">${action.label}</div>
        <div class="synthesis-card-description">${action.card_description || action.description || ''}</div>
        <button class="synthesis-card-cta" data-action="${action.id}">
            <span class="btn-text">${ctaLabels[action.id] || 'GENERATE'}</span>
            <span class="spinner hidden"></span>
        </button>
    `;
    return card;
}

function createMoreOptionsCard(moreActions, ctaLabels, iconMap) {
    const card = document.createElement('div');
    card.className = 'synthesis-card more-options-card';
    card.innerHTML = `
        <div class="synthesis-card-header">
            <div class="synthesis-card-icon">
                <span class="material-symbols-outlined">more_horiz</span>
            </div>
        </div>
        <div class="synthesis-card-title">More Options</div>
        <div class="synthesis-card-description">${moreActions.length} additional actions available</div>
        <button class="more-options-toggle">▼ More Options</button>
        <div class="more-options-content" style="display: none; flex-direction: column; gap: 0.75rem; margin-top: 1rem; width: 100%;">
            ${moreActions.map(action => `
                <button class="synthesis-card-cta" data-action="${action.id}" style="width: 100%;">
                    <span class="btn-text">${ctaLabels[action.id] || 'GENERATE'}</span>
                </button>
            `).join('')}
        </div>
    `;
    return card;
}

function showAllFallbackButtons() {
    const track = document.getElementById('synthesis-cards-track');
    const dots = document.getElementById('synthesis-scroll-dots');
    const detectedCtx = document.getElementById('detected-context');

    if (detectedCtx) {
        detectedCtx.textContent = 'Showing all available options';
    }

    if (!track) return;

    const ctaLabels = {
        meeting_summary: 'VIEW SYNTHESIS', action_items: 'VIEW ITEMS',
        follow_up_email: 'VIEW EMAIL', project_proposal: 'REVIEW PROPOSAL',
        cost_estimate: 'VIEW ESTIMATE', sow: 'VIEW SOW',
        build_plan: 'VIEW PLAN', phase_breakdown: 'VIEW PHASES',
        tech_stack: 'VIEW STACK', study_notes: 'VIEW NOTES',
        key_concepts: 'VIEW CONCEPTS', quiz_questions: 'VIEW QUIZ',
        blog_summary: 'VIEW SUMMARY', key_takeaways: 'VIEW TAKEAWAYS',
        social_posts: 'VIEW POSTS', news_summary: 'VIEW SUMMARY',
        key_facts: 'VIEW FACTS', opinion_analysis: 'VIEW ANALYSIS',
        interview_summary: 'VIEW SUMMARY', key_quotes: 'VIEW QUOTES',
        bio_draft: 'VIEW BIO', episode_summary: 'VIEW SUMMARY',
        key_moments: 'VIEW MOMENTS', show_notes: 'VIEW NOTES',
        pitch_summary: 'VIEW SUMMARY', feature_list: 'VIEW FEATURES',
        competitor_analysis: 'VIEW ANALYSIS', document_summary: 'VIEW SUMMARY',
        key_clauses: 'VIEW CLAUSES', risk_points: 'VIEW RISKS',
    };

    const iconMap = {
        meeting_summary: 'description', action_items: 'checklist',
        follow_up_email: 'mail', project_proposal: 'description',
        cost_estimate: 'attach_money', sow: 'article',
        build_plan: 'construction', phase_breakdown: 'view_kanban',
        tech_stack: 'settings', study_notes: 'menu_book',
        key_concepts: 'lightbulb', quiz_questions: 'quiz',
        blog_summary: 'newspaper', key_takeaways: 'flag',
        social_posts: 'share', news_summary: 'newspaper',
        key_facts: 'check_circle', opinion_analysis: 'analytics',
        interview_summary: 'mic', key_quotes: 'format_quote',
        bio_draft: 'person', episode_summary: 'podcasts',
        key_moments: 'star', show_notes: 'note',
        pitch_summary: 'campaign', feature_list: 'list',
        competitor_analysis: 'compare_arrows', document_summary: 'description',
        key_clauses: 'gavel', risk_points: 'warning',
    };

    const allActions = [
        { id: 'meeting_summary', label: '📝 Meeting Summary', card_description: 'Comprehensive overview of key discussion points, decisions made, and action items from the meeting.' },
        { id: 'action_items', label: '✅ Action Items', card_description: 'Extracted tasks, owners, and deadlines organized in a clean checklist format.' },
        { id: 'follow_up_email', label: '📧 Follow-up Email', card_description: 'Professional follow-up email summarizing outcomes and next steps.' },
        { id: 'project_proposal', label: '📋 Project Proposal', card_description: 'Full business proposal with scope, timeline, budget, and deliverables.' },
        { id: 'cost_estimate', label: '💰 Cost Estimate', card_description: 'Itemized cost breakdown with assumptions and pricing.' },
        { id: 'sow', label: '📄 Statement of Work', card_description: 'Formal statement of work document for contractual purposes.' },
        { id: 'build_plan', label: '🏗️ Build Plan', card_description: 'Step-by-step build plan with phases, tasks, and milestones.' },
        { id: 'phase_breakdown', label: '📊 Phase Breakdown', card_description: 'Detailed phase breakdown with tasks and deliverables per phase.' },
        { id: 'tech_stack', label: '⚙️ Tech Stack', card_description: 'Recommended technology stack with justification based on requirements.' },
        { id: 'study_notes', label: '📚 Study Notes', card_description: 'Structured study notes with headers, key topics, and definitions.' },
        { id: 'key_concepts', label: '💡 Key Concepts', card_description: 'Key concepts with definitions and explanations from the content.' },
        { id: 'quiz_questions', label: '❓ Quiz Questions', card_description: '10 quiz questions with answers to test understanding.' },
        { id: 'blog_summary', label: '📰 Blog Summary', card_description: 'Concise summary of the blog post with key points and takeaways.' },
        { id: 'key_takeaways', label: '🎯 Key Takeaways', card_description: 'Numbered list of key takeaways from the content.' },
        { id: 'social_posts', label: '📱 Social Posts', card_description: 'LinkedIn, Twitter/X, and general social media posts.' },
        { id: 'news_summary', label: '📰 News Summary', card_description: 'Main news story, key facts, and timeline of events.' },
        { id: 'key_facts', label: '✅ Key Facts', card_description: 'Bullet list of verified facts separated from opinions.' },
        { id: 'opinion_analysis', label: '🎯 Opinion Analysis', card_description: 'Author stance, arguments, and fact vs opinion analysis.' },
        { id: 'interview_summary', label: '🎤 Interview Summary', card_description: 'Guest background, topics discussed, and key moments.' },
        { id: 'key_quotes', label: '💬 Key Quotes', card_description: 'Notable quotable statements from the interview.' },
        { id: 'bio_draft', label: '👤 Bio Draft', card_description: 'Professional bio for the interviewee based on interview.' },
        { id: 'episode_summary', label: '🎙️ Episode Summary', card_description: 'Episode overview, guest info, and main topics.' },
        { id: 'key_moments', label: '⭐ Key Moments', card_description: 'Most interesting or important moments from the episode.' },
        { id: 'show_notes', label: '📋 Show Notes', card_description: 'Professional show notes with guest bio and resources.' },
        { id: 'pitch_summary', label: '🎯 Pitch Summary', card_description: 'Product/service pitched and key value propositions.' },
        { id: 'feature_list', label: '⚙️ Feature List', card_description: 'Structured list of features and benefits mentioned.' },
        { id: 'competitor_analysis', label: '🔍 Competitive Analysis', card_description: 'Competitor mentions and how the pitch differentiates.' },
        { id: 'document_summary', label: '📄 Document Summary', card_description: 'Plain English summary of legal or financial document.' },
        { id: 'key_clauses', label: '⚖️ Key Clauses', card_description: 'Important terms, obligations, and conditions extracted.' },
        { id: 'risk_points', label: '⚠️ Risk Points', card_description: 'Potential risks, liabilities, and concerns identified.' },
    ];

    track.innerHTML = '';
    allActions.forEach((action, index) => {
        const card = document.createElement('div');
        card.className = 'synthesis-card';
        card.dataset.action = action.id;
        card.innerHTML = `
            <div class="synthesis-card-header">
                <div class="synthesis-card-icon">
                    <span class="material-symbols-outlined">${iconMap[action.id] || 'article'}</span>
                </div>
                <div class="synthesis-card-external">
                    <span class="material-symbols-outlined" style="font-size:1rem;">open_in_new</span>
                </div>
            </div>
            <div class="synthesis-card-title">${action.label}</div>
            <div class="synthesis-card-description">${action.card_description}</div>
            <button class="synthesis-card-cta" data-action="${action.id}">
                <span class="btn-text">${ctaLabels[action.id] || 'GENERATE'}</span>
                <span class="spinner hidden"></span>
            </button>
        `;
        track.appendChild(card);
    });

    if (dots) {
        dots.innerHTML = '';
        allActions.forEach((_, i) => {
            const dot = document.createElement('div');
            dot.className = 'scroll-dot' + (i === 0 ? ' active' : '');
            dot.dataset.index = i;
            dot.addEventListener('click', () => scrollToCard(i));
            dots.appendChild(dot);
        });
    }

    setupScrollArrows();

    document.getElementById('scroll-left')?.addEventListener('click', () => scrollLeft());
    document.getElementById('scroll-right')?.addEventListener('click', () => scrollRight());

    track.addEventListener('scroll', updateScrollDots);

    track.querySelectorAll('.synthesis-card-cta').forEach(btn => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            const actionId = btn.dataset.action;
            handleSynthesisCardClick(actionId);
        });
    });
}

// ========================================
// Scroll Navigation
// ========================================
function setupScrollArrows() {
    const track = document.getElementById('synthesis-cards-track');
    const leftArrow = document.getElementById('scroll-left');
    const rightArrow = document.getElementById('scroll-right');
    if (!track) return;

    const update = () => {
        const maxScroll = track.scrollWidth - track.clientWidth;
        if (leftArrow) leftArrow.classList.toggle('hidden', track.scrollLeft <= 5);
        if (rightArrow) rightArrow.classList.toggle('hidden', track.scrollLeft >= maxScroll - 5);
    };

    track.addEventListener('scroll', update, { passive: true });
    update();
}

function scrollLeft() {
    const track = document.getElementById('synthesis-cards-track');
    if (!track) return;
    const card = track.querySelector('.synthesis-card');
    const cardWidth = card ? card.offsetWidth + 16 : 292; // card + gap
    track.scrollBy({ left: -cardWidth * 1, behavior: 'smooth' });
}

function scrollRight() {
    const track = document.getElementById('synthesis-cards-track');
    if (!track) return;
    const card = track.querySelector('.synthesis-card');
    const cardWidth = card ? card.offsetWidth + 16 : 292;
    track.scrollBy({ left: cardWidth * 1, behavior: 'smooth' });
}

function scrollToCard(index) {
    const track = document.getElementById('synthesis-cards-track');
    if (!track) return;
    const card = track.querySelector('.synthesis-card');
    const cardWidth = card ? card.offsetWidth + 16 : 292;
    track.scrollTo({ left: index * cardWidth, behavior: 'smooth' });
}

function updateScrollDots() {
    const track = document.getElementById('synthesis-cards-track');
    const dots = document.querySelectorAll('.scroll-dot');
    if (!track || dots.length === 0) return;

    const maxScroll = track.scrollWidth - track.clientWidth;
    const progress = maxScroll > 0 ? track.scrollLeft / maxScroll : 0;
    const activeIndex = Math.round(progress * (dots.length - 1));

    dots.forEach((dot, i) => {
        dot.classList.toggle('active', i === activeIndex);
    });
}

// ========================================
// Synthesis Card Click Handler
// ========================================
async function handleSynthesisCardClick(actionId) {
    const taskId = storedTaskId || currentTaskId;
    if (!taskId) {
        showError('No active transcription. Please transcribe a file first.');
        return;
    }

    const card = document.querySelector(`.synthesis-card[data-action="${actionId}"]`);
    if (!card) return;

    const cardId = `action-card-${actionId}`;
    const existingCard = document.getElementById(cardId);

    // If result card already exists, toggle it
    if (existingCard) {
        existingCard.classList.toggle('expanded');
        return;
    }

    // Show loading state on card
    card.classList.add('generating');
    const ctaBtn = card.querySelector('.synthesis-card-cta');
    const btnText = ctaBtn?.querySelector('.btn-text');
    const spinner = ctaBtn?.querySelector('.spinner');
    if (ctaBtn) ctaBtn.disabled = true;
    if (btnText) btnText.classList.add('hidden');
    if (spinner) spinner.classList.remove('hidden');

    // Create result card below synthesis section
    const cardsContainer = document.getElementById('action-cards-container');
    if (!cardsContainer) return;

    const actionLabels = {
        meeting_summary: 'Meeting Summary', action_items: 'Action Items',
        follow_up_email: 'Follow-up Email', project_proposal: 'Project Proposal',
        cost_estimate: 'Cost Estimate', sow: 'Statement of Work',
        build_plan: 'Build Plan', phase_breakdown: 'Phase Breakdown',
        tech_stack: 'Tech Stack', study_notes: 'Study Notes',
        key_concepts: 'Key Concepts', quiz_questions: 'Quiz Questions',
        blog_summary: 'Blog Summary', key_takeaways: 'Key Takeaways',
        social_posts: 'Social Posts',
        news_summary: 'News Summary', key_facts: 'Key Facts',
        opinion_analysis: 'Opinion Analysis', episode_summary: 'Episode Summary',
        key_takeaways: 'Key Takeaways', guest_insights: 'Guest Insights',
        topics: 'Topics Covered', overview: 'Overview', key_quotes: 'Key Quotes',
        conclusions: 'Conclusions', client_needs: 'Client Requirements',
        proposal_points: 'Proposal Points', cost_estimate: 'Budget Indicators',
        summary: 'Summary', key_points: 'Key Points', notable_quotes: 'Notable Quotes',
        next_steps: 'Next Steps', decisions: 'Decisions Made', phases: 'Project Phases',
        risks: 'Risks & Concerns', key_steps: 'Key Steps', prerequisites: 'Prerequisites',
        tips: 'Tips & Warnings', main_topics: 'Main Topics'
    };

    const resultCard = document.createElement('div');
    resultCard.className = 'action-card expanded';
    resultCard.id = cardId;
    resultCard.innerHTML = `
        <div class="action-card-header" onclick="toggleActionCard('${actionId}')">
            <span class="action-card-title">${actionLabels[actionId] || actionId}</span>
            <div class="action-card-toggle">
                <span class="material-symbols-outlined">expand_more</span>
            </div>
        </div>
        <div class="action-card-body">
            <div class="action-card-loading">
                <div class="spinner"></div>
                <span>Generating...</span>
            </div>
        </div>
    `;
    cardsContainer.appendChild(resultCard);

    try {
        // Use our new endpoint for card generation
        const response = await fetch(`${API_BASE}/generate/card/${taskId}/${actionId}`, {
            method: 'GET',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${localStorage.getItem('soundink_access_token')}`
            }
        });

        if (!response.ok) {
            const errData = await response.json().catch(() => ({}));
            throw new Error(errData.detail || `HTTP ${response.status}`);
        }

        const data = await response.json();
        const htmlContent = window.marked ? marked.parse(data.content || '') : (data.content || '');

        const body = resultCard.querySelector('.action-card-body');
        body.innerHTML = `
            <div class="action-card-actions">
                <button class="action-card-btn" onclick="copyActionCard(this, '${actionId}')" title="Copy">
                    <span class="material-symbols-outlined">content_copy</span> Copy
                </button>
                <button class="action-card-btn" onclick="downloadActionCardTxt('${actionId}')" title="Download TXT">
                    <span class="material-symbols-outlined">download</span> TXT
                </button>
                <button class="action-card-btn" onclick="downloadActionCardPdf('${actionId}')" title="Download PDF">
                    <span class="material-symbols-outlined">picture_as_pdf</span> PDF
                </button>
            </div>
            <div class="action-card-content" data-raw="${encodeURIComponent(data.content || '')}">${htmlContent}</div>
        `;
    } catch (err) {
        const body = resultCard.querySelector('.action-card-body');
        if (body) {
            body.innerHTML = `
                <div class="action-card-error">
                    <strong>Error:</strong> ${err.message || 'Generation failed.'}
                </div>
            `;
        }
    } finally {
        // Reset card loading state
        card.classList.remove('generating');
        if (ctaBtn) ctaBtn.disabled = false;
        if (btnText) btnText.classList.remove('hidden');
        if (spinner) spinner.classList.add('hidden');
    }
}

// ========================================
// Custom Generation
// ========================================
async function handleCustomGeneration() {
    const taskId = storedTaskId || currentTaskId;
    if (!taskId) {
        showError('No active transcription. Please transcribe a file first.');
        return;
    }

    const textarea = document.querySelector('.synthesis-custom textarea');
    const prompt = textarea?.value.trim();
    if (!prompt) {
        showError('Please enter a custom prompt.');
        return;
    }

    const button = document.querySelector('.synthesis-custom button');
    const originalText = button?.textContent || 'Generate';
    const resultDiv = document.querySelector('.custom-result');

    // Show loading state
    if (button) {
        button.textContent = 'Generating...';
        button.disabled = true;
    }
    if (resultDiv) {
        resultDiv.innerHTML = '<div class="action-card-loading"><div class="spinner"></div><span>Generating...</span></div>';
    }

    try {
        const response = await fetch(`${API_BASE}/generate/custom/${taskId}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${localStorage.getItem('soundink_access_token')}`
            },
            body: JSON.stringify({ prompt: prompt })
        });

        if (!response.ok) {
            const errData = await response.json().catch(() => ({}));
            throw new Error(errData.detail || `HTTP ${response.status}`);
        }

        const data = await response.json();
        const htmlContent = window.marked ? marked.parse(data.content || '') : (data.content || '');

        if (resultDiv) {
            resultDiv.innerHTML = `
                <div class="action-card expanded">
                    <div class="action-card-header">
                        <span class="action-card-title">Custom Generation</span>
                    </div>
                    <div class="action-card-body">
                        <div class="action-card-actions">
                            <button class="action-card-btn" onclick="copyCustomResult(this)" title="Copy">
                                <span class="material-symbols-outlined">content_copy</span> Copy
                            </button>
                        </div>
                        <div class="action-card-content" data-raw="${encodeURIComponent(data.content || '')}">${htmlContent}</div>
                    </div>
                </div>
            `;
        }
    } catch (err) {
        if (resultDiv) {
            resultDiv.innerHTML = `
                <div class="action-card-error">
                    <strong>Error:</strong> ${err.message || 'Generation failed.'}
                </div>
            `;
        }
    } finally {
        // Reset button state
        if (button) {
            button.textContent = originalText;
            button.disabled = false;
        }
    }
}

function copyCustomResult(button) {
    const contentDiv = button.closest('.action-card').querySelector('.action-card-content');
    if (!contentDiv) return;
    const raw = decodeURIComponent(contentDiv.dataset.raw || '');
    copyToClipboard(raw, button);
}

// ========================================
// Copy & Download
// ========================================
async function copyToClipboard(text, button) {
    try {
        await navigator.clipboard.writeText(text);
        const originalHTML = button.innerHTML;
        button.innerHTML = '<span class="material-symbols-outlined">check</span>';
        button.disabled = true;
        setTimeout(() => {
            button.innerHTML = originalHTML;
            button.disabled = false;
        }, 2000);
    } catch (error) {
        // console.error('Failed to copy:', error);
    }
}

function downloadText(text, filename) {
    const blob = new Blob([text], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}

// ========================================
// Action Card Helpers (global scope for inline onclick)
// ========================================
function toggleActionCard(actionType) {
    const card = document.getElementById(`action-card-${actionType}`);
    if (card) {
        card.classList.toggle('expanded');
    }
}

function copyActionCard(button, actionType) {
    const card = document.getElementById(`action-card-${actionType}`);
    if (!card) return;
    const raw = decodeURIComponent(card.querySelector('.action-card-content')?.dataset.raw || '');
    copyToClipboard(raw, button);
}

function downloadActionCardTxt(actionType) {
    const card = document.getElementById(`action-card-${actionType}`);
    if (!card) return;
    const raw = decodeURIComponent(card.querySelector('.action-card-content')?.dataset.raw || '');
    const labels = { summary: 'Meeting_Summary', proposal: 'Proposal', brief: 'Project_Brief' };
    const filename = `${currentSourceName}_${labels[actionType] || actionType}.txt`;
    downloadText(raw, filename);
}

function downloadActionCardPdf(actionType) {
    const card = document.getElementById(`action-card-${actionType}`);
    if (!card) return;
    const raw = decodeURIComponent(card.querySelector('.action-card-content')?.dataset.raw || '');
    const labels = { summary: 'Meeting Summary', proposal: 'Proposal', brief: 'Project Brief' };
    const title = labels[actionType] || actionType;

    // Use jsPDF if available, otherwise fall back to print
    if (window.jspdf) {
        const { jsPDF } = window.jspdf;
        const doc = new jsPDF();
        const pageWidth = doc.internal.pageSize.getWidth();
        const pageHeight = doc.internal.pageSize.getHeight();
        const margin = 20;
        const maxWidth = pageWidth - margin * 2;
        let y = margin;

        doc.setFontSize(14);
        doc.setFont('helvetica', 'bold');
        doc.text(title, margin, y);
        y += 10;

        doc.setFontSize(10);
        doc.setFont('helvetica', 'normal');
        const lines = doc.splitTextToSize(raw, maxWidth);
        for (const line of lines) {
            if (y > pageHeight - margin) {
                doc.addPage();
                y = margin;
            }
            doc.text(line, margin, y);
            y += 6;
        }
        doc.save(`${currentSourceName}_${title.replace(/\s+/g, '_')}.pdf`);
    } else {
        const printWin = window.open('', '_blank');
        if (!printWin) return;
        printWin.document.write(`<html><head><title>${title}</title><style>body{font-family:Inter,sans-serif;padding:2rem;max-width:800px;margin:0 auto;white-space:pre-wrap;}</style></head><body>${raw}</body></html>`);
        printWin.document.close();
        printWin.print();
    }
}

// ========================================
// Polling
// ========================================
async function pollStatus(taskId) {
    try {
        const response = await fetch(`${API_BASE}/status/${taskId}`, {
            headers: {
                'Authorization': `Bearer ${localStorage.getItem('soundink_access_token')}`
            }
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();

        // Update processing screen if visible
        updateProcessingScreen(data);

        if (data.status === 'completed') {
            stopPolling();
            completeStatusStep('save');
            setStatusStep('done');
            // Persist task ID for card button clicks before async operations
            storedTaskId = currentTaskId;
            // Switch to editor screen first, then populate results
            switchScreen('editor');
            setTimeout(() => {
                showResults(data.transcript, data.summary, data.output_folder,
                    data.source_name || currentSourceName);
                // Populate source URL AFTER screen switch ensures DOM is ready
                function populateSource() {
                    // console.log('currentSourceUrl:', currentSourceUrl);
                    const sourceEl = document.getElementById('stat-source');
                    if (sourceEl) {
                        const url = currentSourceUrl || '--';
                        sourceEl.textContent = url;
                        sourceEl.href = url.startsWith('http') ? url : '#';
                    }
                    const groqEl = document.getElementById('stat-groq');
                    if (groqEl) groqEl.textContent = data.groq_tokens || '--';
                    const ollamaEl = document.getElementById('stat-ollama');
                    if (ollamaEl) ollamaEl.textContent = data.ollama_tokens || '--';
                }
                setTimeout(populateSource, 600);
                setTimeout(populateSource, 1200);
                // Clear currentTaskId AFTER showResults has used it
                currentTaskId = null;
            }, 300);
        } else if (data.status === 'failed') {
            currentTaskId = null;
            storedTaskId = null;
            stopPolling();
            showErrorModal(data.error || 'Transcription failed');
        } else if (data.status === 'processing') {
            if (data.step === 'transcribing') {
                completeStatusStep('upload');
                setStatusStep('transcribe');
                updateStatusSubtitle('Transcribing...');
            } else if (data.step === 'summarising') {
                completeStatusStep('transcribe');
                setStatusStep('summarise');
                updateStatusSubtitle('Summarising...');
            } else if (data.step === 'saving') {
                completeStatusStep('summarise');
                setStatusStep('save');
                updateStatusSubtitle('Saving...');
            }
        }
    } catch (error) {
        // console.error('Poll error:', error);
        stopPolling();
        showError(`Failed to get status: ${error.message}`);
    }
}

function updateStatusSubtitle(text) {
    const subtitle = document.getElementById('status-subtitle');
    if (subtitle) subtitle.textContent = text;
}

function updateProcessingScreen(data) {
    // Update progress
    const percentEl = document.getElementById('processing-percent');
    const progressBar = document.getElementById('processing-progress-bar');
    if (percentEl && data.progress !== undefined) {
        percentEl.textContent = `${Math.round(data.progress)}%`;
        progressBar.style.width = `${data.progress}%`;
    }

    // Update speed
    const speedEl = document.getElementById('processing-speed');
    if (speedEl && data.speed) {
        speedEl.textContent = `${data.speed}x`;
    }

    // Update ETA
    const etaEl = document.getElementById('stat-eta');
    if (etaEl && data.eta) {
        etaEl.innerHTML = `${data.eta} <span>min</span>`;
    }

    // Update live transcript
    if (data.transcript) {
        const liveText = document.getElementById('live-ai-text');
        if (liveText) {
            // Show last 100 chars as live preview
            const preview = data.transcript.slice(-150) + '...';
            liveText.textContent = preview;
        }
    }
}

function startPolling(taskId) {
    currentTaskId = taskId;
    stopPolling();
    pollTimer = setInterval(() => pollStatus(taskId), POLL_INTERVAL);
}

function stopPolling() {
    if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
    }
}

// ========================================
// Upload Handlers
// ========================================
async function submitFile(file, sourceName) {
    if (!localStorage.getItem('soundink_access_token')) {
        openAuthModal('signin');
        return;
    }
    try {
        hideAllSections();
        resetStatusSteps();
        const statSec = document.getElementById('status-section');
        if (statSec) statSec.classList.remove('hidden');
        updateStatusSubtitle('Uploading...');
        const progFill = document.getElementById('progress-fill');
        if (progFill) progFill.style.width = '15%';
        setButtonLoading(document.getElementById('file-submit'), true);
        activeSubmitButton = document.getElementById('file-submit');
        setStatusStep('upload');

        const formData = new FormData();
        formData.append('file', file);
        if (sourceName) formData.append('source_name', sourceName);

        // Update processing screen filename
        document.getElementById('processing-filename').textContent = file.name;

        // Switch to processing screen
        switchScreen('processing');

        const response = await fetch(`${API_BASE}/transcribe/file`, {
            method: 'POST',
            headers: {
                'Authorization': `Bearer ${localStorage.getItem('soundink_access_token')}`
            },
            body: formData
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
            throw new Error(error.detail || `HTTP ${response.status}`);
        }

        const data = await response.json();
        currentSourceName = sourceName || file.name.replace(/\.[^/.]+$/, '');
        const fileInput = document.getElementById('file-input');
        currentSourceUrl = fileInput && fileInput.files[0] ? fileInput.files[0].name : '';

        completeStatusStep('upload');
        setStatusStep('transcribe');
        updateStatusSubtitle('Transcribing...');

        startPolling(data.task_id);
    } catch (error) {
        // console.error('Submit file error:', error);
        showError(`Failed to upload file: ${error.message}`);
    }
}

async function submitUrl(url, sourceName) {
    if (!localStorage.getItem('soundink_access_token')) {
        openAuthModal('signin');
        return;
    }
    try {
        hideAllSections();
        resetStatusSteps();
        const statSec = document.getElementById('status-section');
        if (statSec) statSec.classList.remove('hidden');
        updateStatusSubtitle('Starting transcription...');
        const progFill = document.getElementById('progress-fill');
        if (progFill) progFill.style.width = '15%';
        setButtonLoading(document.getElementById('url-submit'), true);
        activeSubmitButton = document.getElementById('url-submit');
        setStatusStep('upload');

        // Update processing screen filename
        document.getElementById('processing-filename').textContent = url.length > 50 ? url.slice(0, 50) + '...' : url;

        // Switch to processing screen
        switchScreen('processing');

        const response = await fetch(`${API_BASE}/transcribe/url`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${localStorage.getItem('soundink_access_token')}`
            },
            body: JSON.stringify({ video_url: url, source_name: sourceName || undefined })
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
            throw new Error(error.detail || `HTTP ${response.status}`);
        }

        const data = await response.json();
        currentSourceName = sourceName || '';
        currentSourceUrl = url;

        completeStatusStep('upload');
        setStatusStep('transcribe');
        updateStatusSubtitle('Downloading & transcribing...');

        startPolling(data.task_id);
    } catch (error) {
        // console.error('Submit URL error:', error);
        showError(`Failed to start transcription: ${error.message}`);
    }
}

// ========================================
// Process Handler
// ========================================
async function processTranscript(transcript, action, language = null) {
    try {
        document.getElementById('process-status')?.classList.remove('hidden');
        document.getElementById('process-result-group')?.classList.add('hidden');

        const body = { transcript, action };
        if (language) body.language = language;

        const response = await fetch(`${API_BASE}/transcribe/process`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${localStorage.getItem('soundink_access_token')}`
            },
            body: JSON.stringify(body)
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
            throw new Error(error.detail || `HTTP ${response.status}`);
        }

        const data = await response.json();

        document.getElementById('process-status')?.classList.add('hidden');
        document.getElementById('process-result-group')?.classList.remove('hidden');
        const processResultEl = document.getElementById('process-result');
        if (processResultEl) processResultEl.value = data.result;
    } catch (error) {
        document.getElementById('process-status')?.classList.add('hidden');
        showError(`Failed to process transcript: ${error.message}`);
    }
}

// ========================================
// Dashboard
// ========================================
async function loadDashboardData() {
    return; // Dashboard is a separate page (dashboard.html) — not part of this screen
    try {
        // Load stats
        const statsResponse = await fetch(`${API_BASE}/api/dashboard-stats`);
        if (statsResponse.ok) {
            const stats = await statsResponse.json();
            updateDashboardStats(stats);
        }
    } catch (error) {
        // console.error('Dashboard load error:', error);
    }
}

function updateDashboardStats(stats) {
    if (stats.pending !== undefined) {
        const el = document.getElementById('stat-pending');
        if (el) el.textContent = stats.pending;
    }
    if (stats.processing !== undefined || stats.active !== undefined) {
        const el = document.getElementById('stat-processing');
        if (el) el.textContent = stats.processing || stats.active || 0;
    }
    if (stats.completed !== undefined || stats.done !== undefined) {
        const el = document.getElementById('stat-completed');
        if (el) el.textContent = stats.completed || stats.done || 0;
    }
    if (stats.failed !== undefined || stats.error !== undefined) {
        const el = document.getElementById('stat-failed');
        if (el) el.textContent = stats.failed || stats.error || 0;
    }
}

// ========================================
// Event Listeners
// ========================================
document.addEventListener('DOMContentLoaded', () => {
    // console.log('SoundInk app initialized');

    // Screen navigation
    document.querySelectorAll('[data-screen]').forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            const screen = e.currentTarget.dataset.screen;
            if (screen) switchScreen(screen);
        });
    });

    // Tab switching
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });

    // Source toggle
    document.querySelectorAll('.toggle-btn').forEach(btn => {
        btn.addEventListener('click', () => switchSource(btn.dataset.source));
    });

    // File input change
    const fileInput = document.getElementById('file-input');
    const fileName = document.getElementById('file-name');
    const fileSourceName = document.getElementById('file-source-name');

    if (fileInput) {
        fileInput.addEventListener('change', () => {
            const file = fileInput.files[0];
            if (file && fileName) {
                let sizeText;
                if (file.size < 1024 * 1024) {
                    sizeText = `${(file.size / 1024).toFixed(1)} KB`;
                } else {
                    sizeText = `${(file.size / (1024 * 1024)).toFixed(1)} MB`;
                }
                fileName.textContent = `${file.name} (${sizeText})`;
                fileName.classList.add('has-file');
                if (fileSourceName && !fileSourceName.value) {
                    fileSourceName.placeholder = file.name.replace(/\.[^/.]+$/, '');
                }
            }
        });
    }

    // File form submit
    const fileForm = document.getElementById('file-form');
    if (fileForm) {
        fileForm.addEventListener('submit', (e) => {
            e.preventDefault();
            const file = fileInput?.files[0];
            if (!file) {
                showError('Please select a file');
                return;
            }
            const sourceName = fileSourceName?.value.trim() || null;
            submitFile(file, sourceName);
        });
    }

    // URL form submit
    const urlForm = document.getElementById('url-form');
    const videoUrl = document.getElementById('video-url');
    const urlSourceName = document.getElementById('url-source-name');

    if (urlForm) {
        urlForm.addEventListener('submit', (e) => {
            e.preventDefault();
            const url = videoUrl?.value.trim();
            if (!url) {
                showError('Please enter a video URL');
                return;
            }
            const sourceName = urlSourceName?.value.trim() || null;
            submitUrl(url, sourceName);
        });
    }

    // Copy buttons
    const copyTranscript = document.getElementById('copy-transcript');
    const copySummary = document.getElementById('copy-summary');
    if (copyTranscript) {
        copyTranscript.addEventListener('click', () => {
            copyToClipboard(document.getElementById('transcript-container')?.innerText || '', copyTranscript);
        });
    }
    if (copySummary) {
        copySummary.addEventListener('click', () => {
            copyToClipboard(document.getElementById('summary-result')?.textContent || '', copySummary);
        });
    }

    // Download buttons
    const downloadTranscript = document.getElementById('download-transcript');
    const downloadSummary = document.getElementById('download-summary');
    if (downloadTranscript) {
        downloadTranscript.addEventListener('click', () => {
            const filename = `${currentSourceName}_transcript.txt`;
            downloadText(document.getElementById('transcript-container')?.innerText || '', filename);
        });
    }
    if (downloadSummary) {
        downloadSummary.addEventListener('click', () => {
            const filename = `${currentSourceName}_summary.txt`;
            downloadText(document.getElementById('summary-result')?.textContent || '', filename);
        });
    }

    // Action buttons (Process tab)
    const actionBtns = document.querySelectorAll('[data-action]');
    const languageInput = document.getElementById('language-input');
    const targetLanguage = document.getElementById('target-language');

    actionBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            const transcript = document.getElementById('process-transcript')?.value.trim();
            if (!transcript) {
                showError('Please paste a transcript first');
                return;
            }
            const action = btn.dataset.action;
            languageInput?.classList.toggle('hidden', action !== 'translate');
            if (action !== 'translate') {
                processTranscript(transcript, action);
            }
        });
    });

    // Translate with language
    if (targetLanguage && languageInput) {
        languageInput.querySelector('input')?.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                const transcript = document.getElementById('process-transcript')?.value.trim();
                const language = targetLanguage.value.trim();
                if (transcript && language) {
                    processTranscript(transcript, 'translate', language);
                }
            }
        });
    }

    // Copy process result
    const copyProcessResult = document.getElementById('copy-process-result');
    if (copyProcessResult) {
        copyProcessResult.addEventListener('click', () => {
            copyToClipboard(document.getElementById('process-result')?.value || '', copyProcessResult);
        });
    }

    // Cancel process button
    const cancelBtn = document.getElementById('btn-cancel-process');
    if (cancelBtn) {
        cancelBtn.addEventListener('click', () => {
            stopPolling();
            currentTaskId = null;
            storedTaskId = null;
            switchScreen('workspace');
        });
    }

    // Pause stream button
    const pauseBtn = document.getElementById('btn-pause-stream');
    if (pauseBtn) {
        pauseBtn.addEventListener('click', () => {
            if (pollTimer) {
                stopPolling();
                pauseBtn.textContent = 'Resume Stream';
            } else if (currentTaskId) {
                startPolling(currentTaskId);
                pauseBtn.textContent = 'Pause Stream';
            }
        });
    }

    // New Upload buttons
    const newUploadBtn = document.getElementById('btn-new-upload');
    const newUploadDashboardBtn = document.getElementById('btn-new-upload-dashboard');
    const btnTranscribeAnother = document.getElementById('btn-transcribe-another');
    if (newUploadBtn) {
        newUploadBtn.addEventListener('click', () => switchScreen('workspace'));
    }
    if (newUploadDashboardBtn) {
        newUploadDashboardBtn.addEventListener('click', () => switchScreen('workspace'));
    }
    if (btnTranscribeAnother) {
        btnTranscribeAnother.addEventListener('click', () => switchScreen('workspace'));
    }

    // ========================================
    // Error Modal
    // ========================================
    const errorDismissBtn = document.getElementById('error-modal-dismiss');
    const errorRetryBtn = document.getElementById('error-modal-retry');
    if (errorDismissBtn) {
        errorDismissBtn.addEventListener('click', () => {
            hideErrorModal();
            resetAllButtonStates();
            switchScreen('workspace');
        });
    }
    if (errorRetryBtn) {
        errorRetryBtn.addEventListener('click', resetToUpload);
    }
    // Close on overlay click (outside modal)
    const errorOverlay = document.getElementById('error-modal-overlay');
    if (errorOverlay) {
        errorOverlay.addEventListener('click', (e) => {
            if (e.target === errorOverlay) {
                hideErrorModal();
                resetAllButtonStates();
                switchScreen('workspace');
            }
        });
    }
    // ========================================
    // Action Generation
    // ========================================
    async function generateAction(actionType) {
        const buttons = document.querySelectorAll('.action-gen-btn');
        const cardId = `action-card-${actionType}`;

        // If card already exists and is expanded, collapse it (toggle)
        const existingCard = document.getElementById(cardId);
        if (existingCard) {
            existingCard.classList.toggle('expanded');
            return;
        }

        // Disable all action buttons while generating
        buttons.forEach(btn => {
            const btnText = btn.querySelector('.btn-text');
            const spinner = btn.querySelector('.spinner');
            btn.disabled = true;
            if (btnText) btnText.classList.add('hidden');
            if (spinner) spinner.classList.remove('hidden');
        });

        // Create placeholder card in loading state
        const cardsContainer = document.getElementById('action-cards-container');
        if (!cardsContainer) return;

        const actionLabels = { summary: 'Meeting Summary', proposal: 'Proposal', brief: 'Project Brief' };
        const card = document.createElement('div');
        card.className = 'action-card expanded';
        card.id = cardId;
        card.innerHTML = `
            <div class="action-card-header" onclick="toggleActionCard('${actionType}')">
                <span class="action-card-title">${actionLabels[actionType] || actionType}</span>
                <div class="action-card-toggle">
                    <span class="material-symbols-outlined">expand_more</span>
                </div>
            </div>
            <div class="action-card-body">
                <div class="action-card-loading">
                    <div class="spinner"></div>
                    <span>Generating ${actionLabels[actionType]}...</span>
                </div>
            </div>
        `;
        cardsContainer.prepend(card);

        try {
            const response = await fetch(`${API_BASE}/generate/${currentTaskId || ''}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: actionType, transcript: storedTranscript })
            });

            if (!response.ok) {
                const errData = await response.json().catch(() => ({}));
                throw new Error(errData.error || `HTTP ${response.status}`);
            }

            const data = await response.json();
            const htmlContent = window.marked ? marked.parse(data.result || '') : (data.result || '');

            // Update card body with result
            const body = card.querySelector('.action-card-body');
            body.innerHTML = `
                <div class="action-card-actions">
                    <button class="action-card-btn" onclick="copyActionCard(this, '${actionType}')" title="Copy">
                        <span class="material-symbols-outlined">content_copy</span> Copy
                    </button>
                    <button class="action-card-btn" onclick="downloadActionCardTxt('${actionType}')" title="Download TXT">
                        <span class="material-symbols-outlined">download</span> TXT
                    </button>
                    <button class="action-card-btn" onclick="downloadActionCardPdf('${actionType}')" title="Download PDF">
                        <span class="material-symbols-outlined">picture_as_pdf</span> PDF
                    </button>
                </div>
                <div class="action-card-content" data-raw="${encodeURIComponent(data.result || '')}">${htmlContent}</div>
            `;
        } catch (err) {
            // Show error inside card, keep card visible
            const body = card.querySelector('.action-card-body');
            if (body) {
                body.innerHTML = `
                    <div class="action-card-error">
                        <strong>Error:</strong> ${err.message || 'Generation failed. Please try again.'}
                    </div>
                `;
            }
        } finally {
            // Re-enable all action buttons
            buttons.forEach(btn => {
                const btnText = btn.querySelector('.btn-text');
                const spinner = btn.querySelector('.spinner');
                btn.disabled = false;
                if (btnText) btnText.classList.remove('hidden');
                if (spinner) spinner.classList.add('hidden');
            });
        }
    }

    // ========================================
    // Custom Generation
    // ========================================
    const customGenerateBtn = document.querySelector('.synthesis-custom button');
    if (customGenerateBtn) {
        customGenerateBtn.addEventListener('click', handleCustomGeneration);
    }

    // ========================================
    // Visibility Change
    // ========================================
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && currentScreen === 'dashboard') {
            loadDashboardData();
        }
    });
});
