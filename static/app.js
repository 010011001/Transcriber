/**
 * EtherScript Transcription - Frontend Application
 * Handles transcription, processing, and dashboard with screen switching
 */

const API_BASE = window.location.origin;
const POLL_INTERVAL = 2000;
const DASHBOARD_REFRESH_INTERVAL = 5000;

// ========================================
// State
// ========================================
let currentTaskId = null;
let pollTimer = null;
let dashboardTimer = null;
let currentSourceName = '';
let currentSourceUrl = '';
let activeSubmitButton = null;
let currentScreen = 'workspace';

// ========================================
// Screen Switching
// ========================================
function switchScreen(screenName) {
    // Hide all screens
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
    currentSourceName = '';
    currentSourceUrl = '';
}

function cleanTranscript(text) {
    if (!text) return '';
    // Remove speaker labels like "Speaker 1", "Speaker 2"
    text = text.replace(/^Speaker\s+\d+\s*$/gm, '');
    // Remove timestamps like "00:00:00" or "00:01:30"
    text = text.replace(/^\d{2}:\d{2}(:\d{2})?\s*$/gm, '');
    // Remove lines with just dashes or empty lines
    text = text.replace(/^[-\s]*$/gm, '');
    // Collapse multiple blank lines into single line break
    text = text.replace(/\n{3,}/g, '\n\n');
    // Convert to paragraphs
    const paragraphs = text.split(/\n\n+/).filter(p => p.trim());
    return paragraphs.map(p => '<p>' + p.trim().replace(/\n/g, ' ') + '</p>').join('');
}

function formatTranscript(text) {
    if (!text) return '';
    // Use clean transcript format without speaker labels
    return cleanTranscript(text);
}

function showResults(transcript, summary, outputFolder, sourceName) {
    hideAllSections();
    resetAllButtonStates();
    const container = document.getElementById('transcript-container');
    if (container) container.innerHTML = formatTranscript(transcript);
    const sumRes = document.getElementById('summary-result');
    if (sumRes) sumRes.innerHTML = window.marked ? marked.parse(summary || '') : (summary || '');
    const editorTitle = document.getElementById('editor-title');
    if (editorTitle) editorTitle.textContent = sourceName || 'Transcription Recording';
    currentSourceName = sourceName || 'transcription';

    if (outputFolder) {
        const folderEl = document.getElementById('output-folder');
        if (folderEl) folderEl.textContent = `Saved to outputs/${outputFolder.split('/').pop()}/`;
    }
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
        console.error('Failed to copy:', error);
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
// Polling
// ========================================
async function pollStatus(taskId) {
    try {
        const response = await fetch(`${API_BASE}/status/${taskId}`);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();

        // Update processing screen if visible
        updateProcessingScreen(data);

        if (data.status === 'completed') {
            currentTaskId = null;
            stopPolling();
            completeStatusStep('save');
            setStatusStep('done');
            // Switch to editor screen first, then populate results
            switchScreen('editor');
            setTimeout(() => {
                showResults(data.transcript, data.summary, data.output_folder,
                    data.source_name || currentSourceName);
                // Populate source URL AFTER screen switch ensures DOM is ready
                function populateSource() {
                    console.log('currentSourceUrl:', currentSourceUrl);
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
            }, 300);
        } else if (data.status === 'failed') {
            currentTaskId = null;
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
        console.error('Poll error:', error);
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
        console.error('Submit file error:', error);
        showError(`Failed to upload file: ${error.message}`);
    }
}

async function submitUrl(url, sourceName) {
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
            headers: { 'Content-Type': 'application/json' },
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
        console.error('Submit URL error:', error);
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
            headers: { 'Content-Type': 'application/json' },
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
    try {
        // Load stats
        const statsResponse = await fetch(`${API_BASE}/api/dashboard-stats`);
        if (statsResponse.ok) {
            const stats = await statsResponse.json();
            updateDashboardStats(stats);
        }
    } catch (error) {
        console.error('Dashboard load error:', error);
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
    console.log('EtherScript app initialized');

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

    // Error modal buttons
    const errorDismissBtn = document.getElementById('error-modal-dismiss');
    const errorRetryBtn = document.getElementById('error-modal-retry');
    if (errorDismissBtn) {
        errorDismissBtn.addEventListener('click', () => {
            hideErrorModal();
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
                switchScreen('workspace');
            }
        });
    }
    // Visibility change - pause polling when tab hidden
    document.addEventListener('visibilitychange', () => {
        if (document.hidden && pollTimer) {
            stopPolling();
        } else if (!document.hidden && currentTaskId) {
            startPolling(currentTaskId);
        }
        if (!document.hidden && currentScreen === 'dashboard') {
            loadDashboardData();
        }
    });
});
