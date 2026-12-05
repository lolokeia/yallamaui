import { App, Bus, apiFetch, escapeHtml, setUrlChatId } from '../core/state.js';
import { t } from '../core/i18n.js';
import { hasPerm } from '../core/permissions.js';
import { MODAL } from './modal.js';
import { TOAST } from './toast.js';
import { renderMessages, updateActiveAssistantNode, buildMessageHtml, renderLatex } from './chat_view.js';

export async function loadChats() {
    try {
        const res = await apiFetch(`${App.API_BASE}/api/chats`);
        const chats = await res.json();
        const list = document.getElementById('chatList');
        if (!list) return;
        list.innerHTML = chats.map(c => {
            const label = c.title || c.id.replace('chat_', '');
            const icon = c.is_generating
                ? `<img src="/static/loading.webp" class="yl-spinner-xs" alt="">`
                : '<i class="fi-filled fi-thinking"></i>';
            return `
                <div class="chat-item-row ${c.id === App.currentChatId ? 'active' : ''}" data-chat-id="${escapeHtml(c.id)}">
                    <span class="chat-title-text" title="${escapeHtml(label)}">${icon} ${escapeHtml(label)}</span>
                    <div style="display:flex; gap:2px;">
                        <button type="button" class="chat-del-btn" data-chat-act="rename" title="${escapeHtml(t('rename'))}">✎</button>
                        <button type="button" class="chat-del-btn" data-chat-act="delete" title="${escapeHtml(t('delete'))}">✕</button>
                    </div>
                </div>`;
        }).join('');
    } catch (e) {
        console.error(e);
    }
}

export async function loadChat(id) {
    if (App.streamAbortController) {
        App.streamAbortController.abort();
        App.streamAbortController = null;
    }
    App.isGenerating = false;
    App.currentChatId = id;
    setUrlChatId(id);
    Bus.emit('sidebar:close');
    loadChats();
    try {
        const res = await apiFetch(`${App.API_BASE}/api/chats/${encodeURIComponent(id)}`);
        if (!res.ok) {
            setUrlChatId(null);
            App.currentChatId = null;
            App.currentMessages = [];
            renderMessages();
            return;
        }
        const chat = await res.json();
        App.currentMessages = chat.messages || [];

        if (chat.is_generating) {
            const aiDraft = { role: 'assistant', content: '', _ui_steps: [], _ui_process_open: true, _ui_streaming: true };
            App.currentMessages.push(aiDraft);
            renderMessages();
            await subscribeToChatStream(id, aiDraft, 0);
        } else {
            renderMessages();
        }
    } catch (e) {
        setUrlChatId(null);
        console.error(e);
    }
}

export async function syncCurrentChatState() {
    if (!App.currentChatId) return;
    try {
        const res = await apiFetch(`${App.API_BASE}/api/chats/${encodeURIComponent(App.currentChatId)}`);
        if (!res.ok) return;
        const chat = await res.json();
        if (chat.is_generating) {
            App.currentMessages = chat.messages || [];
            const aiDraft = { role: 'assistant', content: '', _ui_steps: [], _ui_process_open: true, _ui_streaming: true };
            App.currentMessages.push(aiDraft);
            renderMessages();
            await subscribeToChatStream(App.currentChatId, aiDraft, 0);
        } else if (!App.isGenerating) {
            const serverMsgs = chat.messages || [];
            if (serverMsgs.length !== App.currentMessages.length) {
                App.currentMessages = serverMsgs;
                renderMessages();
            }
        }
    } catch (e) {
        console.error(e);
    }
}

export function newChat() {
    if (App.streamAbortController) {
        App.streamAbortController.abort();
        App.streamAbortController = null;
    }
    App.isGenerating = false;
    App.currentChatId = 'chat_' + Date.now();
    setUrlChatId(App.currentChatId);
    App.currentMessages = [];
    Bus.emit('sidebar:close');
    renderMessages();
    loadChats();
}
function _findOrCreateToolStep(aiDraft, ev) {
    let step = aiDraft._ui_steps.find(s => s.type === 'tool' && s.id === ev.id);
    if (!step) {
        step = { type: 'tool', id: ev.id, name: ev.name || '', args: '', output: '', status: 'writing', _open: true };
        aiDraft._ui_steps.push(step);
    }
    return step;
}

export async function subscribeToChatStream(chatId, aiDraft, startOffset = 0) {
    App.isGenerating = true;
    aiDraft._ui_streaming = true;
    let offset = startOffset;
    let finished = false;

    const controlsEl = document.getElementById('streamControls');
    const stopBtn = document.getElementById('stopGenBtn');
    const contBtn = document.getElementById('continueGenBtn');
    if (controlsEl) controlsEl.style.display = 'flex';
    if (stopBtn) stopBtn.style.display = 'inline-block';
    if (contBtn) contBtn.style.display = 'none';

    let rafPending = false;
    let dirtyStruct = false;
    const scheduleUpdate = (structural = false) => {
        if (structural) dirtyStruct = true;
        if (rafPending) return;
        rafPending = true;
        requestAnimationFrame(() => {
            updateActiveAssistantNode(!dirtyStruct);
            dirtyStruct = false;
            rafPending = false;
        });
    };

    try {
        while (!finished && App.currentChatId === chatId) {
            App.streamAbortController = new AbortController();
            try {
                const res = await apiFetch(
                    `${App.API_BASE}/api/chats/${encodeURIComponent(chatId)}/stream?offset=${offset}`,
                    { signal: App.streamAbortController.signal }
                );
                if (!res.ok) break;

                const reader = res.body.getReader();
                const decoder = new TextDecoder();
                let buffer = '';

                while (true) {
                    const { done, value } = await reader.read();
                    if (done) break;
                    buffer += decoder.decode(value, { stream: true });
                    const lines = buffer.split('\n');
                    buffer = lines.pop();

                    for (const line of lines) {
                        if (!line.startsWith('data: ')) continue;
                        let ev;
                        try { ev = JSON.parse(line.slice(6)); } catch { continue; }
                        if (typeof ev._offset === 'number') offset = ev._offset + 1;

                        if (ev.type === 'stream_end') {
                            finished = true;
                            break;
                        } else if (ev.type === 'thought_chunk') {
                            const last = aiDraft._ui_steps[aiDraft._ui_steps.length - 1];
                            if (last && last.type === 'thought') last.text += ev.text;
                            else aiDraft._ui_steps.push({ type: 'thought', text: ev.text });
                            scheduleUpdate(true);
                        } else if (ev.type === 'tool_writing') {
                            const st = _findOrCreateToolStep(aiDraft, ev);
                            st.name = ev.name || st.name;
                            st.status = 'writing';
                            scheduleUpdate(true);
                        } else if (ev.type === 'tool_arg_chunk') {
                            const st = _findOrCreateToolStep(aiDraft, ev);
                            st.args = ev.args_partial || st.args;
                            st.status = 'writing';
                            scheduleUpdate(true);
                        } else if (ev.type === 'tool_status') {
                            const st = _findOrCreateToolStep(aiDraft, ev);
                            if (ev.name) st.name = ev.name;
                            if (ev.args !== undefined) st.args = ev.args;
                            if (ev.output !== undefined) st.output = ev.output;
                            st.status = ev.status || st.status;
                            scheduleUpdate(true);
                        } else if (ev.type === 'answer_chunk') {
                            aiDraft.content += ev.text;
                            scheduleUpdate(false);
                        } else if (ev.type === 'answer') {
                            if (ev.text && !aiDraft.content.endsWith(ev.text)) {
                                aiDraft.content = aiDraft.content ? `${aiDraft.content}\n\n${ev.text}` : ev.text;
                            }
                            if (ev.tps) aiDraft._tps = ev.tps;
                            scheduleUpdate(true);
                        } else if (ev.type === 'stopped') {
                            aiDraft.content += `\n\n*[${t('gen-stopped-by-user')}]*`;
                            if (contBtn) contBtn.style.display = 'inline-block';
                            scheduleUpdate(true);
                        } else if (ev.type === 'error') {
                            aiDraft.content += `\n\n❌ **${t('err-prefix')}** ${ev.text}`;
                            scheduleUpdate(true);
                        }
                    }
                }
            } catch (err) {
                if (err.name === 'AbortError') { finished = true; break; }
                await new Promise(r => setTimeout(r, 1200));
            }
        }
    } finally {
        App.isGenerating = false;
        aiDraft._ui_streaming = false;
        App.streamAbortController = null;
        const lastIdx = App.currentMessages.length - 1;
        const lastEl = document.querySelector(`.message.ai[data-idx="${lastIdx}"]`);
        if (lastEl) {
            lastEl.outerHTML = buildMessageHtml(aiDraft, lastIdx);
            renderLatex(document.querySelector(`.message.ai[data-idx="${lastIdx}"]`));
        }
        if (stopBtn) stopBtn.style.display = 'none';
        if (contBtn && contBtn.style.display === 'none' && controlsEl) {
            controlsEl.style.display = 'none';
        }
        loadChats();
        Bus.emit('user:refresh');
    }
}

export async function sendMessage(overrideMessages = null) {
    if (App.isGenerating) return;
    if (!hasPerm('chat.use')) {
        return TOAST.errorToast(t('toast-error'), t('err-no-perm'));
    }
    const input = document.getElementById('messageInput');
    const text = input.value.trim();

    if (!overrideMessages && !text && App.pendingImages.length === 0) return;
    if (!App.currentChatId) {
        App.currentChatId = 'chat_' + Date.now();
        setUrlChatId(App.currentChatId);
    }

    if (overrideMessages) {
        App.currentMessages = overrideMessages;
    } else {
        input.value = '';
        input.style.height = 'auto';
        let userContent = text;
        if (App.pendingImages.length > 0) {
            userContent = [];
            if (text) userContent.push({ type: 'text', text });
            for (const img of App.pendingImages) {
                userContent.push({ type: 'image_url', image_url: { url: img.dataUrl } });
            }
            App.pendingImages = [];
            renderAttachmentsBar();
        }
        App.currentMessages.push({ role: 'user', content: userContent, created_at: new Date().toISOString() });
    }

    const aiDraft = { role: 'assistant', content: '', _ui_steps: [], _ui_process_open: true, _ui_streaming: true };
    App.currentMessages.push(aiDraft);
    renderMessages();

    const cleanPayloadMessages = App.currentMessages
        .slice(0, -1)
        .map(({ _ui_steps, _ui_process_open, _ui_streaming, _tps, ...rest }) => rest);

    try {
        const res = await apiFetch(`${App.API_BASE}/api/chats/${encodeURIComponent(App.currentChatId)}/message`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                messages: cleanPayloadMessages,
                preset_id: App.activePresetId || null,
            }),
        });
        if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            aiDraft._ui_streaming = false;
            aiDraft.content = `❌ **${errData.detail || t('err-request')}**`;
            renderMessages();
            return;
        }
        await subscribeToChatStream(App.currentChatId, aiDraft, 0);
    } catch (e) {
        aiDraft._ui_streaming = false;
        aiDraft.content += `\n\n❌ **${t('err-network')}** ${e.message}`;
        renderMessages();
    }
}

export async function stopGeneration() {
    if (!App.currentChatId) return;
    try {
        await apiFetch(`${App.API_BASE}/api/chats/${encodeURIComponent(App.currentChatId)}/stop`, { method: 'POST' });
    } catch {}
}

export function continueGeneration() {
    const contBtn = document.getElementById('continueGenBtn');
    if (contBtn) contBtn.style.display = 'none';
    const trimmed = [...App.currentMessages, { role: 'user', content: 'Continue' }];
    sendMessage(trimmed);
}

export function renderAttachmentsBar() {
    const bar = document.getElementById('chatAttachmentsBar');
    if (!bar) return;
    if (!App.pendingImages.length) {
        bar.style.display = 'none';
        bar.innerHTML = '';
        return;
    }
    bar.style.display = 'flex';
    bar.innerHTML = App.pendingImages.map((img, i) => `
        <div class="att-chip">
            <img src="${img.dataUrl}" alt="">
            <span>${escapeHtml(img.name.slice(0, 18))}</span>
            <button type="button" class="chat-del-btn" data-remove-img="${i}">✕</button>
        </div>
    `).join('');
}

export function initChatStreamEvents() {
    document.getElementById('chatList')?.addEventListener('click', async (e) => {
        const row = e.target.closest('[data-chat-id]');
        if (!row) return;
        const chatId = row.dataset.chatId;
        const actBtn = e.target.closest('[data-chat-act]');
        if (actBtn) {
            e.stopPropagation();
            const act = actBtn.dataset.chatAct;
            if (act === 'rename') {
                const oldTitle = row.querySelector('.chat-title-text')?.textContent?.trim() || '';
                const nextTitle = await MODAL.prompt(t('new-diag-name'), oldTitle);
                if (!nextTitle || !nextTitle.trim()) return;
                await apiFetch(`${App.API_BASE}/api/chats/${encodeURIComponent(chatId)}`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ title: nextTitle.trim() })
                });
                loadChats();
            } else if (act === 'delete') {
                const ok = await MODAL.confirm(t('delete'), `${t('del-confirm')}?`, true);
                if (!ok) return;
                await apiFetch(`${App.API_BASE}/api/chats/${encodeURIComponent(chatId)}`, { method: 'DELETE' });
                if (App.currentChatId === chatId) newChat();
                else loadChats();
            }
            return;
        }
        loadChat(chatId);
    });

    document.getElementById('chatAttachmentsBar')?.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-remove-img]');
        if (!btn) return;
        App.pendingImages.splice(Number(btn.dataset.removeImg), 1);
        renderAttachmentsBar();
    });

    Bus.on('chat:edit-message', async (idx) => {
        const msg = App.currentMessages[idx];
        if (!msg) return;
        const oldText = typeof msg.content === 'string'
            ? msg.content
            : (Array.isArray(msg.content) ? (msg.content.find(p => p.type === 'text')?.text || '') : '');
        const updated = await MODAL.prompt(t('prompt-edit-msg'), oldText, '', true);
        if (updated === null || !updated.trim()) return;
        const sliced = App.currentMessages.slice(0, idx);
        sliced.push({ role: 'user', content: updated.trim(), created_at: new Date().toISOString() });
        sendMessage(sliced);
    });

    Bus.on('chat:regenerate', (idx) => {
        sendMessage(App.currentMessages.slice(0, idx));
    });
}
