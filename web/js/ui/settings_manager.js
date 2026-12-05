import { App, Bus, apiFetch, escapeHtml } from '../core/state.js';
import { t } from '../core/i18n.js';
import { hasPerm, applyPermissions } from '../core/permissions.js';
import { FormGenerator } from '../core/form_generator.js';
import { MODAL } from './modal.js';
import { TOAST } from './toast.js';
import { renderAttachmentsBar } from './stream.js';

function getQuotaColor(used, limit) {
    if (limit === 0) return '#00b7ff';
    if (!limit || limit <= 0) return '#10b981';
    const pct = (used / limit) * 100;
    if (pct >= 100) return '#850000';
    if (pct >= 90) return '#d32a00';
    if (pct >= 80) return '#ef7544';
    if (pct >= 70) return '#ea910c';
    if (pct >= 60) return '#f9bc16';
    if (pct >= 50) return '#f5e50b';
    if (pct >= 40) return '#d3ea08';
    if (pct >= 30) return '#aeea08';
    if (pct >= 20) return '#91db4b';
    if (pct >= 10) return '#7fe000';
    if (pct >= 0) return '#00ff00';
    return '#999999';
}

export async function loadMe() {
    try {
        const res = await apiFetch(`${App.API_BASE}/api/me`);
        const data = await res.json();
        App.currentUserRole = data.role || 'user';
        App.userPermissions = Array.isArray(data.permissions) ? data.permissions : [];
        App.appVersion = data.app_version || App.appVersion;

        const verFooter = document.getElementById('settingsAppVersion');
        if (verFooter) {
            verFooter.textContent = `${t('app-version-label')}: ${App.appVersion}`;
        }

        const badge = document.getElementById('currentUserBadge');
        if (badge && data.username) {
            const logo = hasPerm('config.manage') ? ' <i class="fi-filled fi-star"></i>' : '';
            badge.innerHTML = `<i class="fi-filled fi-person"></i> ${escapeHtml(data.username)}${logo}`;
        }

        applyPermissions(document);
        toggleMultimodalUI();

        const quotaEl = document.getElementById('userQuotaBadge');
        if (quotaEl) {
            quotaEl.style.display = 'block';
            const used = Number(data.used_today || 0);
            const limit = Number(data.daily_limit || 0);
            const tIn = Number(data.used_in_today || 0);
            const tCache = Number(data.used_cache_today || 0);
            const tOut = Number(data.used_out_today || 0);

            quotaEl.style.color = getQuotaColor(used, limit);
            quotaEl.style.cursor = 'help';
            quotaEl.title = t('quota-tooltip', {
                in: tIn.toLocaleString(),
                cache: tCache.toLocaleString(),
                out: tOut.toLocaleString()
            });

            if (limit > 0) {
                const pct = Math.round((used / limit) * 100);
                quotaEl.textContent = t('quota-used-limited', {
                    used: used.toLocaleString(),
                    limit: limit.toLocaleString(),
                    pct,
                    warn: ''
                });
            } else {
                quotaEl.textContent = t('quota-used-unlimited', { used: used.toLocaleString() });
            }

            let cmpEl = document.getElementById('userCompareBadge');
            if (!cmpEl) {
                cmpEl = document.createElement('div');
                cmpEl.id = 'userCompareBadge';
                cmpEl.style.cssText = 'font-size:11px; color:#94a3b8; margin-top:3px;';
                quotaEl.insertAdjacentElement('afterend', cmpEl);
            }
            const modelName = data.compare_model_name || 'GPT-6.2 Sol';
            const rub = Number(data.compare_cost_rub || 0);
            cmpEl.textContent = t('quota-compare-cost', {
                model: modelName,
                cost: rub.toFixed(2)
            });
        }
    } catch {}
}
export async function loadSystemMeta() {
    try {
        const res = await apiFetch(`${App.API_BASE}/api/meta`);
        const meta = await res.json();
        App.providersMeta = meta.providers || [];
        App.permissionsSchema = meta.permissions_schema || {};
        App.roleTemplates = meta.role_templates || {};
        App.availableToolsCache = meta.tools || [];
        App.appVersion = meta.app_version || App.appVersion;

        const provSel = document.getElementById('presetProviderSelect');
        if (provSel) {
            provSel.innerHTML = App.providersMeta
                .map(p => `<option value="${escapeHtml(p.id)}">${escapeHtml(t(p.label_key))}</option>`)
                .join('');
        }
        renderPresetToolsCheckboxes(null);
        renderUserPermissionsMatrix(App.roleTemplates.user || [], false);
    } catch {}
}
// === Unsaved Changes Guard ===
let _cleanSnapshot = null;

function captureModalSnapshot(tab) {
    const activeTab = tab || getActiveModalTab();
    if (activeTab === 'llm') {
        const dynBox = document.getElementById('providerDynamicFields');
        const dynVals = dynBox ? FormGenerator.collect(dynBox) : {};
        return {
            tab: 'llm',
            fields: {
                [t('preset-name')]: document.getElementById('presetNameInput')?.value || '',
                [t('provider-label')]: document.getElementById('presetProviderSelect')?.value || 'llama_cpp',
                ...Object.fromEntries(
                    Object.entries(dynVals).map(([k, v]) => [k, Array.isArray(v) ? v.join(', ') : String(v ?? '')])
                ),
                [t('model')]: (document.getElementById('modelSelect')?.value || '').split(/[\\/]/).pop(),
                'NGL': String(document.getElementById('nglInput')?.value ?? ''),
                'Context': String(document.getElementById('ctxInput')?.value ?? ''),
                'Threads': String(document.getElementById('threadsInput')?.value ?? ''),
                'Flash Attn': String(document.getElementById('faInput')?.value ?? ''),
                [t('llm-flags')]: document.getElementById('extraArgsInput')?.value || '',
                [t('multimodal')]: document.getElementById('multimodalCheck')?.checked ? 'ON' : 'OFF',
                'mmproj': document.getElementById('mmprojInput')?.value || '',
                'Temperature': String(document.getElementById('tempInput')?.value ?? ''),
                'Top P': String(document.getElementById('toppInput')?.value ?? ''),
                'Top K': String(document.getElementById('topkInput')?.value ?? ''),
                'Presence Penalty': String(document.getElementById('prespInput')?.value ?? ''),
                'Max Tokens': String(document.getElementById('maxTokensInput')?.value ?? ''),
                [t('tools-available')]: (getSelectedPresetTools() || []).join(', '),
                [t('custom-prompt')]: document.getElementById('systemPromptInput')?.value || '',
            }
        };
    }
    if (activeTab === 'config') {
        const box = document.getElementById('dynamicConfigContainer');
        const vals = box ? FormGenerator.collect(box) : {};
        return {
            tab: 'config',
            fields: Object.fromEntries(
                Object.entries(vals).map(([k, v]) => [k, Array.isArray(v) ? v.join(', ') : String(v ?? '')])
            )
        };
    }
    if (activeTab === 'searxng') {
        const box = document.getElementById('searxngConfigContainer');
        const vals = box ? FormGenerator.collect(box) : {};
        return {
            tab: 'searxng',
            fields: Object.fromEntries(
                Object.entries(vals).map(([k, v]) => [k, String(v ?? '')])
            )
        };
    }
    return { tab: activeTab, fields: {} };
}

function getActiveModalTab() {
    for (const name of ['llm', 'users', 'config', 'searxng', 'stats', 'updates']) {
        const pane = document.getElementById(`tabPane_${name}`);
        if (pane && pane.style.display !== 'none') return name;
    }
    return 'llm';
}

export function markSettingsClean(tab = null) {
    _cleanSnapshot = captureModalSnapshot(tab);
}

function getDirtyDiffList() {
    if (!_cleanSnapshot) return [];
    const current = captureModalSnapshot(_cleanSnapshot.tab);
    const diffs = [];
    for (const [label, oldVal] of Object.entries(_cleanSnapshot.fields)) {
        const newVal = current.fields[label] ?? '';
        if (String(oldVal) !== String(newVal)) {
            const shortOld = String(oldVal).length > 28 ? String(oldVal).slice(0, 28) + '…' : (oldVal || '∅');
            const shortNew = String(newVal).length > 28 ? String(newVal).slice(0, 28) + '…' : (newVal || '∅');
            diffs.push(`• ${label}: ${shortOld} → ${shortNew}`);
        }
    }
    return diffs;
}

export async function confirmDiscardChanges() {
    const diffs = getDirtyDiffList();
    if (diffs.length === 0) return true;
    const msg = `${t('unsaved-changes-msg')}\n\n${diffs.join('\n')}`;
    return await MODAL.confirm(t('unsaved-changes-title'), msg, true);
}

export async function switchModalTab(tab, skipGuard = false) {
    const curTab = getActiveModalTab();
    if (!skipGuard && curTab !== tab) {
        const ok = await confirmDiscardChanges();
        if (!ok) return;
    }

    const tabs = ['llm', 'users', 'config', 'searxng', 'stats', 'updates'];
    tabs.forEach(name => {
        const btn = document.getElementById(`modalTab_${name}`);
        const pane = document.getElementById(`tabPane_${name}`);
        if (btn) btn.classList.toggle('active', tab === name);
        if (pane) {
            pane.style.display = tab === name ? 'block' : 'none';
            if (tab === name) {
                pane.classList.remove('tab-fade-in');
                void pane.offsetWidth;
                pane.classList.add('tab-fade-in');
            }
        }
    });

    if (tab === 'users' && hasPerm('users.manage')) {
        resetUserForm();
        await loadUsersList();
    }
    if (tab === 'config' && hasPerm('config.manage')) await loadAdminConfigSection('config');
    if (tab === 'searxng' && hasPerm('config.manage')) await loadAdminConfigSection('searxng');
    if (tab === 'stats' && hasPerm('config.manage')) await loadAdminStats();

    if (tab === 'updates') {
        const verEl = document.getElementById('updCurrentVersionVal');
        if (verEl) verEl.textContent = App.appVersion || 'v1.1.0';
    }

    markSettingsClean(tab);
}

export async function toggleLLMPanel() {
    const modal = document.getElementById('llmModal');
    const opening = !modal.classList.contains('open');
    if (!opening) {
        const ok = await confirmDiscardChanges();
        if (!ok) return;
        _cleanSnapshot = null;
        modal.classList.remove('open');
        return;
    }
    modal.classList.add('open');
    applyPermissions(modal);
    await switchModalTab('llm', true);
    markSettingsClean('llm');
}


export function renderProviderFields(providerId, values = {}) {
    const prov = App.providersMeta.find(p => p.id === providerId) || App.providersMeta[0];
    const dynBox = document.getElementById('providerDynamicFields');
    const localBlock = document.getElementById('localLlamaControls');
    if (!prov || !dynBox) return;

    const isLocal = Boolean(prov.is_local_managed);
    if (localBlock) {
        localBlock.style.display = isLocal ? 'block' : 'none';
    }

    if (!isLocal && Array.isArray(prov.fields) && prov.fields.length > 0) {
        dynBox.style.display = 'block';
        FormGenerator.render(dynBox, prov.fields, values, { idPrefix: 'provField' });
    } else {
        dynBox.style.display = 'none';
        dynBox.innerHTML = '';
    }
    updateCommandPreview();
}
export async function fetchProviderModels() {
    const provider = document.getElementById('presetProviderSelect')?.value || 'llama_cpp';
    const dynBox = document.getElementById('providerDynamicFields');
    const dynVals = dynBox ? FormGenerator.collect(dynBox) : {};
    const btn = dynBox?.querySelector('.fg-fetch-models-btn');
    if (btn) btn.disabled = true;

    try {
        const res = await apiFetch(`${App.API_BASE}/api/providers/models`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ provider, ...dynVals }),
        });
        const data = await res.json();
        if (!res.ok) {
            TOAST.errorToast(t('toast-error'), data.detail || t('err-request'));
            return;
        }
        if (!Array.isArray(data) || data.length === 0) {
            TOAST.warningToast(t('toast-warning'), t('prov-no-models'));
            return;
        }
        const options = data.map(m => ({ value: m.id, label: m.name || m.id }));
        const currentVal = document.getElementById('provField_api_model')?.value || options[0].value;
        const picked = await MODAL.select(
            t('prov-models-found', { count: options.length }),
            options,
            currentVal
        );
        if (picked && picked.trim()) {
            const inp = document.getElementById('provField_api_model');
            if (inp) inp.value = picked.trim();
        }
    } catch (e) {
        TOAST.errorToast(t('toast-error'), e.message);
    } finally {
        if (btn) btn.disabled = false;
    }
}


export function renderPresetToolsCheckboxes(allowedList) {
    const grid = document.getElementById('presetToolsGrid');
    if (!grid) return;
    const allowAll = !Array.isArray(allowedList);
    grid.innerHTML = App.availableToolsCache.map(tool => {
        const checked = allowAll || allowedList.includes(tool.name) ? 'checked' : '';
        const lbl = tool.label_key ? t(tool.label_key) : tool.name;
        return `
            <label class="tool-check-item" title="${escapeHtml(tool.description)}">
                <input type="checkbox" class="preset-tool-cb" value="${escapeHtml(tool.name)}" ${checked}>
                <span>${escapeHtml(lbl)} (<code>${escapeHtml(tool.name)}</code>)</span>
            </label>`;
    }).join('');
}

function getSelectedPresetTools() {
    const cbs = Array.from(document.querySelectorAll('.preset-tool-cb'));
    if (!cbs.length) return null;
    return cbs.filter(cb => cb.checked).map(cb => cb.value);
}

export function toggleMultimodalUI() {
    const isMm = Boolean(document.getElementById('multimodalCheck')?.checked);
    const mmInput = document.getElementById('mmprojInput');
    if (mmInput) mmInput.disabled = !isMm;
    const attachBtn = document.getElementById('chatAttachBtn');
    const canVision = hasPerm('chat.vision');
    if (attachBtn) attachBtn.style.display = (isMm && canVision) ? 'flex' : 'none';
    if ((!isMm || !canVision) && App.pendingImages && App.pendingImages.length) {
        App.pendingImages = [];
        renderAttachmentsBar();
    }
    updateCommandPreview();
}
export async function loadModels() {
    try {
        const res = await apiFetch(`${App.API_BASE}/api/llm/models`);
        const models = await res.json();
        const select = document.getElementById('modelSelect');
        if (!select) return;
        select.innerHTML = models.length
            ? models.map(m => `<option value="${escapeHtml(m.full_path)}">${escapeHtml(m.name)} (${m.size_gb.toFixed(2)} GB)</option>`).join('')
            : `<option value="">${escapeHtml(t('llm-no-models'))}</option>`;
    } catch {}
}

export async function loadPresets() {
    try {
        const res = await apiFetch(`${App.API_BASE}/api/presets`);
        App.presetsCache = await res.json();
        const opts = App.presetsCache.map(p => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`).join('');
        const sbSel = document.getElementById('sidebarPresetSelect');
        const mdSel = document.getElementById('presetSelect');
        if (sbSel) sbSel.innerHTML = `<option value="">${escapeHtml(t('default'))}</option>${opts}`;
        if (mdSel) mdSel.innerHTML = `<option value="">${escapeHtml(t('choose-preset'))}</option>${opts}`;

        if (App.activePresetId && App.presetsCache.some(p => p.id === App.activePresetId)) {
            selectPreset(App.activePresetId);
        } else {
            App.activePresetId = '';
            localStorage.removeItem('aiui_active_preset');
            renderProviderFields('llama_cpp', {});
        }
    } catch (e) {
        console.error(e);
    }
}

export function selectPreset(id) {
    App.activePresetId = id;
    if (id) localStorage.setItem('aiui_active_preset', id);
    else localStorage.removeItem('aiui_active_preset');

    const sbSel = document.getElementById('sidebarPresetSelect');
    const mdSel = document.getElementById('presetSelect');
    if (sbSel) sbSel.value = id;
    if (mdSel) mdSel.value = id;

    const p = App.presetsCache.find(item => item.id === id);
    if (!p) {
        renderProviderFields('llama_cpp', {});
        renderPresetToolsCheckboxes(null);
        return;
    }

    const provId = p.provider || 'llama_cpp';
    const provSel = document.getElementById('presetProviderSelect');
    if (provSel) provSel.value = provId;
    renderProviderFields(provId, p);

    document.getElementById('presetNameInput').value = p.name || '';
    if (p.model_path) document.getElementById('modelSelect').value = p.model_path;
    document.getElementById('nglInput').value = p.ngl ?? 99;
    document.getElementById('ctxInput').value = p.ctx_size ?? 16384;
    document.getElementById('threadsInput').value = p.threads ?? 99;
    document.getElementById('faInput').value = p.flash_attn || 'off';
    document.getElementById('extraArgsInput').value = p.extra_args ?? '--jinja';
    document.getElementById('multimodalCheck').checked = Boolean(p.multimodal);
    document.getElementById('mmprojInput').value = p.mmproj_path || '';
    document.getElementById('tempInput').value = p.temp ?? 0.6;
    document.getElementById('toppInput').value = p.top_p ?? 0.95;
    document.getElementById('topkInput').value = p.top_k ?? 20;
    document.getElementById('prespInput').value = p.presence_penalty ?? 0.1;
    document.getElementById('maxTokensInput').value = p.max_tokens ?? 16384;
    document.getElementById('systemPromptInput').value = p.system_prompt || '';
    renderPresetToolsCheckboxes(p.allowed_tools ?? null);
    toggleMultimodalUI();
    Bus.emit('preset:changed', p);
    markSettingsClean('llm');
}

export function createNewPreset() {
    App.activePresetId = '';
    localStorage.removeItem('aiui_active_preset');
    document.getElementById('presetSelect').value = '';
    document.getElementById('sidebarPresetSelect').value = '';
    document.getElementById('presetProviderSelect').value = 'llama_cpp';
    renderProviderFields('llama_cpp', {});
    document.getElementById('presetNameInput').value = t('new-preset');
    document.getElementById('systemPromptInput').value = '';
    document.getElementById('multimodalCheck').checked = false;
    document.getElementById('mmprojInput').value = '';
    renderPresetToolsCheckboxes(null);
    toggleMultimodalUI();
    markSettingsClean('llm');
}

export async function saveCurrentPreset(saveAsNew) {
    if (!hasPerm('presets.manage')) return;
    let name = document.getElementById('presetNameInput').value.trim();
    if (saveAsNew) {
        const prompted = await MODAL.prompt(t('preset-name'), name ? `${name} (copy)` : t('new-preset'));
        if (!prompted) return;
        name = prompted.trim();
        document.getElementById('presetNameInput').value = name;
    }
    if (!name) return TOAST.warningToast(t('toast-warning'), t('enter-preset-name'));

    const provider = document.getElementById('presetProviderSelect').value || 'llama_cpp';
    const dynBox = document.getElementById('providerDynamicFields');
    const dynVals = dynBox ? FormGenerator.collect(dynBox) : {};

    const id = (!saveAsNew && App.activePresetId) ? App.activePresetId : ('preset_' + Date.now());
    const preset = {
        id,
        name,
        provider,
        ...dynVals,
        model_path: document.getElementById('modelSelect').value,
        ngl: parseInt(document.getElementById('nglInput').value, 10) || 0,
        ctx_size: parseInt(document.getElementById('ctxInput').value, 10) || 16384,
        threads: parseInt(document.getElementById('threadsInput').value, 10) || 99,
        flash_attn: document.getElementById('faInput').value,
        extra_args: document.getElementById('extraArgsInput').value,
        multimodal: document.getElementById('multimodalCheck').checked,
        mmproj_path: document.getElementById('mmprojInput').value.trim(),
        temp: parseFloat(document.getElementById('tempInput').value),
        top_p: parseFloat(document.getElementById('toppInput').value),
        top_k: parseInt(document.getElementById('topkInput').value, 10),
        presence_penalty: parseFloat(document.getElementById('prespInput').value),
        max_tokens: parseInt(document.getElementById('maxTokensInput').value, 10),
        allowed_tools: getSelectedPresetTools(),
        system_prompt: document.getElementById('systemPromptInput').value
    };

    const res = await apiFetch(`${App.API_BASE}/api/presets`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(preset)
    });
    if (!res.ok) return TOAST.errorToast(t('toast-error'), t('err-request'));
    const data = await res.json();
    App.activePresetId = data.preset.id;
    localStorage.setItem('aiui_active_preset', App.activePresetId);
    TOAST.infoToast(t('toast-info'), t('msg-preset-saved'));
    await loadPresets();
    markSettingsClean('llm');
}

export async function deletePreset() {
    if (!hasPerm('presets.manage')) return;
    if (!App.activePresetId) return TOAST.warningToast(t('toast-warning'), t('choose-preset'));
    const ok = await MODAL.confirm(t('delete'), `${t('del-confirm')}?`, true);
    if (!ok) return;
    await apiFetch(`${App.API_BASE}/api/presets/${encodeURIComponent(App.activePresetId)}`, { method: 'DELETE' });
    App.activePresetId = '';
    localStorage.removeItem('aiui_active_preset');
    TOAST.infoToast(t('toast-info'), t('msg-preset-deleted'));
    await loadPresets();
}
function collectLLMParams() {
    return {
        model_path: document.getElementById('modelSelect').value,
        ngl: parseInt(document.getElementById('nglInput').value, 10) || 0,
        ctx_size: parseInt(document.getElementById('ctxInput').value, 10) || 16384,
        threads: parseInt(document.getElementById('threadsInput').value, 10) || 99,
        flash_attn: document.getElementById('faInput').value,
        extra_args: document.getElementById('extraArgsInput').value,
        multimodal: document.getElementById('multimodalCheck').checked,
        mmproj_path: document.getElementById('mmprojInput').value.trim(),
    };
}

export async function startLLM() {
    const res = await apiFetch(`${App.API_BASE}/api/llm/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(collectLLMParams())
    });
    const data = await res.json();
    if (!res.ok || data.status === 'error') {
        TOAST.errorToast(t('toast-error'), t('err-llm-start', { detail: data.detail || data.message }));
    }
    updateLLMStatus();
}

export async function stopLLM() {
    await apiFetch(`${App.API_BASE}/api/llm/stop`, { method: 'POST' });
    updateLLMStatus();
}

export async function restartLLM() {
    const res = await apiFetch(`${App.API_BASE}/api/llm/restart`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(collectLLMParams())
    });
    const data = await res.json();
    if (!res.ok || data.status === 'error') {
        TOAST.errorToast(t('toast-error'), t('err-llm-restart', { detail: data.detail || data.message }));
    }
    updateLLMStatus();
}

function formatLlamaLogsHtml(lines) {
    return lines.map(raw => {
        const line = escapeHtml(raw);
        if (line.startsWith('$ ') || line.startsWith('[YAllamaUI]')) return `<span style="color:#38bdf8; font-weight:600;">${line}</span>`;
        if (/^\d+\.\d+\.\d+\.\d+\s+W\s/.test(line) || /\bwarn(ing)?\b/i.test(line)) return `<span style="color:#fbe524;">${line}</span>`;
        if (/^\d+\.\d+\.\d+\.\d+\s+I\s/.test(line)) return `<span style="color:#008f34;">${line}</span>`;
        if (/^\d+\.\d+\.\d+\.\d+\s+D\s/.test(line)) return `<span style="color:#a0a0a0;">${line}</span>`;
        if (/^\d+\.\d+\.\d+\.\d+\s+E\s/.test(line) || /\b(error|failed|fatal|exception)\b/i.test(line)) return `<span style="color:#ff2f2f;">${line}</span>`;
        return `<span style="color:#cbd5e1;">${line}</span>`;
    }).join('\n');
}

export async function updateLLMStatus() {
    try {
        const activePreset = App.presetsCache.find(p => p.id === App.activePresetId);
        const activeProv = activePreset?.provider || 'llama_cpp';

        const res = await apiFetch(`${App.API_BASE}/api/llm/status`);
        const data = await res.json();

        if (Array.isArray(data.logs) && data.logs.length) {
            const consoleEl = document.getElementById('logConsole');
            if (consoleEl) {
                const wasAtBottom = (consoleEl.scrollHeight - consoleEl.scrollTop - consoleEl.clientHeight) < 30;
                consoleEl.innerHTML = formatLlamaLogsHtml(data.logs);
                if (wasAtBottom) consoleEl.scrollTop = consoleEl.scrollHeight;
            }
        }

        const usage = data.context_usage || { used_tokens: 0, n_ctx: 0, percent: 0, cache_tokens: 0 };
        const phaseLabels = {
            stopped: t('llm-phase-stopped'),
            loading: t('llm-phase-loading'),
            prefill: t('llm-phase-prefill'),
            generating: t('llm-phase-generating'),
            idle: t('llm-phase-idle'),
        };

        const sbSpinner = document.getElementById('sidebarLoadingSpinner');
        if (sbSpinner) sbSpinner.style.display = (data.phase === 'loading') ? 'inline-block' : 'none';

        if (activeProv !== 'llama_cpp') {
            const shortModel = (activePreset?.api_model || 'API').split(/[\\/]/).pop();
            document.getElementById('sidebarStatusText').textContent = `${activeProv}: ${shortModel}`;
            document.getElementById('sidebarStatusDot').classList.add('running');
        } else {
            const stateLabel = phaseLabels[data.phase] || (data.running ? t('llm-phase-active') : t('llm-phase-stopped'));
            document.getElementById('sidebarStatusText').textContent = stateLabel;
            document.getElementById('sidebarStatusDot').classList.toggle('running', data.running);
        }

        const stateLabel = phaseLabels[data.phase] || (data.running ? t('llm-phase-active') : t('llm-phase-stopped'));
        document.getElementById('llmStatusText').textContent = data.running
            ? t('llm-status-running', { state: stateLabel, pid: data.pid })
            : t('llm-status-stopped');
        document.getElementById('llmStatusIndicator').classList.toggle('running', data.running);

        const pct = Math.min(100, Math.max(0, usage.percent || 0));
        document.getElementById('contextProgressBar').style.width = pct + '%';
        document.getElementById('sidebarContextFill').style.width = pct + '%';
        document.getElementById('contextLabels').innerHTML =
            `<span>${t('llm-ctx-details', {
                used: usage.used_tokens.toLocaleString(),
                total: usage.n_ctx.toLocaleString(),
                cache: usage.cache_tokens.toLocaleString(),
                processed: usage.processed_tokens || 0,
                promptTotal: usage.new_prompt_total || 0,
                decoded: usage.decoded_tokens || 0
            })}</span><span>${pct.toFixed(1)}%</span>`;
        document.getElementById('sidebarContextLabel').textContent =
            t('llm-sidebar-ctx', {
                used: usage.used_tokens.toLocaleString(),
                total: usage.n_ctx.toLocaleString(),
                pct: pct.toFixed(0),
                cache: usage.cache_tokens.toLocaleString()
            });
    } catch {}
}

export function updateCommandPreview() {
    const p = collectLLMParams();
    const mmFlag = (p.multimodal && p.mmproj_path) ? ` --mmproj "${p.mmproj_path}"` : '';
    const el = document.getElementById('commandPreview');
    if (el) {
        el.textContent = `llama-server -m "${p.model_path}" -ngl ${p.ngl} -c ${p.ctx_size} -fa ${p.flash_attn} -t ${p.threads}${mmFlag} ${p.extra_args}`;
    }
}
let _usersCache = [];
let _editingUsername = null;

export function renderUserPermissionsMatrix(selectedPerms = [], isSuperAdmin = false) {
    const grid = document.getElementById('userPermissionsGrid');
    if (!grid) return;
    const permSet = new Set(selectedPerms);
    grid.innerHTML = Object.entries(App.permissionsSchema).map(([permKey, meta]) => {
        const checked = isSuperAdmin || permSet.has(permKey) ? 'checked' : '';
        const disabled = isSuperAdmin ? 'disabled' : '';
        const label = meta.label_key ? t(meta.label_key) : permKey;
        return `
            <label class="tool-check-item" title="${escapeHtml(permKey)}">
                <input type="checkbox" class="usr-perm-cb" value="${escapeHtml(permKey)}" ${checked} ${disabled}>
                <span>${escapeHtml(label)}</span>
            </label>`;
    }).join('');
}

export function applyRoleTemplateToForm(role) {
    const username = document.getElementById('usrLoginInput')?.value.trim().toLowerCase();
    const isSuper = username === 'admin';
    const tpl = App.roleTemplates[role] || App.roleTemplates.user || [];
    renderUserPermissionsMatrix(tpl, isSuper);
}

export function resetUserForm() {
    _editingUsername = null;
    document.getElementById('usrLoginInput').value = '';
    document.getElementById('usrPassInput').value = '';
    document.getElementById('usrRoleInput').value = 'user';
    document.getElementById('usrLimitInput').value = 0;
    document.getElementById('usrWsModeInput').value = 'shared';
    document.getElementById('usrWsCustomInput').value = '';
    toggleUserCustomWs();
    applyRoleTemplateToForm('user');
    document.querySelectorAll('#usersListContainer .ws-item').forEach(el => el.classList.remove('active'));
    document.getElementById('usrLoginInput')?.focus();
}

export function toggleUserCustomWs() {
    const mode = document.getElementById('usrWsModeInput').value;
    const inp = document.getElementById('usrWsCustomInput');
    inp.disabled = (mode !== 'custom');
    if (mode !== 'custom') inp.value = '';
}

export async function loadUsersList() {
    const res = await apiFetch(`${App.API_BASE}/api/users`);
    if (!res.ok) return;
    _usersCache = await res.json();
    const box = document.getElementById('usersListContainer');
    box.innerHTML = _usersCache.map(u => {
        const limText = u.daily_limit > 0
            ? `${u.used_today.toLocaleString()} / ${u.daily_limit.toLocaleString()}`
            : `${u.used_today.toLocaleString()} / ∞`;
        const wsLabel = u.workspace_mode === 'personal'
            ? t('personal-folder')
            : (u.workspace_mode === 'custom'
                ? `${t('custom-folder')}:${u.workspace_custom}`
                : t('shared-folder'));
        const delBtn = u.username !== 'admin'
            ? `<button type="button" class="chat-del-btn" data-del-user="${escapeHtml(u.username)}">✕</button>`
            : '';
        const isActive = _editingUsername === u.username ? 'active' : '';
        return `
            <div class="ws-item ${isActive}" data-edit-user="${escapeHtml(u.username)}">
                <span>${t('user-list-item', {
                    username: escapeHtml(u.username),
                    role: escapeHtml(u.role),
                    ws: escapeHtml(wsLabel),
                    limit: limText
                })}</span>
                ${delBtn}
            </div>`;
    }).join('');
}

function fillUserForm(u) {
    _editingUsername = u.username;
    document.getElementById('usrLoginInput').value = u.username;
    document.getElementById('usrPassInput').value = '';
    document.getElementById('usrRoleInput').value = u.role || 'user';
    document.getElementById('usrLimitInput').value = u.daily_limit ?? 0;
    document.getElementById('usrWsModeInput').value = u.workspace_mode || 'shared';
    document.getElementById('usrWsCustomInput').value = u.workspace_custom || '';
    toggleUserCustomWs();
    renderUserPermissionsMatrix(u.permissions || [], u.username === 'admin');
    document.querySelectorAll('#usersListContainer .ws-item').forEach(el => {
        el.classList.toggle('active', el.dataset.editUser === u.username);
    });
}


export async function saveUserAccount(resetUsage) {
    const username = document.getElementById('usrLoginInput').value.trim().toLowerCase();
    const password = document.getElementById('usrPassInput').value;
    const role = document.getElementById('usrRoleInput').value;
    const daily_limit = parseInt(document.getElementById('usrLimitInput').value, 10) || 0;
    const workspace_mode = document.getElementById('usrWsModeInput').value;
    const workspace_custom = document.getElementById('usrWsCustomInput').value.trim();
    const permissions = Array.from(document.querySelectorAll('.usr-perm-cb:checked')).map(cb => cb.value);

    const res = await apiFetch(`${App.API_BASE}/api/users`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password, role, permissions, daily_limit, workspace_mode, workspace_custom, reset_usage: resetUsage })
    });
    const data = await res.json();
    if (!res.ok) return TOAST.errorToast(t('toast-error'), data.detail || t('err-save-user'));
    document.getElementById('usrPassInput').value = '';
    TOAST.infoToast(t('toast-info'), t('msg-user-saved'));
    loadUsersList();
    loadMe();
}

let _cachedConfigData = null;

export async function loadAdminConfigSection(mode = 'config') {
    const res = await apiFetch(`${App.API_BASE}/api/admin/config`);
    if (!res.ok) return;
    _cachedConfigData = await res.json();
    const schema = _cachedConfigData.schema || {};
    const values = _cachedConfigData.values || {};

    if (mode === 'searxng') {
        const box = document.getElementById('searxngConfigContainer');
        if (box) {
            FormGenerator.render(box, schema, values, { sectionFilter: 'searxng', idPrefix: 'sx' });
        }
        return;
    }

    const container = document.getElementById('dynamicConfigContainer');
    if (!container) return;
    const nonSearxSchema = Object.fromEntries(
        Object.entries(schema).filter(([, meta]) => meta.section !== 'searxng')
    );
    FormGenerator.render(container, nonSearxSchema, values, { idPrefix: 'cfg' });
    await renderSkillsEditorBlock(container);
    markSettingsClean(getActiveModalTab());
}

export async function saveAdminConfigSection(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;
    const values = FormGenerator.collect(container);

    const res = await apiFetch(`${App.API_BASE}/api/admin/config`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ values })
    });
    if (!res.ok) return TOAST.errorToast(t('toast-error'), t('err-save-cfg'));
    const data = await res.json();
    if (data.app_version) {
        App.appVersion = data.app_version;
        const verFooter = document.getElementById('settingsAppVersion');
        if (verFooter) verFooter.textContent = `${t('app-version-label')}: ${App.appVersion}`;
    }
    TOAST.infoToast(t('toast-info'), t('msg-cfg-saved'));
    markSettingsClean(getActiveModalTab());
}

export async function testSearxngConnection() {
    const box = document.getElementById('searxngConfigContainer');
    const vals = box ? FormGenerator.collect(box) : {};
    const spinner = document.getElementById('searxngTestSpinner');
    if (spinner) spinner.style.display = 'inline-block';

    try {
        const res = await apiFetch(`${App.API_BASE}/api/admin/searxng/test`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(vals),
        });
        const data = await res.json();
        if (!res.ok) {
            TOAST.errorToast(t('toast-error'), data.detail || t('err-request'));
            return;
        }
        TOAST.infoToast(
            t('searxng-test-ok-title'),
            t('searxng-test-ok-msg', { count: data.count, ms: data.latency_ms })
        );
    } catch (e) {
        TOAST.errorToast(t('toast-error'), e.message);
    } finally {
        if (spinner) spinner.style.display = 'none';
    }
}

async function renderSkillsEditorBlock(container) {
    const res = await apiFetch(`${App.API_BASE}/api/admin/skills`);
    if (!res.ok) return;
    App._skillsMap = await res.json();
    const names = Object.keys(App._skillsMap);
    const first = names[0] || '';

    const box = document.createElement('div');
    box.className = 'fg-card';
    box.style.marginTop = '10px';
    box.innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; gap:8px; flex-wrap:wrap;">
            <strong style="font-size:13px;">${escapeHtml(t('skills-editor-title'))}</strong>
            <div style="display:flex; gap:6px;">
                <select id="adminSkillSelect" style="background:var(--bg-dark); color:var(--text-active); border:1px solid var(--border-subtle); border-radius:6px; padding:4px 8px;">
                    ${names.map(n => `<option value="${escapeHtml(n)}">${escapeHtml(n)}</option>`).join('')}
                </select>
                <button type="button" class="btn btn-secondary" id="btnAddSkill">${escapeHtml(t('skills-add-btn'))}</button>
                <button type="button" class="btn btn-danger" id="btnDelSkill"><i class="fi fi-delete"></i></button>
            </div>
        </div>
        <textarea id="adminSkillEditor" rows="8" style="width:100%; font-family:monospace; background:var(--bg-dark); color:var(--text-active); border:1px solid var(--border-subtle); border-radius:6px; padding:8px;"></textarea>
        <button type="button" class="btn btn-primary" style="margin-top:8px;" id="btnSaveSkill">${escapeHtml(t('skills-save-btn'))}</button>
    `;
    container.appendChild(box);

    const sel = box.querySelector('#adminSkillSelect');
    const ed = box.querySelector('#adminSkillEditor');
    const selectSkill = (name) => {
        if (sel) sel.value = name;
        if (ed) ed.value = App._skillsMap?.[name]?.raw || '';
    };
    if (first) selectSkill(first);

    sel?.addEventListener('change', () => selectSkill(sel.value));
    box.querySelector('#btnAddSkill')?.addEventListener('click', async () => {
        const name = await MODAL.prompt(t('prompt-skill-name'));
        if (!name || !name.trim()) return;
        const clean = name.trim().toLowerCase().replace(/[^a-z0-9_-]/g, '_');
        App._skillsMap[clean] = { name: clean, raw: t('skill-template', { name: clean }) };
        sel.insertAdjacentHTML('beforeend', `<option value="${escapeHtml(clean)}">${escapeHtml(clean)}</option>`);
        selectSkill(clean);
    });
    box.querySelector('#btnSaveSkill')?.addEventListener('click', async () => {
        const name = sel?.value;
        if (!name) return;
        const r = await apiFetch(`${App.API_BASE}/api/admin/skills`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, raw: ed?.value || '' })
        });
        if (!r.ok) return TOAST.errorToast(t('toast-error'), t('err-save-skill'));
        const d = await r.json();
        App._skillsMap = d.skills || App._skillsMap;
        TOAST.infoToast(t('toast-info'), t('msg-skill-saved', { name }));
    });
    box.querySelector('#btnDelSkill')?.addEventListener('click', async () => {
        const name = sel?.value;
        if (!name) return;
        const ok = await MODAL.confirm(t('delete'), t('confirm-delete-skill', { name }), true);
        if (!ok) return;
        await apiFetch(`${App.API_BASE}/api/admin/skills/${encodeURIComponent(name)}`, { method: 'DELETE' });
        loadAdminConfigSection('config');
    });
}


let _latestUpdateInfo = null;

export async function checkSystemUpdates() {
    const checkBtn = document.getElementById('btnCheckUpdates');
    const applyBtn = document.getElementById('btnApplyUpdate');
    const box = document.getElementById('updResultBox');
    const headline = document.getElementById('updStatusHeadline');
    const notes = document.getElementById('updReleaseNotes');

    if (checkBtn) checkBtn.disabled = true;
    try {
        const res = await apiFetch(`${App.API_BASE}/api/system/updates/check`);
        const data = await res.json();
        if (!res.ok) {
            TOAST.errorToast(t('toast-error'), data.detail || t('err-request'));
            return;
        }
        _latestUpdateInfo = data;
        if (box) box.style.display = 'block';
        if (notes) notes.textContent = data.notes || '';

        if (data.has_update) {
            if (headline) {
                headline.style.color = 'var(--green)';
                headline.textContent = t('upd-available', {
                    version: data.latest_version,
                    date: data.published_at || ''
                });
            }
            if (applyBtn) applyBtn.style.display = 'inline-flex';
        } else {
            if (headline) {
                headline.style.color = 'var(--text-active)';
                headline.textContent = t('upd-up-to-date', {
                    version: data.current_version
                });
            }
            if (applyBtn) applyBtn.style.display = 'none';
        }
    } catch (e) {
        TOAST.errorToast(t('toast-error'), e.message);
    } finally {
        if (checkBtn) checkBtn.disabled = false;
    }
}

export async function applySystemUpdate() {
    if (!_latestUpdateInfo?.download_url) return;
    const ok = await MODAL.confirm(
        t('upd-install-btn'),
        t('upd-confirm-install', { version: _latestUpdateInfo.latest_version }),
        false
    );
    if (!ok) return;

    const applyBtn = document.getElementById('btnApplyUpdate');
    if (applyBtn) applyBtn.disabled = true;
    try {
        const res = await apiFetch(`${App.API_BASE}/api/system/updates/apply`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ download_url: _latestUpdateInfo.download_url }),
        });
        const data = await res.json();
        if (!res.ok) {
            TOAST.errorToast(t('toast-error'), data.detail || t('err-request'));
            return;
        }
        await MODAL.alert(
            t('upd-installed-title'),
            t('upd-installed-msg', {
                count: data.updated_files,
                version: _latestUpdateInfo.latest_version
            })
        );
        window.location.reload();
    } catch (e) {
        TOAST.errorToast(t('toast-error'), e.message);
    } finally {
        if (applyBtn) applyBtn.disabled = false;
    }
}

export async function loadAdminStats() {
    const box = document.getElementById('statsContainer');
    if (!box) return;
    const days = Number(document.getElementById('statsDaysSelect')?.value ?? 30);
    const res = await apiFetch(`${App.API_BASE}/api/admin/stats?days=${days}`);
    if (!res.ok) return;
    const data = await res.json();

    const userRows = (data.by_user || []).map(u => `
        <tr>
            <td><strong>${escapeHtml(u.username)}</strong></td>
            <td>${Number(u.requests).toLocaleString()}</td>
            <td>${Number(u.input_new).toLocaleString()}</td>
            <td>${Number(u.input_cached).toLocaleString()}</td>
            <td>${Number(u.output_tokens).toLocaleString()}</td>
            <td><strong>${Number(u.total_tokens).toLocaleString()}</strong></td>
            <td>${Number(u.avg_tps || 0).toFixed(1)} ${escapeHtml(t('speed'))}</td>
        </tr>
    `).join('') || `<tr><td colspan="7" style="text-align:center; color:var(--text-inactive);">${escapeHtml(t('stats-no-data'))}</td></tr>`;

    const modelRows = (data.by_model || []).map(m => `
        <tr>
            <td><strong>${escapeHtml(m.model)}</strong></td>
            <td>${escapeHtml(m.provider || '')}</td>
            <td>${Number(m.requests).toLocaleString()}</td>
            <td><strong>${Number(m.total_tokens).toLocaleString()}</strong></td>
            <td>${Number(m.avg_tps || 0).toFixed(1)} ${escapeHtml(t('speed'))}</td>
        </tr>
    `).join('') || `<tr><td colspan="5" style="text-align:center; color:var(--text-inactive);">${escapeHtml(t('stats-no-data'))}</td></tr>`;

    box.innerHTML = `
        <div class="fg-card">
            <h4 style="margin-bottom:8px; font-size:14px;">${escapeHtml(t('stats-by-user'))}</h4>
            <div class="md-table-wrap">
                <table class="md-table">
                    <thead>
                        <tr>
                            <th>${escapeHtml(t('stats-col-user'))}</th>
                            <th>${escapeHtml(t('stats-col-requests'))}</th>
                            <th>${escapeHtml(t('stats-col-in-new'))}</th>
                            <th>${escapeHtml(t('stats-col-kv-cache'))}</th>
                            <th>${escapeHtml(t('stats-col-output'))}</th>
                            <th>${escapeHtml(t('stats-col-total'))}</th>
                            <th>${escapeHtml(t('stats-col-speed'))}</th>
                        </tr>
                    </thead>
                    <tbody>${userRows}</tbody>
                </table>
            </div>
        </div>
        <div class="fg-card">
            <h4 style="margin-bottom:8px; font-size:14px;">${escapeHtml(t('stats-by-model'))}</h4>
            <div class="md-table-wrap">
                <table class="md-table">
                    <thead>
                        <tr>
                            <th>${escapeHtml(t('stats-col-model'))}</th>
                            <th>${escapeHtml(t('stats-col-provider'))}</th>
                            <th>${escapeHtml(t('stats-col-requests'))}</th>
                            <th>${escapeHtml(t('stats-col-total'))}</th>
                            <th>${escapeHtml(t('stats-col-speed'))}</th>
                        </tr>
                    </thead>
                    <tbody>${modelRows}</tbody>
                </table>
            </div>
        </div>
    `;
}



export function initSettingsEvents() {
    document.getElementById('usersListContainer')?.addEventListener('click', async (e) => {
        const row = e.target.closest('[data-edit-user]');
        if (!row) return;
        const username = row.dataset.editUser;
        const delBtn = e.target.closest('[data-del-user]');
        if (delBtn) {
            e.stopPropagation();
            const ok = await MODAL.confirm(t('delete'), t('confirm-delete-user', { username }), true);
            if (!ok) return;
            const res = await apiFetch(`${App.API_BASE}/api/users/${encodeURIComponent(username)}`, { method: 'DELETE' });
            const data = await res.json();
            if (!res.ok) return TOAST.errorToast(t('toast-error'), data.detail || t('err-delete-user'));
            loadUsersList();
            return;
        }
        const userObj = _usersCache.find(u => u.username === username);
        if (userObj) fillUserForm(userObj);
    });

    document.getElementById('btnCheckUpdates')?.addEventListener('click', checkSystemUpdates);
    document.getElementById('btnApplyUpdate')?.addEventListener('click', applySystemUpdate);


    document.getElementById('statsDaysSelect')?.addEventListener('change', loadAdminStats);
    document.getElementById('btnRefreshStats')?.addEventListener('click', loadAdminStats);


    document.getElementById('providerDynamicFields')?.addEventListener('click', (e) => {
        if (e.target.closest('.fg-fetch-models-btn')) {
            fetchProviderModels();
        }
    });

    document.getElementById('usrLoginInput')?.addEventListener('input', (e) => {
        const val = e.target.value.trim().toLowerCase();
        if (val !== 'admin' && _editingUsername === 'admin') {
            _editingUsername = null;
            document.querySelectorAll('#usersListContainer .ws-item').forEach(el => el.classList.remove('active'));
            applyRoleTemplateToForm(document.getElementById('usrRoleInput')?.value || 'user');
        }
    });

}

