import { App } from './state.js';

export function hasPerm(perm) {
    if (!perm) return true;
    return Array.isArray(App.userPermissions) && App.userPermissions.includes(perm);
}

export function hasAnyPerm(perms = []) {
    return perms.some(p => hasPerm(p));
}

export function applyPermissions(root = document) {
    root.querySelectorAll('[data-perm]').forEach(el => {
        const req = el.dataset.perm;
        el.style.display = hasPerm(req) ? '' : 'none';
    });

    root.querySelectorAll('[data-any-perm]').forEach(el => {
        const list = el.dataset.anyPerm.split(',').map(s => s.trim()).filter(Boolean);
        el.style.display = hasAnyPerm(list) ? '' : 'none';
    });

    root.querySelectorAll('[data-perm-disable]').forEach(el => {
        const req = el.dataset.permDisable;
        el.disabled = !hasPerm(req);
    });
}
