function openDataManagementModal() {
    const modelMenu = document.getElementById('modelSettingsMenu');
    if (modelMenu) modelMenu.classList.remove('show');
    document.getElementById('dmFileUpload').accept += ',.jpg,.jpeg,.png,.webp';
    document.getElementById('dataManagementModal').style.display = 'flex';
    applyTranslations();
    switchDmTab('file');
}

function switchDmTab(tab) {
    document.querySelectorAll('.dm-tab-content').forEach(el => el.style.display = 'none');
    document.querySelectorAll('.dm-tab-btn').forEach(el => el.classList.remove('active'));
    
    document.getElementById(`dm-tab-${tab}`).style.display = 'block';
    document.getElementById(`tab-btn-${tab}`).classList.add('active');

    if (tab === 'file' || tab === 'url') {
        loadKnowledgeBaseData();
    } else if (tab === 'rss') {
        loadRssFeeds();
        loadRssArchive();
        loadRssSettings();
    }
}

function createEl(tag, styleText, text) {
    const el = document.createElement(tag);
    if (styleText) el.style.cssText = styleText;
    if (text !== undefined && text !== null) el.textContent = text;
    return el;
}

function createIconButton(className, iconClass, onClick, styleText) {
    const btn = createEl('button', styleText);
    btn.className = className;
    const icon = document.createElement('i');
    icon.className = iconClass;
    btn.appendChild(icon);
    btn.addEventListener('click', onClick);
    return btn;
}

function safeHttpUrl(url) {
    try {
        const parsed = new URL(url);
        return (parsed.protocol === 'http:' || parsed.protocol === 'https:') ? parsed.href : '#';
    } catch (e) {
        return '#';
    }
}

async function loadKnowledgeBaseData() {
    try {
        const res = await fetch('/api/kb/sources');
        const data = await res.json();
        if (data.success) {
            kbFilesData = data.sources.filter(s => !s.startsWith('http') && !s.startsWith('RSS_'));
            kbUrlsData = data.sources.filter(s => s.startsWith('http') && !s.startsWith('RSS_'));
            
            kbFilesFiltered = [...kbFilesData];
            kbUrlsFiltered = [...kbUrlsData];
            
            kbFilesPage = 1;
            kbUrlsPage = 1;
            
            renderKbFilesList();
            renderKbUrlsList();
        }
    } catch(e) { 
        console.error("KB Load Error:", e); 
    }
}

function handleKbFileSearch() {
    const query = (document.getElementById('dmFileSearchInput').value || '').toLowerCase().trim();
    kbFilesFiltered = kbFilesData.filter(item => item.toLowerCase().includes(query));
    kbFilesPage = 1;
    renderKbFilesList();
}

function changeKbFilePage(direction) {
    const totalPages = Math.ceil(kbFilesFiltered.length / KB_PAGE_SIZE) || 1;
    const newPage = kbFilesPage + direction;
    if (newPage >= 1 && newPage <= totalPages) {
        kbFilesPage = newPage;
        renderKbFilesList();
    }
}

function renderKbFilesList() {
    renderPaginatedKbList({
        containerId: 'dmFileList',
        items: kbFilesFiltered,
        page: kbFilesPage,
        indicatorId: 'dmFilePageIndicator',
        prevBtnId: 'dmFilePrevBtn',
        nextBtnId: 'dmFileNextBtn',
        type: 'file'
    });
}

function handleKbUrlSearch() {
    const query = (document.getElementById('dmUrlSearchInput').value || '').toLowerCase().trim();
    kbUrlsFiltered = kbUrlsData.filter(item => item.toLowerCase().includes(query));
    kbUrlsPage = 1;
    renderKbUrlsList();
}

function changeKbUrlPage(direction) {
    const totalPages = Math.ceil(kbUrlsFiltered.length / KB_PAGE_SIZE) || 1;
    const newPage = kbUrlsPage + direction;
    if (newPage >= 1 && newPage <= totalPages) {
        kbUrlsPage = newPage;
        renderKbUrlsList();
    }
}

function renderKbUrlsList() {
    renderPaginatedKbList({
        containerId: 'dmUrlList',
        items: kbUrlsFiltered,
        page: kbUrlsPage,
        indicatorId: 'dmUrlPageIndicator',
        prevBtnId: 'dmUrlPrevBtn',
        nextBtnId: 'dmUrlNextBtn',
        type: 'url'
    });
}

function renderPaginatedKbList({ containerId, items, page, indicatorId, prevBtnId, nextBtnId, type }) {
    const list = document.getElementById(containerId);
    list.innerHTML = '';
    
    const totalItems = items.length;
    const totalPages = Math.ceil(totalItems / KB_PAGE_SIZE) || 1;
    const currentPage = Math.min(page, totalPages);
    
    const startIndex = (currentPage - 1) * KB_PAGE_SIZE;
    const pageItems = items.slice(startIndex, startIndex + KB_PAGE_SIZE);

    if (pageItems.length === 0) {
        list.innerHTML = `<div style="text-align:center; opacity:0.5; font-size:12px; padding: 15px;">${t('dm_no_data')}</div>`;
    } else {
        pageItems.forEach(item => {
            const row = createEl('div');
            row.className = 'dm-list-item';
            const label = createEl('span', 'overflow:hidden; text-overflow:ellipsis; white-space:nowrap; max-width:75%;');
            label.title = item;
            const icon = document.createElement('i');
            icon.className = `fas ${type === 'url' ? 'fa-link' : 'fa-file'}`;
            label.appendChild(icon);
            label.appendChild(document.createTextNode(' ' + item));
            const actions = createEl('div');
            actions.className = 'dm-list-actions';
            actions.appendChild(createIconButton('btn-secondary btn-compact', 'fas fa-eye', () => viewKbSource(item)));
            actions.appendChild(createIconButton('btn-secondary btn-compact', 'fas fa-trash', () => deleteKbSource(item), 'color:var(--danger);'));
            row.appendChild(label);
            row.appendChild(actions);
            list.appendChild(row);
        });
    }

    const indicator = document.getElementById(indicatorId);
    if (indicator) indicator.innerText = `${currentPage} / ${totalPages} (${totalItems})`;

    const prevBtn = document.getElementById(prevBtnId);
    if (prevBtn) {
        prevBtn.disabled = (currentPage <= 1);
        prevBtn.style.opacity = (currentPage <= 1) ? '0.3' : '1';
    }

    const nextBtn = document.getElementById(nextBtnId);
    if (nextBtn) {
        nextBtn.disabled = (currentPage >= totalPages);
        nextBtn.style.opacity = (currentPage >= totalPages) ? '0.3' : '1';
    }
}

async function handleDmFileUpload(input) {
    const file = input.files[0];
    if(!file) return;
    showToast(t('toast_training'), "warning");
    const formData = new FormData();
    formData.append('file', file);
    try {
        const res = await fetch('/api/train_document', { method: 'POST', body: formData });
        const data = await res.json();
        if(data.success) { 
            showToast(data.message || t('toast_process_success'), "success"); 
            loadKnowledgeBaseData(); 
        } else { 
            showToast(data.error || t('toast_train_error'), "warning"); 
        }
    } catch(e) { showToast(t('toast_train_error'), "warning"); }
    input.value = '';
}

async function handleDmUrlTrain() {
    const url = document.getElementById('dmUrlInput').value;
    if(!url) return;
    document.getElementById('dmUrlInput').value = '';
    showToast(t('toast_training'), "warning");
    try {
        const res = await fetch('/api/train_url', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({url: url}) });
        const data = await res.json();
        if(data.success) { 
            showToast(t('toast_process_success'), "success"); 
            loadKnowledgeBaseData(); 
        } else { 
            showToast(t('toast_train_error'), "warning"); 
        }
    } catch(e) { showToast(t('toast_conn_error'), "warning"); }
}

async function deleteKbSource(source) {
    const confirmMsg = `${t('dm_confirm_delete')} ${source}?`;
    if(!confirm(confirmMsg)) return;
    try {
        await fetch('/api/kb/source', { method: 'DELETE', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({source: source}) });
        loadKnowledgeBaseData();
    } catch(e) {}
}

async function viewKbSource(source) {
    const titleEl = document.getElementById('viewContentTitle');
    titleEl.innerHTML = '<i class="fas fa-eye"></i> ';
    titleEl.appendChild(document.createTextNode(source));
    document.getElementById('viewContentBody').innerText = "...";
    document.getElementById('viewContentModal').style.display = 'flex';
    try {
        const res = await fetch('/api/kb/source/view', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({source: source}) });
        const data = await res.json();
        if(data.success) document.getElementById('viewContentBody').innerText = data.content || t('dm_no_data');
        else document.getElementById('viewContentBody').innerText = t('btn_error');
    } catch(e) { document.getElementById('viewContentBody').innerText = t('toast_conn_error'); }
}

async function loadRssFeeds() {
    const list = document.getElementById('rssFeedList');
    list.innerHTML = '<div style="text-align:center; opacity:0.5;"><i class="fas fa-spinner fa-spin"></i></div>';
    try {
        const res = await fetch('/api/rss');
        const data = await res.json();
        list.innerHTML = '';
        if (!Array.isArray(data) || data.length === 0) {
            list.appendChild(createEl('div', 'padding:10px; opacity:0.5; font-size:12px; text-align:center;', t('rss_no_data')));
            return;
        }
        data.forEach(feed => {
            const el = createEl('div', 'display:flex; justify-content:space-between; align-items:center; padding:5px; border-bottom:1px solid var(--border); font-size:12px;');
            const label = createEl('span', 'white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:80%;', feed.url);
            label.title = feed.url;
            el.appendChild(label);
            el.appendChild(createIconButton('', 'fas fa-trash', () => deleteRssFeed(feed.id), 'background:none; border:none; color:var(--danger); cursor:pointer;'));
            list.appendChild(el);
        });
    } catch (e) {
        list.innerHTML = '';
        list.appendChild(createEl('div', 'padding:10px; opacity:0.5; font-size:12px; text-align:center;', t('toast_conn_error')));
    }
}

async function addRssFeed() {
    const input = document.getElementById('dmRssInput');
    const url = (input.value || '').trim();
    if (!url) return;
    try {
        const res = await fetch('/api/rss', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({url: url}) });
        const data = await res.json();
        if (!data.success) {
            showToast(data.error === 'duplicate' ? t('rss_duplicate') : t('rss_invalid_url'), "warning");
            return;
        }
        input.value = '';
        showToast(t('rss_scan_started'), "success");
        loadRssFeeds();
        setTimeout(loadRssArchive, 15000);
    } catch (e) {
        showToast(t('toast_conn_error'), "warning");
    }
}

async function deleteRssFeed(id) {
    try {
        await fetch(`/api/rss/${id}`, { method: 'DELETE' });
        loadRssFeeds();
    } catch (e) {}
}

function renderRssLastScan(lastScan) {
    const el = document.getElementById('rssLastScan');
    if (el) el.textContent = lastScan ? `${t('rss_last_scan')} ${lastScan}` : '';
}

async function loadRssSettings() {
    try {
        const res = await fetch('/api/rss/settings');
        const data = await res.json();
        if (data.success) {
            const intervalInput = document.getElementById('rssIntervalInput');
            intervalInput.value = data.settings.interval_minutes;
            intervalInput.disabled = !data.settings.interval_editable;
            intervalInput.dataset.editable = data.settings.interval_editable ? 'true' : 'false';
            document.getElementById('rssIntervalHint').style.display = data.settings.interval_editable ? 'none' : 'block';
            document.getElementById('rssCleanupToggle').checked = !!data.settings.cleanup_enabled;
            renderRssLastScan(data.last_scan);
        }
    } catch (e) {}
}

async function saveRssSettings() {
    const intervalInput = document.getElementById('rssIntervalInput');
    const editable = intervalInput.dataset.editable !== 'false';
    const cleanup = document.getElementById('rssCleanupToggle').checked;
    const payload = { cleanup_enabled: cleanup };
    if (editable) {
        const interval = parseInt(intervalInput.value, 10);
        if (!Number.isInteger(interval) || interval < 1 || interval > 10080) {
            showToast(t('rss_interval_invalid'), "warning");
            return;
        }
        payload.interval_minutes = interval;
    }
    try {
        const res = await fetch('/api/rss/settings', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload) });
        const data = await res.json();
        if (data.success) {
            showToast(t('rss_settings_saved'), "success");
            renderRssLastScan(data.last_scan);
            if (cleanup) loadRssArchive();
        } else {
            showToast(data.error === 'interval_default_only' ? t('rss_interval_default_only') : t('rss_interval_invalid'), "warning");
        }
    } catch (e) {
        showToast(t('toast_conn_error'), "warning");
    }
}

async function scanRssNow() {
    try {
        await fetch('/api/rss/scan', { method: 'POST' });
        showToast(t('rss_scan_started'), "success");
        setTimeout(() => { loadRssArchive(); loadRssSettings(); }, 15000);
    } catch (e) {
        showToast(t('toast_conn_error'), "warning");
    }
}

async function loadRssArchive() {
    rssCurrentPage = 1;
    try {
        const res = await fetch('/api/rss/archive');
        const data = await res.json();
        if (data.success) {
            rssArchiveData = data.data || [];
            rssFilteredData = [...rssArchiveData];
            renderRssArchive();
        }
    } catch (e) {}
}

async function deleteRssArchiveItem(id) {
    if (!confirm(t('rss_confirm_delete_article'))) return;
    try {
        await fetch(`/api/rss/archive/${id}`, { method: 'DELETE' });
        loadRssArchive();
    } catch (e) {}
}

function changeRssPage(direction) {
    const totalPages = Math.ceil(rssFilteredData.length / RSS_PAGE_SIZE) || 1;
    const newPage = rssCurrentPage + direction;
    if (newPage >= 1 && newPage <= totalPages) {
        rssCurrentPage = newPage;
        renderRssArchive();
    }
}

function renderRssArchive() {
    const list = document.getElementById('rssArchiveList');
    list.innerHTML = '';
    const totalItems = rssFilteredData.length;
    const totalPages = Math.ceil(totalItems / RSS_PAGE_SIZE) || 1;
    if (rssCurrentPage > totalPages) rssCurrentPage = totalPages;
    const startIndex = (rssCurrentPage - 1) * RSS_PAGE_SIZE;
    const pageItems = rssFilteredData.slice(startIndex, startIndex + RSS_PAGE_SIZE);

    if (pageItems.length === 0) {
        list.appendChild(createEl('div', 'text-align:center; padding:15px; opacity:0.6; font-size:12px;', t('rss_no_data')));
    } else {
        pageItems.forEach(item => {
            const div = createEl('div', 'background:var(--bg-panel); padding:12px; border-radius:6px; border:1px solid var(--border);');
            const header = createEl('div', 'display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:6px;');
            const link = createEl('a', 'color:var(--accent); font-weight:600; font-size:13px; text-decoration:none;', item.title || t('untitled'));
            link.href = safeHttpUrl(item.link);
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            const actions = createEl('div', 'display:flex; gap:5px;');
            actions.appendChild(createIconButton('btn-secondary btn-compact', 'fas fa-eye', () => viewKbSource(`RSS_${item.link}`)));
            actions.appendChild(createIconButton('btn-secondary btn-compact', 'fas fa-trash', () => deleteRssArchiveItem(item.id), 'color:var(--danger);'));
            header.appendChild(link);
            header.appendChild(actions);
            const dateText = item.published_at || item.added_at || '';
            const meta = createEl('div', 'font-size:11px; color:var(--text-muted); margin-bottom:4px;', `${item.source || t('rss_unknown_source')}${dateText ? ' · ' + String(dateText).slice(0, 16) : ''}`);
            const summary = createEl('div', 'font-size:12px; color:var(--text-main); opacity:0.8;', item.summary || '');
            div.appendChild(header);
            div.appendChild(meta);
            div.appendChild(summary);
            list.appendChild(div);
        });
    }
    document.getElementById('rssPageIndicator').innerText = `${rssCurrentPage} / ${totalPages} (${totalItems})`;
}
