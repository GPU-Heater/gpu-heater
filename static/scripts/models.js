let pullAbortController = null;
let lastPullBytes = 0;
let lastPullTime = 0;
let currentSpeedText = "";
let isPullPaused = false;


let chatOptionsSaveQueue = Promise.resolve();

function readChatOptionsFromUI() {
    return {
        webSearch: !!document.getElementById('searchToggle')?.checked,
        archiveSearch: !!document.getElementById('archiveSearchToggle')?.checked,
        useKnowledgeBase: !!document.getElementById('kbToggle')?.checked,
        useNews: !!document.getElementById('newsToggle')?.checked,
        useContext: !!document.getElementById('useContextToggle')?.checked,
        autoLearn: !!document.getElementById('autoLearnToggle')?.checked,
        unlimitedToken: !!document.getElementById('unlimitedToggle')?.checked,
        bypassEnhancing: !!document.getElementById('bypassEnhanceToggle')?.checked,
    };
}

async function loadChatOptions() {
    try {
        const response = await fetch('/api/chat-options');
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const options = await response.json();
        const controls = {
            webSearch: 'searchToggle',
            archiveSearch: 'archiveSearchToggle',
            useKnowledgeBase: 'kbToggle',
            useNews: 'newsToggle',
            useContext: 'useContextToggle',
            autoLearn: 'autoLearnToggle',
            unlimitedToken: 'unlimitedToggle',
            bypassEnhancing: 'bypassEnhanceToggle',
        };
        Object.entries(controls).forEach(([key, id]) => {
            const control = document.getElementById(id);
            if (control) control.checked = options[key] === true;
        });
    } catch (error) {
        console.error('Could not load chat options:', error);
    }
}

function saveChatOptions() {
    const options = readChatOptionsFromUI();
    chatOptionsSaveQueue = chatOptionsSaveQueue
        .catch(() => {})
        .then(() => fetch('/api/chat-options', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(options),
            keepalive: true,
        }))
        .then(response => {
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
        })
        .catch(error => console.error('Could not save chat options:', error));
}


async function loadContextLimit() {
    const button = document.getElementById('contextLimitBtn');
    const input = document.getElementById('contextLengthInput');
    const model = document.getElementById('defaultModelSelect').value;
    button.style.display = 'none';
    input.removeAttribute('max');
    if (!model) return;
    try {
        const res = await fetch(`/api/models/context?model=${encodeURIComponent(model)}`);
        const data = await res.json();
        if (!data.success || document.getElementById('defaultModelSelect').value !== model) return;
        input.max = data.limit;
        button.dataset.limit = data.limit;
        button.textContent = `Max ${data.limit.toLocaleString(currentLang)}`;
        button.style.display = '';
    } catch (error) {
        console.error('Could not load context limit:', error);
    }
}

function applyContextLimit() {
    document.getElementById('contextLengthInput').value = document.getElementById('contextLimitBtn').dataset.limit;
}

function readContextLength() {
    const input = document.getElementById('contextLengthInput');
    const value = parseInt(input.value, 10) || 0;
    return input.max ? Math.min(value, Number(input.max)) : value;
}

async function fetchSettings() {
    const res = await fetch('/api/settings');
    const data = await res.json();
    document.getElementById('sysPromptInput').value = data.system_prompt || '';
    document.getElementById('personalContextInput').value = data.personal_context || '';
    document.getElementById('archiveReaderUrlInput').value = data.archive_reader_url || 'http://127.0.0.1:5000';
    document.getElementById('timeoutToggleInput').checked = data.timeout_enabled === 'true';
    document.getElementById('timeoutSecInput').value = data.timeout_sec || 300;
    document.getElementById('timeoutSecInput').disabled = data.timeout_enabled !== 'true';
    
    document.getElementById('unloadTimeoutInput').value = data.model_unload_timeout || 300;
    document.getElementById('contextLengthInput').value = Number(data.context_length) || '';
    document.getElementById('historyLimitToggle').checked = data.history_limit_enabled !== 'false';
    document.getElementById('historyLimitInput').value = data.history_limit || 10;
    document.getElementById('historyLimitInput').disabled = data.history_limit_enabled === 'false';
    
    const modelRes = await fetch('/api/models/list');
    const modelData = await modelRes.json();
    if(modelData.success) {
        ollamaModels = modelData.models; 
        
        const selects = ['defaultModelSelect'];
        selects.forEach(selId => {
            const sel = document.getElementById(selId);
            sel.innerHTML = '';
            ollamaModels.forEach(m => {
                const opt = document.createElement('option');
                opt.value = m.name; opt.textContent = m.name;
                sel.appendChild(opt);
            });
        });
        
        if (data.default_model) document.getElementById('defaultModelSelect').value = data.default_model;
        loadContextLimit();

        const listEl = document.getElementById('installedModelsList');
        if (listEl) {
            listEl.innerHTML = '';
            if(ollamaModels.length === 0) {
                listEl.innerHTML = `<div style="font-size:12px; color:var(--text-muted); text-align:center; padding:10px;">${t('no_installed_models')}</div>`;
            }
            ollamaModels.forEach(m => {
                listEl.innerHTML += `
                    <div style="display:flex; justify-content:space-between; align-items:center; background:var(--bg-panel); padding:8px 12px; border-radius:6px; border:1px solid var(--border);">
                        <div style="display:flex; flex-direction:column; gap:2px;">
                            <span style="font-size:13px; font-weight:600; color:var(--text-main);">${m.name}</span>
                            <span style="font-size:11px; color:var(--text-muted);"><i class="fas fa-hdd"></i> ${m.size_gb} GB</span>
                        </div>
                        <button onclick="deleteOllamaModel('${m.name}')" style="background:var(--bg-hover); border:none; color:var(--danger); cursor:pointer; width:30px; height:30px; border-radius:4px; transition:0.2s;" data-i18n-title="delete_btn" title="${t('delete_btn')}">
                            <i class="fas fa-trash-alt"></i>
                        </button>
                    </div>
                `;
            });
        }
    }
    
    await loadAvailableVoices(data.tts_voice);
    await loadCurrentProfilePasswordState();
}

async function loadAvailableVoices(selectedVoice) {
    const res = await fetch('/api/voices');
    const voices = await res.json();
    const select = document.getElementById('ttsVoiceInput');
    select.innerHTML = `<option value="">${t('select_voice')}</option>`;
    voices.forEach(v => {
        const opt = document.createElement('option');
        opt.value = v;
        opt.textContent = v;
        select.appendChild(opt);
    });
    if (selectedVoice && voices.includes(selectedVoice)) select.value = selectedVoice;
}

async function uploadVoiceFile(input) {
    const file = input.files[0];
    if(!file) return;
    const formData = new FormData();
    formData.append('voice_file', file);
    const res = await fetch('/api/voices', { method: 'POST', body: formData });
    const data = await res.json();
    if(data.success) {
        alert(t('voice_uploaded'));
        await loadAvailableVoices(data.filename);
    }
    input.value = '';
}

function openSettings() { document.getElementById('settingsModal').style.display = 'flex'; fetchSettings(); }
function closeSettings() { document.getElementById('settingsModal').style.display = 'none'; }

async function saveSettings() {
    const sys = document.getElementById('sysPromptInput').value;
    const ctx = document.getElementById('personalContextInput').value;
    const voice = document.getElementById('ttsVoiceInput').value;
    const t_en = document.getElementById('timeoutToggleInput').checked ? 'true' : 'false';
    const t_sec = document.getElementById('timeoutSecInput').value;

    const reqBody = { 
        system_prompt: sys, 
        personal_context: ctx, 
        tts_voice: voice,
        timeout_enabled: t_en,
        timeout_sec: t_sec,
        archive_reader_url: document.getElementById('archiveReaderUrlInput').value.trim(),
        default_model: document.getElementById('defaultModelSelect').value,
        model_unload_timeout: document.getElementById('unloadTimeoutInput').value || "300",
        context_length: readContextLength(),
        history_limit_enabled: document.getElementById('historyLimitToggle').checked ? 'true' : 'false',
        history_limit: document.getElementById('historyLimitInput').value || "10"
    };

    await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(reqBody)
    });
    closeSettings();
    refreshContextGauge();
}

function pullOllamaModel() {
    const modelName = document.getElementById('pullModelInput').value.trim();
    if (!modelName) return;
    
    const statusEl = document.getElementById('pullStatus');
    const progressContainer = document.getElementById('pullProgressBar');
    const progressFill = document.getElementById('pullProgressFill');
    
    setPullUIState('downloading');
    
    if (!isPullPaused) {
        statusEl.innerHTML = `<span>Connecting: <b>${modelName}</b>...</span> <span>0%</span>`;
        progressContainer.style.display = 'block';
        progressFill.style.width = '0%';
        progressFill.style.background = 'var(--accent)';
    }

    pullAbortController = new AbortController();
    lastPullBytes = 0;
    lastPullTime = performance.now();
    currentSpeedText = "";

    fetch('/api/models/pull', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({model: modelName}),
        signal: pullAbortController.signal
    }).then(async response => {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
            const {done, value} = await reader.read();
            if (done) { 
                fetchSettings();
                setPullUIState('idle');
                setTimeout(() => { progressContainer.style.display = 'none'; }, 4000);
                break; 
            }
            
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split('\n');
            buffer = lines.pop();

            lines.forEach(line => {
                if (line.startsWith('data: ')) {
                    try {
                        const data = JSON.parse(line.substring(6));
                        
                        if (data.status && data.status !== 'success') {
                            let pct = 0;

                            if (data.total && data.completed) {
                                pct = Math.round((data.completed / data.total) * 100);

                                const now = performance.now();
                                const timeDiff = (now - lastPullTime) / 1000;

                                if (timeDiff >= 0.5) {
                                    const bytesDiff = data.completed - lastPullBytes;
                                    if (lastPullBytes > 0 && bytesDiff > 0) {
                                        const speedMB = (bytesDiff / (1024 * 1024)) / timeDiff;
                                        currentSpeedText = ` (${speedMB.toFixed(1)} MB/s)`;
                                    }
                                    lastPullBytes = data.completed;
                                    lastPullTime = now;
                                }
                            }

                            statusEl.innerHTML = `<span>${data.status}${currentSpeedText}</span> <span>${pct}%</span>`;
                            progressFill.style.width = `${pct}%`;
                        } else if (data.status === 'success') {
                            statusEl.innerHTML = `<span style="color:var(--success);"><i class="fas fa-check-circle"></i> ${t('toast_process_success')}</span> <span>100%</span>`;
                            progressFill.style.width = '100%';
                            progressFill.style.background = 'var(--success)';
                            document.getElementById('pullModelInput').value = '';
                        }
                        
                        if (data.error) {
                            statusEl.innerHTML = `<span style="color:var(--danger);"><i class="fas fa-exclamation-triangle"></i> ${data.error}</span>`;
                            setPullUIState('idle');
                        }
                    } catch (e) {}
                }
            });
        }
    }).catch(err => {
        if (err.name !== 'AbortError') {
            statusEl.innerHTML = `<span style="color:var(--danger);"><i class="fas fa-exclamation-triangle"></i> ${t('toast_conn_error')}</span>`;
            setPullUIState('idle');
        }
    });
}

async function deleteOllamaModel(modelName) {
    const confirmMsg = t('confirm_delete');
    if(!confirm(`${confirmMsg} ${modelName}?`)) return;
    
    const res = await fetch('/api/models/delete', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({model: modelName})
    });
    const data = await res.json();
    if(data.success) { 
        showToast(t('model_deleted'), 'success'); 
        fetchSettings(); 
    } else { 
        showToast(data.error, "warning"); 
    }
}

function resetPullUI() {
    document.getElementById('pullStartBtn').style.display = 'inline-flex';
    document.getElementById('pullCancelBtn').style.display = 'none';
    document.getElementById('pullModelInput').disabled = false;
}

function setPullUIState(state) {
    const startBtn = document.getElementById('pullStartBtn');
    const pauseBtn = document.getElementById('pullPauseBtn');
    const resumeBtn = document.getElementById('pullResumeBtn');
    const cancelBtn = document.getElementById('pullCancelBtn');
    const modelInput = document.getElementById('pullModelInput');

    startBtn.style.display = 'none';
    pauseBtn.style.display = 'none';
    resumeBtn.style.display = 'none';
    cancelBtn.style.display = 'none';
    modelInput.disabled = true;

    if (state === 'idle') {
        startBtn.style.display = 'inline-flex';
        modelInput.disabled = false;
    } else if (state === 'downloading') {
        pauseBtn.style.display = 'inline-flex';
        cancelBtn.style.display = 'inline-flex';
    } else if (state === 'paused') {
        resumeBtn.style.display = 'inline-flex';
        cancelBtn.style.display = 'inline-flex';
    }
}

function pauseOllamaPull() {
    isPullPaused = true;
    if (pullAbortController) {
        pullAbortController.abort();
        pullAbortController = null;
    }
    setPullUIState('paused');
    const statusEl = document.getElementById('pullStatus');
    statusEl.innerHTML = `<span style="color:var(--warning);"><i class="fas fa-pause-circle"></i> ${t('download_paused')}</span>`;
}

function resumeOllamaPull() {
    isPullPaused = false;
    pullOllamaModel();
}

function cancelOllamaPull() {
    isPullPaused = false;
    if (pullAbortController) {
        pullAbortController.abort();
        pullAbortController = null;
    }
    setPullUIState('idle');
    const statusEl = document.getElementById('pullStatus');
    statusEl.innerHTML = `<span style="color:var(--danger);"><i class="fas fa-ban"></i> ${t('action_canceled')}</span>`;
    
    const progressContainer = document.getElementById('pullProgressBar');
    setTimeout(() => { progressContainer.style.display = 'none'; }, 3000);
}

let profilePasswordPromptResolve = null;
let profilePasswordPromptPromise = null;
let profileSwitchDepth = 0;
let lockedProfileRecovery = null;

function revealProfilePasswordPrompt(modal) {
    const preloader = document.getElementById('appPreloader');
    if (preloader) preloader.classList.add('loaded');
    modal.style.zIndex = '1000000';
    modal.style.display = 'flex';
}

function requestProfilePassword(profileId, errorMessage = '') {
    const modal = document.getElementById('profilePasswordPromptModal');
    const input = document.getElementById('profilePasswordPromptInput');
    const error = document.getElementById('profilePasswordPromptError');
    if (!modal || !input || !error) return Promise.resolve(null);
    if (profilePasswordPromptPromise && profilePasswordPromptResolve) {
        error.textContent = errorMessage || error.textContent;
        return profilePasswordPromptPromise;
    }

    const profileSelect = document.getElementById('profileSelect');
    const selectedOption = profileSelect
        ? Array.from(profileSelect.options).find(option => option.value === profileId)
        : null;
    const profileName = selectedOption?.textContent || profileId;
    const title = document.getElementById('profilePasswordPromptTitle');
    if (title) {
        const titleText = title.querySelector('span');
        if (titleText) titleText.textContent = `${t('profile_password_prompt')} (${profileName})`;
    }
    input.value = '';
    error.textContent = errorMessage || '';
    revealProfilePasswordPrompt(modal);

    profilePasswordPromptPromise = new Promise(resolve => {
        profilePasswordPromptResolve = resolve;
        window.setTimeout(() => input.focus(), 0);
    });
    return profilePasswordPromptPromise;
}

function handleLockedProfile() {
    if (profileSwitchDepth > 0 || lockedProfileRecovery) return;
    lockedProfileRecovery = (async () => {
        try {
            const response = await nativeFetch('/api/profiles', { credentials: 'same-origin' });
            const data = await response.json();
            const profileId = data.active_profile || localStorage.getItem('heater_last_profile') || 'default';
            await switchProfile(profileId, { forceReload: true });
        } catch (error) {
            console.error('Locked profile recovery failed:', error);
        } finally {
            lockedProfileRecovery = null;
        }
    })();
}

function finishProfilePasswordPrompt(value) {
    const modal = document.getElementById('profilePasswordPromptModal');
    if (modal) modal.style.display = 'none';
    const input = document.getElementById('profilePasswordPromptInput');
    if (input) input.value = '';
    const resolve = profilePasswordPromptResolve;
    profilePasswordPromptResolve = null;
    profilePasswordPromptPromise = null;
    if (resolve) resolve(value);
}

function submitProfilePasswordPrompt(event) {
    if (event) event.preventDefault();
    const input = document.getElementById('profilePasswordPromptInput');
    const error = document.getElementById('profilePasswordPromptError');
    const password = input?.value || '';
    if (!password) {
        if (error) error.textContent = '';
        input?.focus();
        return;
    }
    finishProfilePasswordPrompt(password);
}

function cancelProfilePasswordPrompt() {
    finishProfilePasswordPrompt(null);
}

function profileHtmlEscape(value) {
    return String(value ?? '').replace(/[&<>"']/g, char => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[char]));
}

async function loadProfiles() {
    const select = document.getElementById('profileSelect');
    if (!select) return true;

    try {
        const response = await fetch('/api/profiles');
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        const profiles = Array.isArray(data.profiles) ? data.profiles : [];
        select.innerHTML = '';
        profiles.forEach(profile => {
            const option = document.createElement('option');
            option.value = profile.id;
            option.textContent = profile.name || profile.id;
            select.appendChild(option);
        });

        const cachedId = localStorage.getItem('heater_last_profile');
        const cachedExists = profiles.some(profile => profile.id === cachedId);
        const targetProfile = cachedExists ? cachedId : (data.active_profile || 'default');
        select.value = targetProfile;

        const switched = await switchProfile(targetProfile, {
            fromInit: true,
            previousActive: data.active_profile || 'default',
            silent: true
        });
        if (!switched) return false;

        localStorage.setItem('heater_last_profile', targetProfile);
        select.value = targetProfile;
        return true;
    } catch (error) {
        console.error('Could not load profiles:', error);
        return false;
    }
}

async function switchProfile(profileId, options = {}) {
    if (!profileId) return false;
    profileSwitchDepth++;
    try {
        if (typeof chatOptionsSaveQueue !== 'undefined') await chatOptionsSaveQueue;

        let password = options.password;
        for (let attempt = 0; attempt < 4; attempt++) {
            const response = await nativeFetch('/api/profiles/switch', {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    profile_id: profileId,
                    ...(password !== undefined && password !== null ? { password } : {})
                })
            });
            let data = {};
            try {
                data = await response.json();
            } catch (_) {
                data = {};
            }

            if (response.status === 401 && data.code === 'password_required') {
                if (attempt === 3) throw new Error(t('profile_password_invalid'));
                const entered = await requestProfilePassword(
                    profileId,
                    attempt > 0 ? t('profile_password_invalid') : ''
                );
                if (entered === null) {
                    if (options.fromInit && profileId !== 'default') {
                        return await switchProfile('default', {
                            fromInit: true,
                            previousActive: profileId,
                            forceReload: true,
                            silent: true
                        });
                    }
                    if (!options.fromInit) {
                        try {
                            const currentResponse = await fetch('/api/profiles');
                            const currentData = await currentResponse.json();
                            const select = document.getElementById('profileSelect');
                            if (select) select.value = currentData.active_profile || 'default';
                        } catch (_) {}
                    }
                    return false;
                }
                password = entered;
                continue;
            }

            if (!response.ok || !data.success) {
                if (response.status === 409) throw new Error(t('profile_busy'));
                if (response.status === 423) throw new Error(t('profile_locked'));
                throw new Error(t('profile_switch_failed'));
            }

            localStorage.setItem('heater_last_profile', profileId);
            const select = document.getElementById('profileSelect');
            if (select) select.value = profileId;

            const shouldReload = options.forceReload || (!options.fromInit && true) ||
                (options.fromInit && profileId !== (options.previousActive || 'default'));
            if (shouldReload) {
                window.location.reload();
                return false;
            }
            return true;
        }

        throw new Error(t('profile_password_invalid'));
    } catch (error) {
        if (!options.silent) showToast(error.message || t('profile_switch_failed'), 'warning');
        if (!options.fromInit) {
            try {
                const currentResponse = await fetch('/api/profiles');
                const currentData = await currentResponse.json();
                const select = document.getElementById('profileSelect');
                if (select) select.value = currentData.active_profile || 'default';
            } catch (_) {}
        }
        if (options.fromInit && profileId !== 'default') {
            return await switchProfile('default', {
                fromInit: true,
                previousActive: profileId,
                forceReload: true,
                silent: true
            });
        }
        return false;
    } finally {
        profileSwitchDepth--;
    }
}

function openProfileManager() {
    const modal = document.getElementById('profileManagerModal');
    if (modal) modal.style.display = 'flex';
    loadProfileManagerList();
}

function closeProfileManager() {
    const modal = document.getElementById('profileManagerModal');
    if (modal) modal.style.display = 'none';
}

async function loadProfileManagerList() {
    const list = document.getElementById('profileManagerList');
    if (!list) return;
    try {
        const response = await fetch('/api/profiles');
        const data = await response.json();
        const activeId = data.active_profile || 'default';
        list.innerHTML = '';

        (data.profiles || []).forEach(profile => {
            const row = document.createElement('div');
            row.style.cssText = 'display:flex;align-items:center;gap:8px;padding:10px;border:1px solid var(--border);border-radius:8px;background:var(--bg-panel);';
            const profileName = profileHtmlEscape(profile.name || profile.id);
            const isActive = profile.id === activeId;
            const status = isActive
                ? `${t('profile_active_badge')} · ${profile.has_password ? t('profile_password_badge') : t('profile_no_password')}`
                : (profile.has_password ? t('profile_password_badge') : t('profile_no_password'));
            row.innerHTML = `
                <div style="flex:1;min-width:0;">
                    <div style="font-weight:600;overflow-wrap:anywhere;">${profileName}</div>
                    <div style="font-size:11px;color:var(--text-muted);">${status}</div>
                </div>
                ${profile.id === 'default' ? `<span style="font-size:11px;color:var(--text-muted);">${t('profile_default_badge')}</span>` : ''}
            `;
            list.appendChild(row);
        });
    } catch (error) {
        console.error('Could not load profile manager:', error);
        list.textContent = t('profile_manager_load_failed');
    }
}

async function createProfile() {
    const nameInput = document.getElementById('newProfileNameInput');
    const passwordInput = document.getElementById('newProfilePasswordInput');
    const confirmInput = document.getElementById('newProfilePasswordConfirmInput');
    const name = nameInput?.value.trim() || '';
    const password = passwordInput?.value || '';
    const confirmPassword = confirmInput?.value || '';

    if (!name) {
        showToast(t('profile_name_empty'), 'warning');
        return;
    }
    if (password && password.length < 4) {
        showToast(t('profile_password_min_length'), 'warning');
        return;
    }
    if ((password || confirmPassword) && password !== confirmPassword) {
        showToast(t('profile_password_mismatch'), 'warning');
        return;
    }
    try {
        const response = await fetch('/api/profiles', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                name,
                password,
                confirm_password: confirmPassword
            })
        });
        const data = await response.json();
        if (!response.ok || !data.success) {
            throw new Error(t('profile_create_failed'));
        }

        nameInput.value = '';
        passwordInput.value = '';
        confirmInput.value = '';
        closeProfileManager();
        await switchProfile(data.profile_id, { password });
    } catch (error) {
        showToast(error.message || t('profile_create_failed'), 'warning');
    }
}

async function deleteProfile() {
    try {
        const profilesResponse = await fetch('/api/profiles');
        const profilesData = await profilesResponse.json();
        const profileId = profilesData.active_profile || 'default';
        if (profileId === 'default') return;

        if (!window.confirm(t('profile_delete_confirm'))) return;

        let fallbackPassword;
        let response;
        let data;
        for (let attempt = 0; attempt < 4; attempt++) {
            response = await fetch('/api/profiles/delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    profile_id: profileId,
                    ...(fallbackPassword !== undefined ? { fallback_password: fallbackPassword } : {})
                })
            });
            data = await response.json();
            if (response.status === 401 && data.code === 'default_password_required') {
                if (attempt === 3) break;
                fallbackPassword = await requestProfilePassword(
                    'default',
                    attempt > 0 ? t('profile_password_invalid') : ''
                );
                if (fallbackPassword === null) return;
                continue;
            }
            break;
        }
        if (!response?.ok || !data?.success) {
            if (response?.status === 401) throw new Error(t('profile_password_invalid'));
            if (response?.status === 409) throw new Error(t('profile_busy'));
            throw new Error(t('profile_delete_failed'));
        }

        localStorage.setItem('heater_last_profile', data.active_profile || 'default');
        window.location.reload();
    } catch (error) {
        showToast(error.message || t('profile_delete_failed'), 'warning');
    }
}

async function loadCurrentProfilePasswordState() {
    const state = document.getElementById('profilePasswordState');
    const passwordInput = document.getElementById('profilePasswordInput');
    const confirmInput = document.getElementById('profilePasswordConfirmInput');
    if (!state) return;
    try {
        const response = await fetch('/api/profiles');
        const data = await response.json();
        const active = (data.profiles || []).find(profile => profile.id === data.active_profile);
        const hasPassword = !!active?.has_password;
        state.textContent = hasPassword ? t('profile_password_badge') : t('profile_no_password');
        const removeButton = document.querySelector('[data-action="remove-password"]');
        if (removeButton) removeButton.disabled = !hasPassword;
        const deleteSection = document.getElementById('profileDeleteSection');
        if (deleteSection) deleteSection.style.display = active && active.id !== 'default' ? 'block' : 'none';
        if (passwordInput) passwordInput.value = '';
        if (confirmInput) confirmInput.value = '';
    } catch (error) {
        console.error('Could not load active profile security state:', error);
    }
}

async function saveProfilePassword() {
    const password = document.getElementById('profilePasswordInput')?.value || '';
    const confirmPassword = document.getElementById('profilePasswordConfirmInput')?.value || '';
    if (password.length < 4) {
        showToast(t('profile_password_min_length'), 'warning');
        return;
    }
    if (password !== confirmPassword) {
        showToast(t('profile_password_mismatch'), 'warning');
        return;
    }
    try {
        const response = await fetch('/api/profiles/password', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ password, confirm_password: confirmPassword })
        });
        const data = await response.json();
        if (!response.ok || !data.success) throw new Error(t('profile_switch_failed'));
        showToast(t('profile_password_saved'), 'success');
        await loadCurrentProfilePasswordState();
        await loadProfileManagerList();
    } catch (error) {
        showToast(error.message || t('profile_switch_failed'), 'warning');
    }
}

async function removeProfilePassword() {
    if (!window.confirm(t('profile_password_remove_confirm'))) return;
    try {
        const response = await fetch('/api/profiles/password', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ remove: true })
        });
        const data = await response.json();
        if (!response.ok || !data.success) throw new Error(t('profile_switch_failed'));
        showToast(t('profile_password_removed'), 'success');
        await loadCurrentProfilePasswordState();
        await loadProfileManagerList();
    } catch (error) {
        showToast(error.message || t('profile_switch_failed'), 'warning');
    }
}
