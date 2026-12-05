import { App, Bus, apiFetch } from './core/state.js';
import { initLanguages, setLanguage } from './core/i18n.js';
import { initChatViewEvents, renderMessages } from './ui/chat_view.js';
import {
    loadChats, loadChat, newChat, syncCurrentChatState,
    sendMessage, stopGeneration, continueGeneration,
    renderAttachmentsBar, initChatStreamEvents
} from './ui/stream.js';
import {
    toggleFilesModal, wsGoUp, wsSaveFile, wsCreateFile,
    wsCreateFolder, wsUploadFiles, initWorkspaceEvents
} from './ui/workspace.js';
import {
    loadMe, loadSystemMeta, loadModels, loadPresets, selectPreset,
    createNewPreset, saveCurrentPreset, deletePreset,
    startLLM, stopLLM, restartLLM, updateLLMStatus,
    updateCommandPreview, toggleLLMPanel, switchModalTab,
    renderProviderFields, toggleMultimodalUI,
    applyRoleTemplateToForm, resetUserForm, toggleUserCustomWs, saveUserAccount,
    saveAdminConfigSection, testSearxngConnection, initSettingsEvents
} from './ui/settings_manager.js';
import { hasPerm } from './core/permissions.js';



function toggleSidebar(forceClose = false) {
    const sb = document.querySelector('.sidebar');
    const ov = document.getElementById('sidebarOverlay');
    if (!sb) return;
    if (forceClose) {
        sb.classList.remove('open');
        ov?.classList.remove('open');
    } else {
        sb.classList.toggle('open');
        ov?.classList.toggle('open');
    }
}

function logout() {
    apiFetch('/api/logout', { method: 'POST' })
        .catch(() => {})
        .finally(() => {
            window.location.href = '/login';
        });
}


function attachImageFiles(fileList) {
    const isMm = Boolean(document.getElementById('multimodalCheck')?.checked);
    if (!isMm || !hasPerm('chat.vision')) return false;

    let added = false;
    for (const file of Array.from(fileList || [])) {
        if (!file.type || !file.type.startsWith('image/')) continue;
        added = true;
        const reader = new FileReader();
        reader.onload = () => {
            App.pendingImages.push({ name: file.name || `paste_${Date.now()}.png`, dataUrl: reader.result });
            renderAttachmentsBar();
        };
        reader.readAsDataURL(file);
    }
    return added;
}

function handleChatMediaSelect(e) {
    attachImageFiles(e.target.files);
    e.target.value = '';
}



function bindGlobalUI() {
    Bus.on('sidebar:close', () => toggleSidebar(true));
    Bus.on('user:refresh', () => loadMe());
    Bus.on('lang:changed', () => {
        loadMe();
        renderMessages(false);
    });

    document.getElementById('langSelect')?.addEventListener('change', (e) => setLanguage(e.target.value));
    document.getElementById('btnMobileMenu')?.addEventListener('click', () => toggleSidebar());
    document.getElementById('sidebarOverlay')?.addEventListener('click', () => toggleSidebar(true));
    document.getElementById('btnNewChat')?.addEventListener('click', newChat);
    document.getElementById('btnNewChatMobile')?.addEventListener('click', newChat);
    document.getElementById('btnNewPresetSidebar')?.addEventListener('click', () => {
        toggleLLMPanel();
        createNewPreset();
    });
    document.getElementById('sidebarPresetSelect')?.addEventListener('change', (e) => selectPreset(e.target.value));
    document.getElementById('btnOpenSettings')?.addEventListener('click', toggleLLMPanel);
    document.getElementById('btnCloseSettings')?.addEventListener('click', toggleLLMPanel);
    document.getElementById('btnOpenFiles')?.addEventListener('click', toggleFilesModal);
    document.getElementById('btnCloseFiles')?.addEventListener('click', toggleFilesModal);
    document.getElementById('btnLogout')?.addEventListener('click', logout);

    // Chat input & controls
    document.getElementById('stopGenBtn')?.addEventListener('click', stopGeneration);
    document.getElementById('continueGenBtn')?.addEventListener('click', continueGeneration);
    document.getElementById('btnSendMsg')?.addEventListener('click', () => sendMessage());
    document.getElementById('chatAttachBtn')?.addEventListener('click', () => document.getElementById('chatMediaInput')?.click());
    document.getElementById('chatMediaInput')?.addEventListener('change', handleChatMediaSelect);

    const msgInput = document.getElementById('messageInput');
    if (msgInput) {
        msgInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendMessage();
            }
        });
        msgInput.addEventListener('input', () => {
            msgInput.style.height = 'auto';
            msgInput.style.height = Math.min(msgInput.scrollHeight, 220) + 'px';
        });
    }


    const inputBox = document.querySelector('.chat-input-box');
    if (inputBox) {
        inputBox.addEventListener('paste', (e) => {
            const items = e.clipboardData?.items;
            if (!items) return;
            const imgFiles = [];
            for (const item of items) {
                if (item.kind === 'file' && item.type.startsWith('image/')) {
                    const f = item.getAsFile();
                    if (f) imgFiles.push(f);
                }
            }
            if (imgFiles.length && attachImageFiles(imgFiles)) {
                e.preventDefault();
            }
        });

        inputBox.addEventListener('dragover', (e) => {
            const isMm = Boolean(document.getElementById('multimodalCheck')?.checked);
            if (!isMm || !hasPerm('chat.vision')) return;
            e.preventDefault();
            inputBox.classList.add('drag-over');
        });

        inputBox.addEventListener('dragleave', (e) => {
            if (!inputBox.contains(e.relatedTarget)) {
                inputBox.classList.remove('drag-over');
            }
        });

        inputBox.addEventListener('drop', (e) => {
            inputBox.classList.remove('drag-over');
            const files = e.dataTransfer?.files;
            if (files && files.length && attachImageFiles(files)) {
                e.preventDefault();
            }
        });
    }


    // Settings Modal Tabs
    ['llm', 'users', 'config', 'searxng', 'stats', 'updates'].forEach(tab => {
        document.getElementById(`modalTab_${tab}`)?.addEventListener('click', () => switchModalTab(tab));
    });


    // Presets & LLM controls
    document.getElementById('presetSelect')?.addEventListener('change', (e) => selectPreset(e.target.value));
    document.getElementById('presetProviderSelect')?.addEventListener('change', (e) => renderProviderFields(e.target.value, {}));
    document.getElementById('btnPresetNew')?.addEventListener('click', createNewPreset);
    document.getElementById('btnPresetSave')?.addEventListener('click', () => saveCurrentPreset(false));
    document.getElementById('btnPresetSaveAs')?.addEventListener('click', () => saveCurrentPreset(true));
    document.getElementById('btnPresetDelete')?.addEventListener('click', deletePreset);

    document.getElementById('multimodalCheck')?.addEventListener('change', toggleMultimodalUI);
    ['modelSelect', 'nglInput', 'ctxInput', 'threadsInput', 'faInput', 'extraArgsInput', 'mmprojInput'].forEach(id => {
        document.getElementById(id)?.addEventListener('input', updateCommandPreview);
        document.getElementById(id)?.addEventListener('change', updateCommandPreview);
    });

    document.getElementById('btnLlmStart')?.addEventListener('click', startLLM);
    document.getElementById('btnLlmStop')?.addEventListener('click', stopLLM);
    document.getElementById('btnLlmRestart')?.addEventListener('click', restartLLM);

    // Users & Permissions
    document.getElementById('btnNewUserForm')?.addEventListener('click', resetUserForm);
    document.getElementById('usrRoleInput')?.addEventListener('change', (e) => applyRoleTemplateToForm(e.target.value));
    document.getElementById('usrWsModeInput')?.addEventListener('change', toggleUserCustomWs);
    document.getElementById('btnSaveUser')?.addEventListener('click', () => saveUserAccount(false));
    document.getElementById('btnResetUserLimit')?.addEventListener('click', () => saveUserAccount(true));


    // Config & SearXNG
    document.getElementById('btnSaveConfig')?.addEventListener('click', () => saveAdminConfigSection('dynamicConfigContainer'));
    document.getElementById('btnSaveSearxng')?.addEventListener('click', () => saveAdminConfigSection('searxngConfigContainer'));
    document.getElementById('btnTestSearxng')?.addEventListener('click', testSearxngConnection);

    // Workspace File Manager
    document.getElementById('btnWsGoUp')?.addEventListener('click', wsGoUp);
    document.getElementById('btnWsNewFile')?.addEventListener('click', wsCreateFile);
    document.getElementById('btnWsNewFolder')?.addEventListener('click', wsCreateFolder);
    document.getElementById('btnWsUpload')?.addEventListener('click', () => document.getElementById('wsUploadInput')?.click());
    document.getElementById('wsUploadInput')?.addEventListener('change', wsUploadFiles);
    document.getElementById('wsSaveBtn')?.addEventListener('click', wsSaveFile);

    document.getElementById('llmModal')?.addEventListener('click', (e) => {
        if (e.target.id === 'llmModal') {
            toggleLLMPanel();
        }
    });
}

async function init() {
    initChatViewEvents();
    initChatStreamEvents();
    initWorkspaceEvents();
    initSettingsEvents();
    bindGlobalUI();

    await initLanguages();
    await loadSystemMeta();
    await Promise.all([loadMe(), loadChats(), loadModels(), updateLLMStatus()]);
    await loadPresets();
    updateCommandPreview();
    renderMessages();

    setInterval(updateLLMStatus, 2500);
    setInterval(() => {
        if (!document.hidden) loadChats();
    }, 5000);

    const savedChatId = new URLSearchParams(window.location.search).get('p');
    if (savedChatId) {
        await loadChat(savedChatId);
    }

    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && App.currentChatId && !App.isGenerating) {
            syncCurrentChatState();
        }
    });

    document.querySelector('.chat-main')?.addEventListener('click', (e) => {
        if (window.innerWidth <= 768 && !e.target.closest('.mobile-header')) {
            toggleSidebar(true);
        }
    });

    const syncViewportHeight = () => {
        if (window.innerWidth <= 768 && window.visualViewport) {
            const app = document.querySelector('.app-container');
            if (app) app.style.height = `${window.visualViewport.height}px`;
            window.scrollTo(0, 0);
        }
    };
    if (window.visualViewport) {
        window.visualViewport.addEventListener('resize', syncViewportHeight);
        window.visualViewport.addEventListener('scroll', syncViewportHeight);
    }
}

init();
