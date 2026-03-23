/**
 * Audio/Video Transcriber Frontend Application
 * Handles transcription and processing with 2-tab interface
 */

const API_BASE = window.location.origin;
const POLL_INTERVAL = 1500;

// DOM Elements
const elements = {
    // Tabs
    tabBtns: document.querySelectorAll('.tab-btn'),
    tabContents: document.querySelectorAll('.tab-content'),

    // Source toggle
    toggleBtns: document.querySelectorAll('.toggle-btn'),
    fileSection: document.getElementById('file-section'),
    urlSection: document.getElementById('url-section'),

    // File form
    fileForm: document.getElementById('file-form'),
    fileInput: document.getElementById('file-input'),
    fileName: document.getElementById('file-name'),
    fileSourceName: document.getElementById('file-source-name'),
    fileSubmit: document.getElementById('file-submit'),

    // URL form
    urlForm: document.getElementById('url-form'),
    videoUrl: document.getElementById('video-url'),
    urlSourceName: document.getElementById('url-source-name'),
    urlSubmit: document.getElementById('url-submit'),

    // Status
    statusSection: document.getElementById('status-section'),
    statusDetail: document.getElementById('status-detail'),
    steps: {
        upload: document.getElementById('step-upload'),
        transcribe: document.getElementById('step-transcribe'),
        summarise: document.getElementById('step-summarise'),
        save: document.getElementById('step-save'),
        done: document.getElementById('step-done'),
    },

    // Results
    resultsSection: document.getElementById('results-section'),
    outputFolder: document.getElementById('output-folder'),
    transcriptResult: document.getElementById('transcript-result'),
    summaryResult: document.getElementById('summary-result'),
    copyTranscript: document.getElementById('copy-transcript'),
    copySummary: document.getElementById('copy-summary'),
    downloadTranscript: document.getElementById('download-transcript'),
    downloadSummary: document.getElementById('download-summary'),

    // Error
    errorSection: document.getElementById('error-section'),
    errorMessage: document.getElementById('error-message'),

    // Process tab
    processTranscript: document.getElementById('process-transcript'),
    actionBtns: document.querySelectorAll('.action-btn'),
    languageInput: document.getElementById('language-input'),
    targetLanguage: document.getElementById('target-language'),
    processStatus: document.getElementById('process-status'),
    processResultGroup: document.getElementById('process-result-group'),
    processResult: document.getElementById('process-result'),
    copyProcessResult: document.getElementById('copy-process-result'),

    // Loading overlay
    loadingOverlay: document.getElementById('loading-overlay'),
    loadingText: document.getElementById('loading-text'),
};

// State
let currentTaskId = null;
let pollTimer = null;
let currentSourceName = '';
let activeSubmitButton = null; // Track which button is active

/**
 * Tab switching
 */
function switchTab(tabName) {
    elements.tabBtns.forEach(btn => {
        btn.classList.toggle('active', btn.dataset.tab === tabName);
    });
    elements.tabContents.forEach(content => {
        content.classList.toggle('active', content.id === `${tabName}-tab`);
    });
}

/**
 * Source type switching
 */
function switchSource(source) {
    elements.toggleBtns.forEach(btn => {
        btn.classList.toggle('active', btn.dataset.source === source);
    });
    elements.fileSection.classList.toggle('hidden', source !== 'file');
    elements.urlSection.classList.toggle('hidden', source !== 'url');
}

/**
 * Show/hide loading overlay
 */
function setLoading(isLoading, text = 'Processing...') {
    if (isLoading) {
        elements.loadingOverlay.classList.remove('hidden');
        elements.loadingText.textContent = text;
    } else {
        elements.loadingOverlay.classList.add('hidden');
    }
}

/**
 * Set button loading state
 */
function setButtonLoading(button, isLoading) {
    if (!button) return;

    const btnText = button.querySelector('.btn-text');
    const spinner = button.querySelector('.spinner');

    if (isLoading) {
        button.disabled = true;
        button.classList.add('loading');
        if (btnText) btnText.classList.add('hidden');
        if (spinner) spinner.classList.remove('hidden');
    } else {
        button.disabled = false;
        button.classList.remove('loading');
        if (btnText) btnText.classList.remove('hidden');
        if (spinner) spinner.classList.add('hidden');
    }
}

/**
 * Reset ALL button loading states
 */
function resetAllButtonStates() {
    setButtonLoading(elements.fileSubmit, false);
    setButtonLoading(elements.urlSubmit, false);
    activeSubmitButton = null;
}

/**
 * Reset status steps
 */
function resetStatusSteps() {
    Object.values(elements.steps).forEach(step => {
        step.classList.remove('active', 'completed');
    });
}

/**
 * Set active status step
 */
function setStatusStep(stepName) {
    resetStatusSteps();
    const step = elements.steps[stepName];
    if (step) {
        step.classList.add('active');
    }
}

/**
 * Complete a status step
 */
function completeStatusStep(stepName) {
    const step = elements.steps[stepName];
    if (step) {
        step.classList.remove('active');
        step.classList.add('completed');
    }
}

/**
 * Hide all result sections
 */
function hideAllSections() {
    elements.statusSection.classList.add('hidden');
    elements.resultsSection.classList.add('hidden');
    elements.errorSection.classList.add('hidden');
}

/**
 * Show error message
 */
function showError(message) {
    hideAllSections();
    resetAllButtonStates();
    setLoading(false);
    elements.errorSection.classList.remove('hidden');
    elements.errorMessage.textContent = message;
}

/**
 * Show transcript result
 */
function showResults(transcript, summary, outputFolder, sourceName) {
    hideAllSections();
    resetAllButtonStates();
    setLoading(false);
    elements.resultsSection.classList.remove('hidden');
    elements.transcriptResult.textContent = transcript;
    elements.summaryResult.textContent = summary;

    currentSourceName = sourceName || 'transcription';

    if (outputFolder) {
        elements.outputFolder.classList.remove('hidden');
        elements.outputFolder.textContent = `Saved to outputs/${outputFolder.split('/').pop()}/`;
    } else {
        elements.outputFolder.classList.add('hidden');
    }
}

/**
 * Copy text to clipboard
 */
async function copyToClipboard(text, button) {
    try {
        await navigator.clipboard.writeText(text);
        const originalHTML = button.innerHTML;
        button.innerHTML = '<span class="btn-icon">✓</span> Copied';
        button.disabled = true;
        setTimeout(() => {
            button.innerHTML = originalHTML;
            button.disabled = false;
        }, 2000);
    } catch (error) {
        console.error('Failed to copy:', error);
    }
}

/**
 * Download text as file
 */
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

/**
 * Poll for task status
 */
async function pollStatus(taskId) {
    try {
        const response = await fetch(`${API_BASE}/status/${taskId}`);

        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }

        const data = await response.json();
        console.log('Poll status:', data.status);

        if (data.status === 'completed') {
            console.log('Task completed, resetting states...');
            currentTaskId = null;
            stopPolling();
            completeStatusStep('save');
            setStatusStep('done');
            showResults(data.transcript, data.summary, data.output_folder, currentSourceName);
        } else if (data.status === 'failed') {
            console.log('Task failed');
            currentTaskId = null;
            stopPolling();
            showError(data.error || 'Transcription failed');
        } else if (data.status === 'processing') {
            if (data.step === 'summarising') {
                completeStatusStep('transcribe');
                setStatusStep('summarise');
                setLoading(true, 'Summarising...');
            } else if (data.step === 'saving') {
                completeStatusStep('summarise');
                setStatusStep('save');
                setLoading(true, 'Saving...');
            }
        } else if (data.status === 'pending') {
            // Task is pending, continue polling
        }

    } catch (error) {
        console.error('Poll error:', error);
        stopPolling();
        showError(`Failed to get status: ${error.message}`);
    }
}

/**
 * Start polling for task status
 */
function startPolling(taskId) {
    currentTaskId = taskId;
    stopPolling();
    console.log('Starting polling for task:', taskId);
    pollTimer = setInterval(() => pollStatus(taskId), POLL_INTERVAL);
}

/**
 * Stop polling
 */
function stopPolling() {
    if (pollTimer) {
        console.log('Stopping polling');
        clearInterval(pollTimer);
        pollTimer = null;
    }
}

/**
 * Submit file for transcription
 */
async function submitFile(file, sourceName) {
    try {
        setLoading(true, 'Uploading...');
        setButtonLoading(elements.fileSubmit, true);
        activeSubmitButton = elements.fileSubmit;
        setStatusStep('upload');

        const formData = new FormData();
        formData.append('file', file);
        if (sourceName) {
            formData.append('source_name', sourceName);
        }

        const response = await fetch(`${API_BASE}/transcribe/file`, {
            method: 'POST',
            body: formData,
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
            throw new Error(error.detail || `HTTP ${response.status}`);
        }

        const data = await response.json();
        console.log('File upload response:', data);
        currentSourceName = sourceName || file.name.replace(/\.[^/.]+$/, '');

        completeStatusStep('upload');
        setStatusStep('transcribe');
        setLoading(true, 'Transcribing...');

        // Start polling
        startPolling(data.task_id);

    } catch (error) {
        console.error('Submit file error:', error);
        setLoading(false);
        resetAllButtonStates();
        showError(`Failed to upload file: ${error.message}`);
    }
}

/**
 * Submit URL for transcription
 */
async function submitUrl(url, sourceName) {
    try {
        setLoading(true, 'Starting transcription...');
        setButtonLoading(elements.urlSubmit, true);
        activeSubmitButton = elements.urlSubmit;
        setStatusStep('upload');

        const response = await fetch(`${API_BASE}/transcribe/url`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ video_url: url, source_name: sourceName || undefined }),
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
            throw new Error(error.detail || `HTTP ${response.status}`);
        }

        const data = await response.json();
        console.log('URL upload response:', data);
        currentSourceName = sourceName || '';

        completeStatusStep('upload');
        setStatusStep('transcribe');
        setLoading(true, 'Downloading & transcribing...');

        // Start polling
        startPolling(data.task_id);

    } catch (error) {
        console.error('Submit URL error:', error);
        setLoading(false);
        resetAllButtonStates();
        showError(`Failed to start transcription: ${error.message}`);
    }
}

/**
 * Process transcript with action
 */
async function processTranscript(transcript, action, language = null) {
    try {
        elements.processStatus.classList.remove('hidden');
        elements.processResultGroup.classList.add('hidden');

        const body = { transcript, action };
        if (language) {
            body.language = language;
        }

        const response = await fetch(`${API_BASE}/transcribe/process`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
            throw new Error(error.detail || `HTTP ${response.status}`);
        }

        const data = await response.json();

        elements.processStatus.classList.add('hidden');
        elements.processResultGroup.classList.remove('hidden');
        elements.processResult.value = data.result;

    } catch (error) {
        elements.processStatus.classList.add('hidden');
        showError(`Failed to process transcript: ${error.message}`);
    }
}

// Event Listeners
document.addEventListener('DOMContentLoaded', () => {
    console.log('App initialized');

    // Tab switching
    elements.tabBtns.forEach(btn => {
        btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });

    // Source toggle
    elements.toggleBtns.forEach(btn => {
        btn.addEventListener('click', () => switchSource(btn.dataset.source));
    });

    // File input change
    elements.fileInput.addEventListener('change', () => {
        const file = elements.fileInput.files[0];
        if (file) {
            let sizeText;
            if (file.size < 1024 * 1024) {
                sizeText = `${(file.size / 1024).toFixed(1)} KB`;
            } else {
                sizeText = `${(file.size / (1024 * 1024)).toFixed(1)} MB`;
            }
            elements.fileName.textContent = `${file.name} (${sizeText})`;
            elements.fileName.classList.add('has-file');
            // Auto-fill source name from filename
            if (!elements.fileSourceName.value) {
                elements.fileSourceName.placeholder = file.name.replace(/\.[^/.]+$/, '');
            }
        }
    });

    // File form submit
    elements.fileForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const file = elements.fileInput.files[0];
        if (!file) {
            showError('Please select a file');
            return;
        }
        const sourceName = elements.fileSourceName.value.trim() || null;
        submitFile(file, sourceName);
    });

    // URL form submit
    elements.urlForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const url = elements.videoUrl.value.trim();
        if (!url) {
            showError('Please enter a video URL');
            return;
        }
        const sourceName = elements.urlSourceName.value.trim() || null;
        submitUrl(url, sourceName);
    });

    // Copy buttons
    elements.copyTranscript.addEventListener('click', () => {
        copyToClipboard(elements.transcriptResult.textContent, elements.copyTranscript);
    });

    elements.copySummary.addEventListener('click', () => {
        copyToClipboard(elements.summaryResult.textContent, elements.copySummary);
    });

    // Download buttons
    elements.downloadTranscript.addEventListener('click', () => {
        const filename = `${currentSourceName}_transcript.txt`;
        downloadText(elements.transcriptResult.textContent, filename);
    });

    elements.downloadSummary.addEventListener('click', () => {
        const filename = `${currentSourceName}_summary.txt`;
        downloadText(elements.summaryResult.textContent, filename);
    });

    // Action buttons
    elements.actionBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            const transcript = elements.processTranscript.value.trim();
            if (!transcript) {
                showError('Please paste a transcript first');
                return;
            }

            const action = btn.dataset.action;

            // Show/hide language input for translate
            elements.languageInput.classList.toggle('hidden', action !== 'translate');

            if (action !== 'translate') {
                processTranscript(transcript, action);
            }
        });
    });

    // Translate button with language
    elements.languageInput.querySelector('input')?.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') {
            const transcript = elements.processTranscript.value.trim();
            const language = elements.targetLanguage.value.trim();
            if (!transcript) {
                showError('Please paste a transcript first');
                return;
            }
            if (!language) {
                showError('Please enter a target language');
                return;
            }
            processTranscript(transcript, 'translate', language);
        }
    });

    // Also allow clicking translate after entering language
    const translateBtn = document.querySelector('[data-action="translate"]');
    translateBtn?.addEventListener('click', () => {
        if (!elements.languageInput.classList.contains('hidden')) {
            const transcript = elements.processTranscript.value.trim();
            const language = elements.targetLanguage.value.trim();
            if (transcript && language) {
                processTranscript(transcript, 'translate', language);
            }
        }
    });

    // Copy process result
    elements.copyProcessResult.addEventListener('click', () => {
        copyToClipboard(elements.processResult.value, elements.copyProcessResult);
    });

    // Visibility change to pause/resume polling
    document.addEventListener('visibilitychange', () => {
        if (document.hidden && pollTimer) {
            stopPolling();
        } else if (!document.hidden && currentTaskId) {
            startPolling(currentTaskId);
        }
    });
});
