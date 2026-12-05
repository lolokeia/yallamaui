import { escapeHtml } from '../core/state.js';
import { t } from '../core/i18n.js';

function openDialog({ title = '', message = '', input = null, select = null, danger = false, showCancel = true }) {
    return new Promise(resolve => {
        const overlay = document.createElement('div');
        overlay.className = 'sys-modal-overlay';

        let controlHtml = '';
        if (select && Array.isArray(select.options)) {
            const optsHtml = select.options.map(opt => {
                const val = typeof opt === 'object' ? opt.value : opt;
                const lbl = typeof opt === 'object' ? opt.label : opt;
                const selAttr = String(val) === String(select.value ?? '') ? 'selected' : '';
                return `<option value="${escapeHtml(val)}" ${selAttr}>${escapeHtml(lbl)}</option>`;
            }).join('');
            controlHtml = `<select id="sysModalSelect" class="sys-modal-input">${optsHtml}</select>`;
        } else if (input) {
            controlHtml = input.multiline
                ? `<textarea id="sysModalInput" class="sys-modal-input" rows="4" placeholder="${escapeHtml(input.placeholder || '')}">${escapeHtml(input.value || '')}</textarea>`
                : `<input id="sysModalInput" type="text" class="sys-modal-input" value="${escapeHtml(input.value || '')}" placeholder="${escapeHtml(input.placeholder || '')}">`;
        }

        overlay.innerHTML = `
            <div class="sys-modal-card" role="dialog" aria-modal="true">
                <div class="sys-modal-header">
                    <h4>${escapeHtml(title)}</h4>
                    <button type="button" class="close-btn" data-act="cancel">✕</button>
                </div>
                ${message ? `<p class="sys-modal-msg">${escapeHtml(message)}</p>` : ''}
                ${controlHtml}
                <div class="sys-modal-actions">
                    ${showCancel ? `<button type="button" class="btn btn-secondary" data-act="cancel">${escapeHtml(t('cancel'))}</button>` : ''}
                    <button type="button" class="btn ${danger ? 'btn-danger' : 'btn-primary'}" data-act="ok">${escapeHtml(t('confirm'))}</button>
                </div>
            </div>
        `;

        const hasField = Boolean(input || select);
        const cleanup = (val) => {
            document.removeEventListener('keydown', onKey);
            overlay.classList.remove('open');
            setTimeout(() => overlay.remove(), 180);
            resolve(val);
        };

        const submit = () => {
            if (select) {
                const selEl = overlay.querySelector('#sysModalSelect');
                return cleanup(selEl ? selEl.value : null);
            }
            if (input) {
                const inpEl = overlay.querySelector('#sysModalInput');
                return cleanup(inpEl ? inpEl.value : '');
            }
            cleanup(true);
        };

        const onKey = (e) => {
            if (e.key === 'Escape') {
                e.preventDefault();
                cleanup(hasField ? null : false);
            } else if (e.key === 'Enter' && (!input?.multiline || e.ctrlKey || e.metaKey)) {
                e.preventDefault();
                submit();
            }
        };

        overlay.addEventListener('click', (e) => {
            if (e.target === overlay || e.target.closest('[data-act="cancel"]')) {
                cleanup(hasField ? null : false);
            } else if (e.target.closest('[data-act="ok"]')) {
                submit();
            }
        });

        document.addEventListener('keydown', onKey);
        document.body.appendChild(overlay);
        requestAnimationFrame(() => overlay.classList.add('open'));

        const focusEl = overlay.querySelector('#sysModalSelect, #sysModalInput, [data-act="ok"]');
        focusEl?.focus();
        focusEl?.select?.();
    });
}

export const MODAL = {
    alert(title, message = '') {
        return openDialog({ title, message, showCancel: false });
    },
    confirm(title, message = '', danger = false) {
        return openDialog({ title, message, danger, showCancel: true });
    },
    prompt(title, defaultValue = '', placeholder = '', multiline = false) {
        return openDialog({
            title,
            input: { value: defaultValue, placeholder, multiline },
            showCancel: true,
        });
    },
    select(title, options = [], defaultValue = '') {
        return openDialog({
            title,
            select: { options, value: defaultValue },
            showCancel: true,
        });
    },
};

export default MODAL;
