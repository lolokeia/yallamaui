import { escapeHtml } from './state.js';
import { t } from './i18n.js';

/**
 * Declarative schema-driven form generator.
 * Renders fields from schema metadata and serializes typed values back.
 */
export const FormGenerator = {
    render(container, schemaEntries, values = {}, options = {}) {
        const { sectionFilter = null, idPrefix = 'fg', readonly = false } = options;
        const entries = Array.isArray(schemaEntries)
            ? schemaEntries
            : Object.entries(schemaEntries).map(([key, meta]) => ({ key, ...meta }));

        const filtered = sectionFilter
            ? entries.filter(item => item.section === sectionFilter)
            : entries;

        container.innerHTML = filtered.map(item => {
            const key = item.key;
            const type = item.type || 'text';
            const val = values[key] !== undefined ? values[key] : (item.default ?? '');
            const label = item.label_key ? t(item.label_key) : (item.label || key);
            const desc = item.desc_key ? t(item.desc_key) : (item.desc || '');
            const disAttr = readonly ? 'disabled' : '';
            const fieldId = `${idPrefix}_${key}`;

            let controlHtml = '';
            if (type === 'list') {
                const strVal = Array.isArray(val) ? val.join(', ') : String(val || '');
                controlHtml = `<input id="${fieldId}" data-fg-key="${escapeHtml(key)}" data-fg-type="list" value="${escapeHtml(strVal)}" placeholder="${escapeHtml(t('cfg-list-placeholder'))}" ${disAttr}>`;
            } else if (type === 'int') {
                const minAttr = item.min !== undefined ? `min="${item.min}"` : '';
                const maxAttr = item.max !== undefined ? `max="${item.max}"` : '';
                controlHtml = `<input id="${fieldId}" type="number" step="1" ${minAttr} ${maxAttr} data-fg-key="${escapeHtml(key)}" data-fg-type="int" value="${Number(val ?? 0)}" ${disAttr}>`;
            } else if (type === 'float') {
                controlHtml = `<input id="${fieldId}" type="number" step="0.01" data-fg-key="${escapeHtml(key)}" data-fg-type="float" value="${Number(val ?? 0)}" ${disAttr}>`;
            } else if (type === 'bool') {
                const checked = val ? 'checked' : '';
                controlHtml = `
                    <label class="fg-checkbox-row">
                        <input id="${fieldId}" type="checkbox" data-fg-key="${escapeHtml(key)}" data-fg-type="bool" ${checked} ${disAttr}>
                        <span>${escapeHtml(t('cfg-bool-enabled'))}</span>
                    </label>`;
            } else if (type === 'textarea') {
                controlHtml = `<textarea id="${fieldId}" rows="${item.rows || 4}" style="font-family:monospace;" data-fg-key="${escapeHtml(key)}" data-fg-type="textarea" ${disAttr}>${escapeHtml(val ?? '')}</textarea>`;
            } else if (type === 'password') {
                controlHtml = `<input id="${fieldId}" type="password" autocomplete="off" data-fg-key="${escapeHtml(key)}" data-fg-type="password" value="${escapeHtml(val ?? '')}" placeholder="${escapeHtml(item.placeholder || '')}" ${disAttr}>`;
            } else if (type === 'select') {
                const opts = (item.options || []).map(o => {
                    const optVal = typeof o === 'object' ? o.value : o;
                    const optLbl = typeof o === 'object' ? (o.label_key ? t(o.label_key) : o.label) : o;
                    const sel = String(optVal) === String(val) ? 'selected' : '';
                    return `<option value="${escapeHtml(optVal)}" ${sel}>${escapeHtml(optLbl)}</option>`;
                }).join('');
                controlHtml = `<select id="${fieldId}" data-fg-key="${escapeHtml(key)}" data-fg-type="select" ${disAttr}>${opts}</select>`;
            } else if (type === 'model_select') {
                controlHtml = `
                    <div class="fg-model-row">
                        <input id="${fieldId}" data-fg-key="${escapeHtml(key)}" data-fg-type="string" value="${escapeHtml(val ?? '')}" placeholder="e.g. llama3:8b or gpt-4o" ${disAttr}>
                        <button type="button" class="btn btn-secondary fg-fetch-models-btn" data-target="${fieldId}" ${disAttr}><i class="fi fi-text_align_justify"></i></button>
                    </div>`;
            } else {
                controlHtml = `<input id="${fieldId}" type="text" data-fg-key="${escapeHtml(key)}" data-fg-type="text" value="${escapeHtml(val ?? '')}" ${disAttr}>`;
            }

            return `
                <div class="form-group fg-card">
                    <label for="${fieldId}" class="fg-label">${escapeHtml(label)}</label>
                    ${desc ? `<span class="fg-desc">${escapeHtml(desc)}</span>` : ''}
                    ${controlHtml}
                </div>`;
        }).join('');
    },
    collect(container) {
        const result = {};
        container.querySelectorAll('[data-fg-key]').forEach(el => {
            const key = el.dataset.fgKey;
            const type = el.dataset.fgType;
            if (type === 'list') {
                result[key] = el.value.split(',').map(s => s.trim()).filter(Boolean);
            } else if (type === 'int') {
                const parsed = parseInt(el.value, 10);
                result[key] = Number.isNaN(parsed) ? 0 : parsed;
            } else if (type === 'float') {
                const parsed = parseFloat(el.value);
                result[key] = Number.isNaN(parsed) ? 0.0 : parsed;
            } else if (type === 'bool') {
                result[key] = Boolean(el.checked);
            } else {
                result[key] = el.value;
            }
        });
        return result;
    }
};
