import { App, apiFetch, escapeHtml } from '../core/state.js';
import { t } from '../core/i18n.js';
import { hasPerm } from '../core/permissions.js';
import { MODAL } from './modal.js';
import { TOAST } from './toast.js';
import { openImageLightbox } from './chat_view.js';

const MEDIA_EXTS = {
    image: ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'ico'],
    video: ['mp4', 'webm', 'mov', 'mkv', 'avi', 'm4v'],
    audio: ['mp3', 'wav', 'ogg', 'm4a', 'flac'],
    pdf: ['pdf'],
    binary: ['zip', 'tar', 'gz', '7z', 'rar', 'exe', 'bin', 'gguf', 'pt', 'onnx', 'db', 'sqlite']
};

function getFileCategory(filePath) {
    const ext = (filePath.split('.').pop() || '').toLowerCase();
    for (const [cat, list] of Object.entries(MEDIA_EXTS)) {
        if (list.includes(ext)) return cat;
    }
    return 'text';
}

export function toggleFilesModal() {
    if (!hasPerm('ws.read')) return;
    const modal = document.getElementById('filesModal');
    modal.classList.toggle('open');
    if (modal.classList.contains('open')) wsLoadDir(App.wsCurrentDir);
}

export async function wsLoadDir(dirPath) {
    try {
        const res = await apiFetch(`${App.API_BASE}/api/workspace/list?path=${encodeURIComponent(dirPath || '/')}`);
        const data = await res.json();
        if (!res.ok || !Array.isArray(data.items)) return;
        App.wsCurrentDir = data.path || '/';
        document.getElementById('wsCurrentPath').textContent = App.wsCurrentDir;
        const canWrite = hasPerm('ws.write');
        const list = document.getElementById('wsFileList');
        list.innerHTML = data.items.map(it => {
            const delBtn = canWrite
                ? `<button type="button" class="chat-del-btn" data-ws-del="1">✕</button>`
                : '';
            return `
                <div class="ws-item" data-ws-path="${escapeHtml(it.path)}" data-ws-dir="${it.is_dir ? '1' : '0'}">
                    <span>${it.is_dir ? '<i class="fi-filled fi-folder"></i>' : '<i class="fi-filled fi-document"></i>'} ${escapeHtml(it.name)}</span>
                    ${delBtn}
                </div>`;
        }).join('') || `<div style="color:#777; font-size:13px; padding:8px;">${escapeHtml(t('ws-empty-dir'))}</div>`;
    } catch {}
}

export function wsGoUp() {
    if (App.wsCurrentDir === '/') return;
    const parent = App.wsCurrentDir.split('/').slice(0, -1).join('/') || '/';
    wsLoadDir(parent);
}
export async function wsOpenFile(filePath) {
    App.wsOpenedFile = filePath;
    const cat = getFileCategory(filePath);
    const editor = document.getElementById('wsFileEditor');
    const viewer = document.getElementById('wsMediaViewer');
    const saveBtn = document.getElementById('wsSaveBtn');
    const titleEl = document.getElementById('wsEditingFile');
    const canWrite = hasPerm('ws.write');

    const rawUrl = `${App.API_BASE}/api/workspace/raw?path=${encodeURIComponent(filePath)}&t=${Date.now()}`;
    const dlUrl = `${App.API_BASE}/api/workspace/raw?path=${encodeURIComponent(filePath)}&download=true`;
    titleEl.innerHTML = `${escapeHtml(t('ws-file-label'))} <strong>${escapeHtml(filePath)}</strong> &nbsp;<a href="${dlUrl}" class="msg-action-btn" style="text-decoration:none;">${escapeHtml(t('ws-download-btn'))}</a>`;

    if (cat === 'text') {
        viewer.style.display = 'none';
        viewer.innerHTML = '';
        editor.style.display = 'block';
        editor.readOnly = !canWrite;
        saveBtn.style.display = canWrite ? 'inline-block' : 'none';
        const res = await apiFetch(`${App.API_BASE}/api/workspace/read?path=${encodeURIComponent(filePath)}`);
        const data = await res.json();
        editor.value = data.content ?? '';
        return;
    }

    editor.style.display = 'none';
    saveBtn.style.display = 'none';
    viewer.style.display = 'flex';
    if (cat === 'image') {
        viewer.innerHTML = `<img src="${rawUrl}" alt="${escapeHtml(filePath)}" style="max-width:100%; max-height:100%; object-fit:contain; border-radius:6px;">`;
    } else if (cat === 'video') {
        viewer.innerHTML = `<video src="${rawUrl}" controls autoplay style="max-width:100%; max-height:100%; border-radius:6px; background:#000;"></video>`;
    } else if (cat === 'audio') {
        viewer.innerHTML = `<audio src="${rawUrl}" controls style="width:100%; max-width:480px;"></audio>`;
    } else if (cat === 'pdf') {
        viewer.innerHTML = `<iframe src="${rawUrl}" style="width:100%; height:100%; border:none; border-radius:6px;"></iframe>`;
    } else {
        viewer.innerHTML = `<div style="text-align:center; color:#94a3b8;"><div style="font-size:40px; margin-bottom:8px;">📦</div><div>${escapeHtml(t('ws-binary-file', { name: filePath.split('/').pop() }))}</div><a href="${dlUrl}" class="btn btn-primary" style="display:inline-block; margin-top:12px; text-decoration:none;">${escapeHtml(t('ws-download-file-btn'))}</a></div>`;
    }
}

export async function wsSaveFile() {
    if (!App.wsOpenedFile || !hasPerm('ws.write')) return;
    const res = await apiFetch(`${App.API_BASE}/api/workspace/write`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: App.wsOpenedFile, content: document.getElementById('wsFileEditor').value })
    });
    if (res.ok) TOAST.infoToast(t('toast-info'), t('msg-ws-saved'));
    wsLoadDir(App.wsCurrentDir);
}

export async function wsCreateFile() {
    if (!hasPerm('ws.write')) return;
    const name = await MODAL.prompt(t('prompt-ws-new-file'));
    if (!name || !name.trim()) return;
    const full = (App.wsCurrentDir === '/' ? '' : App.wsCurrentDir) + '/' + name.trim();
    await apiFetch(`${App.API_BASE}/api/workspace/write`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: full, is_dir: false, content: '' })
    });
    wsLoadDir(App.wsCurrentDir);
    wsOpenFile(full);
}

export async function wsCreateFolder() {
    if (!hasPerm('ws.write')) return;
    const name = await MODAL.prompt(t('prompt-ws-new-folder'));
    if (!name || !name.trim()) return;
    const full = (App.wsCurrentDir === '/' ? '' : App.wsCurrentDir) + '/' + name.trim();
    await apiFetch(`${App.API_BASE}/api/workspace/write`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: full, is_dir: true })
    });
    wsLoadDir(App.wsCurrentDir);
}

export async function wsUploadFiles(e) {
    const files = Array.from(e.target.files || []);
    if (!files.length || !hasPerm('ws.write')) return;
    const fd = new FormData();
    fd.append('path', App.wsCurrentDir || '/');
    for (const f of files) fd.append('files', f);

    const res = await apiFetch(`${App.API_BASE}/api/workspace/upload`, { method: 'POST', body: fd });
    e.target.value = '';
    if (!res.ok) return TOAST.errorToast(t('toast-error'), t('err-ws-upload'));
    TOAST.infoToast(t('toast-info'), t('msg-ws-uploaded'));
    wsLoadDir(App.wsCurrentDir);
}

export function initWorkspaceEvents() {
    document.getElementById('wsFileList')?.addEventListener('click', async (e) => {
        const item = e.target.closest('[data-ws-path]');
        if (!item) return;
        const itemPath = item.dataset.wsPath;
        if (e.target.closest('[data-ws-del]')) {
            e.stopPropagation();
            const ok = await MODAL.confirm(t('delete'), t('confirm-ws-delete', { path: itemPath }), true);
            if (!ok) return;
            await apiFetch(`${App.API_BASE}/api/workspace/delete?path=${encodeURIComponent(itemPath)}`, { method: 'DELETE' });
            if (App.wsOpenedFile === itemPath) {
                App.wsOpenedFile = null;
                document.getElementById('wsEditingFile').textContent = t('ws-file-deleted');
                document.getElementById('wsFileEditor').value = '';
                document.getElementById('wsFileEditor').style.display = 'block';
                document.getElementById('wsMediaViewer').style.display = 'none';
                document.getElementById('wsSaveBtn').style.display = 'none';
            }
            wsLoadDir(App.wsCurrentDir);
            return;
        }
        if (item.dataset.wsDir === '1') wsLoadDir(itemPath);
        else wsOpenFile(itemPath);
    });

    document.getElementById('wsMediaViewer')?.addEventListener('click', (e) => {
        const img = e.target.closest('img');
        if (img && img.src) {
            e.preventDefault();
            openImageLightbox(img.src, img.alt);
        }
    });
}
