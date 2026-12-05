export const App = {
    API_BASE: window.location.origin,
    currentChatId: null,
    currentMessages: [],
    presetsCache: [],
    availableToolsCache: [],
    providersMeta: [],
    permissionsSchema: {},
    roleTemplates: {},
    userPermissions: [],
    appVersion: 'v1.0.0',
    activePresetId: localStorage.getItem('aiui_active_preset') || '',
    streamAbortController: null,
    isGenerating: false,
    currentUserRole: 'user',
    wsCurrentDir: '/',
    wsOpenedFile: null,
    pendingImages: [],
};

const listeners = new Map();

export const Bus = {
    on(event, fn) {
        if (!listeners.has(event)) listeners.set(event, new Set());
        listeners.get(event).add(fn);
        return () => listeners.get(event)?.delete(fn);
    },
    emit(event, payload) {
        listeners.get(event)?.forEach(fn => {
            try { fn(payload); } catch (e) { console.error(`[Bus:${event}]`, e); }
        });
    }
};

export async function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    if (!headers.has('X-Requested-With')) {
        headers.set('X-Requested-With', 'YAllamaUI');
    }
    const res = await fetch(url, { ...options, headers });
    if (res.status === 401) {
        window.location.href = '/login';
        throw new Error('Unauthorized');
    }
    return res;
}

export function escapeHtml(text) {
    return String(text ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

export function setUrlChatId(chatId) {
    const url = new URL(window.location.href);
    if (chatId) url.searchParams.set('p', chatId);
    else url.searchParams.delete('p');
    window.history.replaceState({}, '', url);
}
