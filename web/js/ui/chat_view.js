import { App, Bus, escapeHtml } from '../core/state.js';
import { t } from '../core/i18n.js';
import { markdownToHtml, toggleHtmlBlockPreview } from './markdown.js';

const RENDER_PAGE_SIZE = 6;
let _renderStartIdx = 0;

function getToolStageLabel(status) {
    const keys = {
        writing: 'stage_writing',
        executing: 'stage_executing',
        processing: 'stage_processing',
        done: 'stage_done',
    };
    return keys[status] ? t(keys[status]) : '';
}

function formatMsgTime(isoStr) {
    if (!isoStr) return '';
    const d = new Date(isoStr);
    if (isNaN(d.getTime())) return '';
    const pad = n => String(n).padStart(2, '0');
    const time = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
    const today = new Date();
    const isToday = d.getDate() === today.getDate() && d.getMonth() === today.getMonth() && d.getFullYear() === today.getFullYear();
    return isToday ? time : `${pad(d.getDate())}.${pad(d.getMonth() + 1)} ${time}`;
}

function _findStepsHostInChain(messages, endAssistantIdx) {
    let k = endAssistantIdx;
    const host = messages[endAssistantIdx];
    while (k >= 0 && (messages[k].role === 'assistant' || messages[k].role === 'tool')) {
        if (messages[k].role === 'assistant' && Array.isArray(messages[k]._ui_steps) && messages[k]._ui_steps.length > 0) {
            return messages[k];
        }
        k--;
    }
    return host;
}

export function groupMessagesForDisplay(messages) {
    const out = [];
    let i = 0;
    while (i < messages.length) {
        const m = messages[i];
        if (m.role !== 'assistant') {
            out.push({ msg: m, origIdx: i });
            i++;
            continue;
        }
        let j = i;
        let lastAssistant = m;
        let lastAssistantIdx = i;
        const textParts = [];

        while (j < messages.length && (messages[j].role === 'assistant' || messages[j].role === 'tool')) {
            if (messages[j].role === 'assistant') {
                const txt = (messages[j].content || '').trim();
                if (txt) textParts.push(txt);
                lastAssistant = messages[j];
                lastAssistantIdx = j;
            }
            j++;
        }

        const stepsHost = _findStepsHostInChain(messages, lastAssistantIdx);
        const merged = {
            ...lastAssistant,
            content: textParts.join('\n\n'),
            _ui_steps: stepsHost?._ui_steps || [],
            _ui_process_open: lastAssistant._ui_process_open ?? false,
            _ui_streaming: lastAssistant._ui_streaming ?? false,
        };
        out.push({ msg: merged, origIdx: lastAssistantIdx });
        i = j;
    }
    return out;
}
function renderUserContent(content) {
    if (typeof content === 'string') {
        return `<div>${escapeHtml(content).replace(/\n/g, '<br>')}</div>`;
    }
    if (Array.isArray(content)) {
        const texts = [];
        const imgs = [];
        for (const part of content) {
            if (part?.type === 'text' && part.text) {
                texts.push(`<div>${escapeHtml(part.text).replace(/\n/g, '<br>')}</div>`);
            } else if (part?.type === 'image_url' && part.image_url?.url) {
                imgs.push(`<img src="${escapeHtml(part.image_url.url)}" alt="attachment">`);
            }
        }
        const imgBlock = imgs.length ? `<div class="msg-user-images">${imgs.join('')}</div>` : '';
        return imgBlock + texts.join('');
    }
    return '';
}

export function buildStepsHtml(steps, msgIdx) {
    if (!Array.isArray(steps) || steps.length === 0) return '';
    return steps.map((st, sIdx) => {
        if (st.type === 'thought') {
            return `<div class="thought-step-text">${escapeHtml(st.text).replace(/\n/g, '<br>')}</div>`;
        }
        if (st.type === 'tool') {
            const toolOpen = st._open !== false;
            const isActive = st.status && st.status !== 'done';
            const stageText = getToolStageLabel(st.status);
            const spinner = isActive ? `<img src="/static/loading.webp" class="yl-spinner-xs" alt="">` : '';
            const stageBadge = stageText ? `<span class="tool-stage-badge">${spinner}${escapeHtml(stageText)}</span>` : '';
            const argsStr = typeof st.args === 'string' ? st.args : JSON.stringify(st.args ?? {}, null, 2);
            return `
                <div class="accordion ${toolOpen ? 'open' : ''}" data-step-idx="${sIdx}">
                    <div class="accordion-header" data-action="toggle-step-tool" data-msg-idx="${msgIdx}" data-step-idx="${sIdx}">
                        <span><i class="fi-filled fi-wrench"></i> ${escapeHtml(t('tool'))}: <strong>${escapeHtml(st.name || '...')}</strong>${stageBadge}</span>
                        <span class="acc-arrow"><i class="fi-filled fi-triangle_down"></i></span>
                    </div>
                    <div class="accordion-content">
                        <strong>${escapeHtml(t('args'))}:</strong><pre>${escapeHtml(argsStr)}</pre>
                        <strong>${escapeHtml(t('result'))}:</strong><pre>${escapeHtml(st.output || t('waiting') + '...')}</pre>
                    </div>
                </div>`;
        }
        return '';
    }).join('');
}

export function buildMessageHtml(m, idx) {
    const timeLabel = formatMsgTime(m.created_at);
    const timeSpan = timeLabel ? `<span class="msg-timestamp">${timeLabel}</span>` : '';

    if (m.role === 'user') {
        return `
            <div class="message user msg-enter" data-idx="${idx}">
                ${renderUserContent(m.content)}
                <div class="msg-actions">
                    ${timeSpan}
                    <button type="button" class="msg-action-btn" data-action="edit-msg" data-idx="${idx}"><i class="fi-filled fi-pen"></i> ${escapeHtml(t('change'))}</button>
                </div>
            </div>`;
    }
    if (m.role === 'assistant') {
        const steps = Array.isArray(m._ui_steps) ? m._ui_steps : [];
        const boxOpen = m._ui_process_open !== false;
        const toolCount = steps.filter(s => s.type === 'tool').length;
        const countSuffix = toolCount > 0 ? ` • ${escapeHtml(t('tools-count', { count: toolCount }))}` : '';
        const thinkSpinner = m._ui_streaming ? `<img src="/static/loading.webp" class="yl-spinner-xs" alt="">` : `<i class="fi-filled fi-thinking"></i>`;

        const processBox = steps.length > 0 ? `
            <div class="process-box ${boxOpen ? 'open' : ''}">
                <div class="process-header" data-action="toggle-process" data-idx="${idx}">
                    <span>${thinkSpinner} ${escapeHtml(t('think'))}${countSuffix}</span>
                    <span class="acc-arrow"><i class="fi-filled fi-triangle_down"></i></span>
                </div>
                <div class="process-body"><div class="process-body-inner">${buildStepsHtml(steps, idx)}</div></div>
            </div>` : '';

        const finalHtml = m.content ? markdownToHtml(m.content) : '';
        const pendingLoader = (!processBox && !finalHtml && m._ui_streaming)
            ? `<div class="ai-pending-loader"><img src="/static/loading.webp" class="yl-spinner-sm" alt=""><span>${escapeHtml(t('ai-thinking-status'))}</span></div>`
            : '';

        if (!processBox && !finalHtml && !pendingLoader) return '';

        const tpsBadge = m._tps ? `<span class="msg-tps-badge"><i class="fi-filled fi-top_speed"></i> ${Number(m._tps).toFixed(1)} ${escapeHtml(t('speed'))}</span>` : '';
        const actionsBar = m._ui_streaming ? '' : `
            <div class="msg-actions">
                ${timeSpan}
                <button type="button" class="msg-action-btn" data-action="copy-answer" data-idx="${idx}"><i class="fi-filled fi-copy"></i> ${escapeHtml(t('copy'))}</button>
                <button type="button" class="msg-action-btn" data-action="regen-msg" data-idx="${idx}"><i class="fi-filled fi-arrow_clockwise"></i> ${escapeHtml(t('regen'))}</button>
                ${tpsBadge}
            </div>`;

        return `
            <div class="message ai msg-enter" data-idx="${idx}">
                <div class="process-slot">${processBox}</div>
                <div class="md-body">${finalHtml || pendingLoader}</div>
                ${actionsBar}
            </div>`;
    }
    return '';
}
export function renderLatex(targetEl = null) {
    const el = targetEl || document.getElementById('chatMessages');
    if (window.renderMathInElement && el) {
        renderMathInElement(el, {
            delimiters: [
                { left: '$$', right: '$$', display: true },
                { left: '$', right: '$', display: false },
                { left: '\\[', right: '\\]', display: true },
                { left: '\\(', right: '\\)', display: false },
            ],
            throwOnError: false,
        });
    }
}
function genUniqueEmptyChatTitle() {
    const num = Math.floor(Math.random() * 5) + 1;
    return `empty-chat-title-${num}`
}

function buildEmptyStateHtml() {
    const activePreset = App.presetsCache.find(p => p.id === App.activePresetId);
    const modelLabel = activePreset
        ? `${activePreset.name} (${activePreset.provider || 'llama_cpp'})`
        : t('default');
    return `
        <div class="empty-chat-hero">
            <div class="empty-chat-badge"><i class="fi-filled fi-sparkle"></i> ${escapeHtml(modelLabel)}</div>
            <h2>${escapeHtml(t(genUniqueEmptyChatTitle()))}</h2>
            <p>${escapeHtml(t('empty-chat-sub'))}</p>
        </div>`;
}

export function renderMessages(resetWindow = true) {
    const container = document.getElementById('chatMessages');
    if (!container) return;

    if (!App.currentMessages || App.currentMessages.length === 0) {
        container.innerHTML = buildEmptyStateHtml();
        updateScrollDownBtn();
        return;
    }

    const items = groupMessagesForDisplay(App.currentMessages);
    const total = items.length;

    if (resetWindow) {
        _renderStartIdx = Math.max(0, total - RENDER_PAGE_SIZE);
    }

    const bannerHtml = _renderStartIdx > 0
        ? `<div id="loadMoreHistoryBanner" style="text-align:center; padding:8px; margin-bottom:10px;">
               <button type="button" class="msg-action-btn" data-action="load-older"><i class="fi-filled fi-arrow_up"></i> ${escapeHtml(t('load_old'))} (${_renderStartIdx})</button>
           </div>`
        : '';

    const visibleHtml = items
        .slice(_renderStartIdx)
        .map(it => buildMessageHtml(it.msg, it.origIdx))
        .join('');

    container.innerHTML = bannerHtml + visibleHtml;
    renderLatex(container);

    if (resetWindow) {
        container.scrollTop = container.scrollHeight;
    }
    updateScrollDownBtn();
}

export function prependOlderMessages() {
    if (_renderStartIdx <= 0) return;
    const container = document.getElementById('chatMessages');
    const prevScrollHeight = container.scrollHeight;
    const prevScrollTop = container.scrollTop;

    const items = groupMessagesForDisplay(App.currentMessages);
    const nextStart = Math.max(0, _renderStartIdx - RENDER_PAGE_SIZE);
    const chunk = items.slice(nextStart, _renderStartIdx);
    _renderStartIdx = nextStart;

    document.getElementById('loadMoreHistoryBanner')?.remove();

    const chunkHtml = chunk.map(it => buildMessageHtml(it.msg, it.origIdx)).join('');
    const newBannerHtml = _renderStartIdx > 0
        ? `<div id="loadMoreHistoryBanner" style="text-align:center; padding:8px; margin-bottom:10px;">
               <button type="button" class="msg-action-btn" data-action="load-older"><i class="fi-filled fi-arrow_up"></i> ${escapeHtml(t('load_old'))} (${_renderStartIdx})</button>
           </div>`
        : '';

    container.insertAdjacentHTML('afterbegin', newBannerHtml + chunkHtml);
    renderLatex(container);
    container.scrollTop = prevScrollTop + (container.scrollHeight - prevScrollHeight);
}

export function isNearBottom(container, threshold = 110) {
    return (container.scrollHeight - container.scrollTop - container.clientHeight) <= threshold;
}

export function updateScrollDownBtn() {
    const container = document.getElementById('chatMessages');
    const btn = document.getElementById('scrollBottomBtn');
    if (!container || !btn) return;
    const show = !isNearBottom(container, 180) && container.scrollHeight > container.clientHeight + 120;
    btn.classList.toggle('visible', show);
}

export function updateActiveAssistantNode(onlyText = false) {
    const container = document.getElementById('chatMessages');
    const lastIdx = App.currentMessages.length - 1;
    if (lastIdx < 0) return;

    const msg = App.currentMessages[lastIdx];
    const shouldScroll = isNearBottom(container);
    const lastEl = container.querySelector(`.message.ai[data-idx="${lastIdx}"]`);

    if (!lastEl) {
        container.querySelector('.empty-chat-hero')?.remove();
        const html = buildMessageHtml(msg, lastIdx);
        if (!html) return;
        container.insertAdjacentHTML('beforeend', html);
    } else if (onlyText) {
        const mdSlot = lastEl.querySelector('.md-body');
        if (mdSlot) mdSlot.innerHTML = msg.content ? markdownToHtml(msg.content) : '';
    } else {
        const steps = Array.isArray(msg._ui_steps) ? msg._ui_steps : [];
        const procSlot = lastEl.querySelector('.process-slot');
        if (procSlot && steps.length > 0) {
            const boxOpen = msg._ui_process_open !== false;
            const toolCount = steps.filter(s => s.type === 'tool').length;
            const countSuffix = toolCount > 0 ? ` • ${escapeHtml(t('tools-count', { count: toolCount }))}` : '';
            const thinkSpinner = msg._ui_streaming ? `<img src="/static/loading.webp" class="yl-spinner-xs" alt="">` : `<i class="fi-filled fi-thinking"></i>`;
            procSlot.innerHTML = `
                <div class="process-box ${boxOpen ? 'open' : ''}">
                    <div class="process-header" data-action="toggle-process" data-idx="${lastIdx}">
                        <span>${thinkSpinner} ${escapeHtml(t('think'))}${countSuffix}</span>
                        <span class="acc-arrow"><i class="fi-filled fi-triangle_down"></i></span>
                    </div>
                    <div class="process-body"><div class="process-body-inner">${buildStepsHtml(steps, lastIdx)}</div></div>
                </div>`;
        }
        const mdSlot = lastEl.querySelector('.md-body');
        if (mdSlot && msg.content) {
            mdSlot.innerHTML = markdownToHtml(msg.content);
        }
    }

    if (shouldScroll) container.scrollTop = container.scrollHeight;
    updateScrollDownBtn();
}

function copyTextWithFeedback(btn, text) {
    const onSuccess = () => {
        const orig = btn.innerHTML;
        btn.innerHTML = `<i class="fi-filled fi-checkmark"></i> ${escapeHtml(t('copied'))}`;
        setTimeout(() => { btn.innerHTML = orig; }, 1500);
    };
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(onSuccess).catch(() => {});
    }
}

export function initChatViewEvents() {
    const container = document.getElementById('chatMessages');
    if (!container) return;

    container.addEventListener('scroll', () => {
        if (_renderStartIdx > 0 && container.scrollTop < 60) prependOlderMessages();
        updateScrollDownBtn();
    }, { passive: true });

    document.getElementById('scrollBottomBtn')?.addEventListener('click', () => {
        container.scrollTo({ top: container.scrollHeight, behavior: 'smooth' });
    });

    container.addEventListener('click', (e) => {
        const actEl = e.target.closest('[data-action]');
        if (actEl) {
            const action = actEl.dataset.action;
            if (action === 'load-older') return prependOlderMessages();
            if (action === 'toggle-process') {
                const idx = Number(actEl.dataset.idx);
                const m = App.currentMessages[idx];
                if (m) m._ui_process_open = (m._ui_process_open === false);
                actEl.closest('.process-box')?.classList.toggle('open');
                return;
            }
            if (action === 'toggle-step-tool') {
                const msgIdx = Number(actEl.dataset.msgIdx);
                const stepIdx = Number(actEl.dataset.stepIdx);
                const host = _findStepsHostInChain(App.currentMessages, msgIdx);
                const st = host?._ui_steps?.[stepIdx];
                if (st) st._open = (st._open === false);
                actEl.closest('.accordion')?.classList.toggle('open');
                return;
            }
            if (action === 'copy-answer') {
                const idx = Number(actEl.dataset.idx);
                const msg = App.currentMessages[idx];
                const text = (msg && typeof msg.content === 'string' && msg.content.trim())
                    ? msg.content
                    : (actEl.closest('.message.ai')?.querySelector('.md-body')?.innerText || '');
                return copyTextWithFeedback(actEl, text);
            }
            if (action === 'copy-code') {
                const codeText = actEl.closest('.code-wrapper, .embed-app-box')?.querySelector('code')?.textContent || '';
                return copyTextWithFeedback(actEl, codeText);
            }
            if (action === 'preview-html') {
                return toggleHtmlBlockPreview(actEl);
            }
            if (action === 'toggle-app') {
                const box = actEl.closest('.embed-app-box');
                const f = box.querySelector('iframe');
                const p = box.querySelector('pre');
                const showCode = p.style.display === 'none';
                p.style.display = showCode ? 'block' : 'none';
                f.style.display = showCode ? 'none' : 'block';
                actEl.textContent = showCode ? '▶ UI' : '</> Code';
                return;
            }
            if (action === 'reload-app') {
                const f = actEl.closest('.embed-app-box').querySelector('iframe');
                f.srcdoc = f.srcdoc;
                return;
            }
            if (action === 'reload-file-app') {
                const f = actEl.closest('.embed-app-box').querySelector('iframe');
                f.src = f.src;
                return;
            }
            if (action === 'edit-msg') {
                Bus.emit('chat:edit-message', Number(actEl.dataset.idx));
                return;
            }
            if (action === 'regen-msg') {
                Bus.emit('chat:regenerate', Number(actEl.dataset.idx));
                return;
            }
        }

        const img = e.target.closest('.md-body img, .msg-user-images img');
        if (img && img.src) {
            e.preventDefault();
            openImageLightbox(img.src, img.alt);
        }
    });
}

export function openImageLightbox(src, alt = '') {
    let lb = document.getElementById('imgLightbox');
    if (!lb) {
        lb = document.createElement('div');
        lb.id = 'imgLightbox';
        lb.className = 'img-lightbox';
        lb.innerHTML = `<button type="button" class="img-lightbox-close" title="${escapeHtml(t('close'))}">✕</button><img src="" alt="">`;
        lb.addEventListener('click', () => lb.classList.remove('open'));
        document.body.appendChild(lb);
    }
    lb.querySelector('img').src = src;
    lb.querySelector('img').alt = alt;
    lb.classList.add('open');
}
