import { t } from '../core/i18n.js';

const MAX_TOASTS = 5;
let activeToasts = [];

function getContainer() {
    let box = document.querySelector('.toast-container');
    if (!box) {
        box = document.createElement('div');
        box.className = 'toast-container';
        document.body.appendChild(box);
    }
    return box;
}

export function createToast(title, msg = '', duration = 3000, color = '#1e631e', hover = '#2edd2e') {
    const resolvedTitle = title || t('toast-notification');
    if (activeToasts.length >= MAX_TOASTS) {
        const oldestToast = activeToasts.shift();
        if (oldestToast) {
            clearTimeout(oldestToast._timer);
            oldestToast.remove();
        }
    }

    const toast = document.createElement('div');
    toast.className = 'toast';

    const header = document.createElement('h3');
    header.className = 'toast-header';
    header.textContent = resolvedTitle;

    const body = document.createElement('p');
    body.className = 'toast-body';
    body.textContent = msg;

    toast.appendChild(header);
    if (msg) toast.appendChild(body);

    toast.style.setProperty('--toast_border', color);
    toast.style.setProperty('--toast_hover', hover);
    toast.style.setProperty('--toast_duration', `${duration}ms`);

    getContainer().appendChild(toast);
    void toast.offsetHeight;
    toast.classList.add('show');

    toast._timer = setTimeout(() => hideToast(toast), duration);

    toast.addEventListener('mouseenter', () => clearTimeout(toast._timer));
    toast.addEventListener('mouseleave', () => {
        clearTimeout(toast._timer);
        toast._timer = setTimeout(() => hideToast(toast), 1000);
    });
    toast.addEventListener('click', () => hideToast(toast));

    activeToasts.push(toast);
}

export function hideToast(toast) {
    if (!toast || !toast.classList.contains('show')) return;
    toast.classList.remove('show');
    clearTimeout(toast._timer);
    setTimeout(() => {
        toast.remove();
        const index = activeToasts.indexOf(toast);
        if (index > -1) activeToasts.splice(index, 1);
    }, 350);
}

export function warningToast(title, msg = '', duration = 3500) {
    createToast(title || t('toast-warning'), msg, duration, '#635e1e', '#dadd2e');
}

export function errorToast(title, msg = '', duration = 4500) {
    createToast(title || t('toast-error'), msg, duration, '#631e1e', '#dd2e2e');
}

export function infoToast(title, msg = '', duration = 3000) {
    createToast(title || t('toast-info'), msg, duration, '#1e6327', '#2edd2e');
}

export function clearAllToasts() {
    for (const toast of activeToasts) {
        clearTimeout(toast._timer);
        toast.remove();
    }
    activeToasts = [];
}

export function hideAllToasts() {
    for (const toast of [...activeToasts]) {
        hideToast(toast);
    }
}

export const TOAST = {
    createToast,
    warningToast,
    errorToast,
    infoToast,
    clearAllToasts,
    hideAllToasts,
};

export default TOAST;
