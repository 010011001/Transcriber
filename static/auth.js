/**
 * auth.js - Shared authentication helpers for SoundInk
 */
const AUTH_API_BASE = window.location.origin;

function getToken() {
    return localStorage.getItem('soundink_access_token');
}

function getUser() {
    const user = localStorage.getItem('soundink_user');
    if (!user) return null;
    try {
        return JSON.parse(user);
    } catch {
        return null;
    }
}

function saveSession(session) {
    // session should have { user, access_token, session (optional) }
    localStorage.setItem('soundink_access_token', session.access_token);
    localStorage.setItem('soundink_user', JSON.stringify(session.user));
}

function clearSession() {
    localStorage.removeItem('soundink_access_token');
    localStorage.removeItem('soundink_user');
}

function isLoggedIn() {
    return !!getToken();
}

async function logout() {
    const token = getToken();
    if (token) {
        try {
            await fetch(`${AUTH_API_BASE}/auth/logout`, {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json'
                }
            });
        } catch (e) {
            // Ignore network errors on logout
        }
    }
    clearSession();
    window.location.href = '/login.html';
}

function redirectIfNotLoggedIn() {
    if (!isLoggedIn()) {
        window.location.href = '/login.html';
    }
}

function redirectIfLoggedIn() {
    if (isLoggedIn()) {
        window.location.href = '/';
    }
}

// Update the nav user bar in index.html if present
function updateNavUserBar() {
    const bar = document.getElementById('nav-user-bar');
    if (!bar) return;

    if (isLoggedIn()) {
        const user = JSON.parse(localStorage.getItem('soundink_user') || '{}');
        const email = user.email || '';
        const name = user.full_name || email;
        const initials = name.split(' ').map(w => w[0]).join('').toUpperCase().slice(0, 2) || 'U';
        const avatarHtml = user.avatar_url
            ? `<img src="${user.avatar_url}" style="width:100%;height:100%;object-fit:cover;" />`
            : initials;

        bar.innerHTML = `
        <div class="nav-dropdown-wrapper" id="nav-dropdown-wrapper">
            <button class="nav-dropdown-trigger" id="nav-dropdown-trigger"
                onclick="toggleNavDropdown()" aria-haspopup="true" aria-expanded="false">
                <div class="nav-dropdown-avatar" id="nav-avatar">${avatarHtml}</div>
            </button>
            <div class="nav-dropdown-menu" id="nav-dropdown-menu" role="menu">
                <div class="nav-dropdown-header">
                    <div class="nav-dropdown-name">${name}</div>
                    <div class="nav-dropdown-email">${email}</div>
                </div>
                <div class="nav-dropdown-items">
                    <a href="/profile.html" class="nav-dropdown-item" role="menuitem">
                        <span class="material-symbols-outlined">manage_accounts</span>
                        Profile Settings
                    </a>
                    <a href="#" class="nav-dropdown-item" role="menuitem"
                        onclick="openTranscriptions();return false;">
                        <span class="material-symbols-outlined">history</span>
                        My Transcriptions
                    </a>
                    <div class="nav-dropdown-divider"></div>
                    <button class="nav-dropdown-item danger" role="menuitem"
                        onclick="handleModalLogout()">
                        <span class="material-symbols-outlined">logout</span>
                        Logout
                    </button>
                </div>
            </div>
        </div>
    `;
    } else {
        bar.innerHTML = `
            <a href="#" onclick="(typeof openAuthModal==='function'?openAuthModal('signin'):document.getElementById('auth-modal-overlay').style.display='flex');return false;" class="btn-nav-login" style="padding:0.5rem 1.25rem;font-family:'Inter',sans-serif;font-size:0.875rem;font-weight:600;color:white;background:var(--signature-gradient);border:none;border-radius:9999px;cursor:pointer;text-decoration:none;box-shadow:0 4px 12px rgba(57,60,157,0.3);">Login</a>
            <a href="#" onclick="(typeof openAuthModal==='function'?openAuthModal('signup'):document.getElementById('auth-modal-overlay').style.display='flex');return false;" class="btn-nav-register" style="padding:0.5rem 1.25rem;font-family:'Inter',sans-serif;font-size:0.875rem;font-weight:600;color:var(--primary);background:transparent;border:1.5px solid var(--primary);border-radius:9999px;cursor:pointer;text-decoration:none;transition:all 0.15s ease;">Sign up</a>
        `;
    }
}

// Auto-update nav user bar on pages that include it
document.addEventListener('DOMContentLoaded', updateNavUserBar);

// ========================================
// Auth Modal
// ========================================
function openAuthModal(defaultTab = 'signin') {
    const overlay = document.getElementById('auth-modal-overlay');
    if (overlay) {
        overlay.style.display = 'flex';
        switchAuthTab(defaultTab);
        clearAuthModalError();
    }
}

function closeAuthModal() {
    const overlay = document.getElementById('auth-modal-overlay');
    if (overlay) overlay.style.display = 'none';
    clearAuthModalError();
}

function switchAuthTab(tab) {
    const signinForm = document.getElementById('form-signin');
    const signupForm = document.getElementById('form-signup');
    const signinTab = document.getElementById('tab-signin');
    const signupTab = document.getElementById('tab-signup');
    const title = document.getElementById('auth-modal-title');
    const subtitle = document.getElementById('auth-modal-subtitle');

    if (tab === 'signin') {
        signinForm.style.display = 'block';
        signupForm.style.display = 'none';
        signinTab.style.background = 'var(--signature-gradient)';
        signinTab.style.color = 'white';
        signupTab.style.background = 'transparent';
        signupTab.style.color = 'var(--on-surface-variant)';
        title.textContent = 'Welcome back';
        subtitle.textContent = 'Sign in to your SoundInk account';
    } else {
        signinForm.style.display = 'none';
        signupForm.style.display = 'block';
        signupTab.style.background = 'var(--signature-gradient)';
        signupTab.style.color = 'white';
        signinTab.style.background = 'transparent';
        signinTab.style.color = 'var(--on-surface-variant)';
        title.textContent = 'Create your account';
        subtitle.textContent = 'Start transcribing with SoundInk';
    }
    clearAuthModalError();
}

function showAuthModalError(msg) {
    const el = document.getElementById('auth-modal-error');
    if (el) { el.textContent = msg; el.style.display = 'block'; }
}

function clearAuthModalError() {
    const el = document.getElementById('auth-modal-error');
    if (el) { el.textContent = ''; el.style.display = 'none'; }
}

async function handleModalLogin() {
    const email = document.getElementById('signin-email')?.value.trim();
    const password = document.getElementById('signin-password')?.value;
    const btn = document.getElementById('signin-btn');
    if (!email || !password) { showAuthModalError('Please enter email and password.'); return; }

    btn.disabled = true;
    btn.textContent = 'Signing in…';
    clearAuthModalError();

    try {
        const res = await fetch(`${AUTH_API_BASE}/auth/login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ email, password })
        });
        const data = await res.json();
        if (!res.ok) { showAuthModalError(data.detail || 'Invalid email or password.'); return; }

        localStorage.setItem('soundink_access_token', data.access_token);
        localStorage.setItem('soundink_user', JSON.stringify(data.user));
        console.log('[auth] user object:', JSON.stringify(data.user));
        closeAuthModal();
        onAuthSuccess(data.user);
    } catch (err) {
        showAuthModalError('Network error. Please try again.');
    } finally {
        btn.disabled = false;
        btn.textContent = 'Sign In';
    }
}

async function handleModalRegister() {
    const full_name = document.getElementById('signup-fullname')?.value.trim();
    const email = document.getElementById('signup-email')?.value.trim();
    const birthdate = document.getElementById('signup-birthdate')?.value;
    const gender = document.getElementById('signup-gender')?.value;
    const password = document.getElementById('signup-password')?.value;
    const confirm = document.getElementById('signup-confirm')?.value;
    const btn = document.getElementById('signup-btn');

    if (!full_name || !email || !birthdate || !gender || !password || !confirm) {
        showAuthModalError('Please fill in all fields.'); return;
    }
    if (password.length < 6) { showAuthModalError('Password must be at least 6 characters.'); return; }
    if (password !== confirm) { showAuthModalError('Passwords do not match.'); return; }

    btn.disabled = true;
    btn.textContent = 'Creating account…';
    clearAuthModalError();

    try {
        const res = await fetch(`${AUTH_API_BASE}/auth/register`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ full_name, email, birthdate, gender, password })
        });
        const data = await res.json();
        if (!res.ok) { showAuthModalError(data.detail || 'Registration failed. Please try again.'); return; }

        // Show verification message — do NOT save token or log user in
        const modalContent = document.querySelector('#auth-modal-overlay > div');
        if (modalContent) {
            modalContent.innerHTML = `
                <div style="text-align:center;padding:2rem;">
                    <div style="width:64px;height:64px;border-radius:50%;background:rgba(57,60,157,0.1);display:flex;align-items:center;justify-content:center;margin:0 auto 1.25rem;">
                        <span class="material-symbols-outlined" style="font-size:2rem;color:var(--primary);">mark_email_unread</span>
                    </div>
                    <h2 style="font-size:1.375rem;font-weight:700;color:var(--on-surface);margin-bottom:0.75rem;">Check your email</h2>
                    <p style="font-size:0.9rem;color:var(--on-surface-variant);line-height:1.6;margin-bottom:1.75rem;">
                        We sent a confirmation link to<br>
                        <strong style="color:var(--on-surface);">${data.user?.email || ''}</strong><br><br>
                        Click the link in the email to activate your account, then come back to log in.
                    </p>
                    <button onclick="closeAuthModal()" style="width:100%;padding:1rem;font-family:'Inter',sans-serif;font-size:0.95rem;font-weight:700;color:white;background:var(--signature-gradient);border:none;border-radius:var(--radius-md);cursor:pointer;">Got it</button>
                </div>
            `;
        }
    } catch (err) {
        showAuthModalError('Network error. Please try again.');
    } finally {
        btn.disabled = false;
        btn.textContent = 'Create Account';
    }
}

function handleModalLogout() {
    localStorage.removeItem('soundink_access_token');
    localStorage.removeItem('soundink_user');
    updateNavUserBar();
}

function onAuthSuccess(user) {
    updateNavUserBar();
}

// ========================================
// Nav Dropdown
// ========================================
function toggleNavDropdown() {
    const menu = document.getElementById('nav-dropdown-menu');
    const trigger = document.getElementById('nav-dropdown-trigger');
    if (!menu || !trigger) return;
    const isOpen = menu.style.display === 'block';
    if (isOpen) {
        menu.style.display = 'none';
        trigger.setAttribute('aria-expanded', 'false');
    } else {
        menu.style.display = 'block';
        trigger.setAttribute('aria-expanded', 'true');
    }
}

function closeNavDropdown() {
    const menu = document.getElementById('nav-dropdown-menu');
    const trigger = document.getElementById('nav-dropdown-trigger');
    if (menu) menu.style.display = 'none';
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
}

function openTranscriptions() {
    closeNavDropdown();
    window.location.href = '/profile.html';
}

// ========================================
// Click-outside listeners
// ========================================
// Close dropdown when clicking outside
document.addEventListener('click', (e) => {
    const wrapper = document.getElementById('nav-dropdown-wrapper');
    if (!wrapper) return;
    const menu = document.getElementById('nav-dropdown-menu');
    if (!menu || menu.style.display !== 'block') return;
    if (!wrapper.contains(e.target)) closeNavDropdown();
});

// Close auth modal when clicking overlay background
document.addEventListener('DOMContentLoaded', () => {
    const overlay = document.getElementById('auth-modal-overlay');
    if (overlay) {
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) closeAuthModal();
        });
    }
});
