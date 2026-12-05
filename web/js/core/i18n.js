import { escapeHtml, Bus } from './state.js';

let LANG_DICT = {};
let EN_FALLBACK = {};

export function detectDefaultLang(availableCodes = []) {
    const saved = localStorage.getItem('ui_lang');
    if (saved && (!availableCodes.length || availableCodes.includes(saved))) {
        return saved;
    }
    const nav = (navigator.language || 'en').toLowerCase().split('-')[0];
    if (availableCodes.includes(nav)) return nav;
    return 'en';
}

export let currentLang = detectDefaultLang();

export function t(key, vars = {}) {
    let text = LANG_DICT[key] ?? EN_FALLBACK[key] ?? key;
    for (const k in vars) {
        text = text.replaceAll(`{${k}}`, vars[k]);
    }
    text = text.replace(/\{icon:([a-zA-Z0-9_-]+)\}/g, '<i class="fi fi-$1"></i>');
    text = text.replace(/\{icon-f:([a-zA-Z0-9_-]+)\}/g, '<i class="fi-filled fi-$1"></i>');
    return text;
}

export function applyTranslations(root = document) {
    root.querySelectorAll('[data-lkey]').forEach(el => {
        const key = el.dataset.lkey;
        const val = LANG_DICT[key] ?? EN_FALLBACK[key];
        if (val) el.innerHTML = t(key);
    });
    root.querySelectorAll('[data-lkey-p]').forEach(el => {
        const key = el.dataset.lkeyP;
        const val = LANG_DICT[key] ?? EN_FALLBACK[key];
        if (val) el.placeholder = val;
    });
    root.querySelectorAll('[data-lkey-title]').forEach(el => {
        const key = el.dataset.lkeyTitle;
        const val = LANG_DICT[key] ?? EN_FALLBACK[key];
        if (val) el.title = val;
    });
}

export async function initLanguages() {
    let langs = [{ code: 'en', name: 'English' }];
    try {
        const res = await fetch('/api/langs');
        if (res.ok) langs = await res.json();
    } catch {}

    const sel = document.getElementById('langSelect');
    if (sel) {
        sel.innerHTML = langs
            .map(l => `<option value="${escapeHtml(l.code)}">${escapeHtml(l.name)}</option>`)
            .join('');
    }

    try {
        const enRes = await fetch('/static/lang/en.json');
        if (enRes.ok) EN_FALLBACK = await enRes.json();
    } catch {}

    const codes = langs.map(l => l.code);
    currentLang = detectDefaultLang(codes);
    await setLanguage(currentLang);
}

export async function setLanguage(lang) {
    currentLang = lang;
    localStorage.setItem('ui_lang', lang);
    document.documentElement.lang = lang;

    if (lang === 'en' && Object.keys(EN_FALLBACK).length > 0) {
        LANG_DICT = { ...EN_FALLBACK };
    } else {
        try {
            const res = await fetch(`/static/lang/${encodeURIComponent(lang)}.json`);
            if (res.ok) LANG_DICT = await res.json();
        } catch (e) {
            console.warn('Could not load locale:', e);
        }
    }

    applyTranslations(document);

    const sel = document.getElementById('langSelect');
    if (sel) sel.value = lang;

    Bus.emit('lang:changed', lang);
}
