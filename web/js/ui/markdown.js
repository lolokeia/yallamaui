import { escapeHtml } from '../core/state.js';
import { t } from '../core/i18n.js';

let _widgetCounter = 0;

// Safe postMessage listener for sandboxed WIDGET / @inline iframes
window.addEventListener('message', (e) => {
    const data = e.data;
    if (!data || data.type !== 'yallama_widget_height' || !data.id) return;
    const frame = document.getElementById(String(data.id));
    if (frame && Number(data.height) > 10) {
        frame.style.height = `${Math.min(720, Math.ceil(Number(data.height)) + 8)}px`;
    }
});

function injectWidgetResizer(htmlCode, frameId) {
    const script = `<script>
(function(){
  var id=${JSON.stringify(frameId)};
  function send(){
    var h=Math.max(document.body?document.body.scrollHeight:0,document.documentElement?document.documentElement.scrollHeight:0);
    parent.postMessage({type:'yallama_widget_height',id:id,height:h},'*');
  }
  window.addEventListener('load',send);
  new ResizeObserver(send).observe(document.documentElement);
  setTimeout(send,60);
})();
<\/script>`;
    return htmlCode.includes('</body>') ? htmlCode.replace('</body>', script + '</body>') : htmlCode + script;
}

export function toggleHtmlBlockPreview(btn) {
    const wrap = btn.closest('.code-wrapper');
    let frame = wrap.querySelector('iframe');
    const pre = wrap.querySelector('pre');
    if (!frame) {
        const code = pre.querySelector('code')?.textContent || '';
        frame = document.createElement('iframe');
        frame.setAttribute('sandbox', 'allow-scripts allow-forms');
        frame.style.cssText = 'width:100%; height:420px; border:none; display:block; background:#15171a;';
        frame.srcdoc = code;
        pre.insertAdjacentElement('afterend', frame);
        pre.style.display = 'none';
        btn.innerHTML = '&lt;/&gt; Code';
    } else {
        const showCode = pre.style.display === 'none';
        pre.style.display = showCode ? 'block' : 'none';
        frame.style.display = showCode ? 'none' : 'block';
        btn.innerHTML = showCode ? '<i class="fi-filled fi-play"></i> Preview' : '&lt;/&gt; Code';
    }
}

export function parseMarkdownTables(text) {
    const lines = text.split('\n').map(l => l.replace(/\r$/, ''));
    const out = [];
    let i = 0;
    while (i < lines.length) {
        const cur = lines[i];
        const next = lines[i + 1] || '';
        const isRow = (s) => s.trim().startsWith('|') && s.trim().endsWith('|');
        const isSep = (s) => isRow(s) && /^[\s|:-]+$/.test(s.trim()) && s.includes('-');
        if (isRow(cur) && isSep(next)) {
            const splitRow = (line) => line.trim().slice(1, -1).split('|').map(c => c.trim());
            const headers = splitRow(cur);
            const aligns = splitRow(next).map(sep => {
                if (sep.startsWith(':') && sep.endsWith(':')) return 'center';
                if (sep.endsWith(':')) return 'right';
                return 'left';
            });
            const thead = '<thead><tr>' + headers.map((h, idx) =>
                `<th style="text-align:${aligns[idx] || 'left'}">${h}</th>`
            ).join('') + '</tr></thead>';
            i += 2;
            const rows = [];
            while (i < lines.length && isRow(lines[i])) {
                const cells = splitRow(lines[i]);
                rows.push('<tr>' + headers.map((_, idx) =>
                    `<td style="text-align:${aligns[idx] || 'left'}">${cells[idx] ?? ''}</td>`
                ).join('') + '</tr>');
                i++;
            }
            out.push(`<div class="md-table-wrap"><table class="md-table">${thead}<tbody>${rows.join('')}</tbody></table></div>`);
        } else {
            out.push(cur);
            i++;
        }
    }
    return out.join('\n');
}
export function markdownToHtml(md) {
    const raw = String(md ?? '').replace(/\\n(?![a-zA-Z])/g, '\n');
    const parts = raw.split('```');
    const out = [];
    for (let i = 0; i < parts.length; i++) {
        if (i % 2 === 1) {
            const block = parts[i];
            const nlIdx = block.indexOf('\n');
            let lang = 'TEXT', code = block;
            if (nlIdx !== -1) {
                const firstLine = block.slice(0, nlIdx).trim();
                if (firstLine && firstLine.length <= 20 && !firstLine.includes(' ')) {
                    lang = firstLine.toUpperCase();
                    code = block.slice(nlIdx + 1);
                } else {
                    code = block.startsWith('\n') ? block.slice(1) : block;
                }
            }
            code = code.replace(/\r?\n$/, '');
            const escapedCode = escapeHtml(code);

            if (lang === 'WIDGET') {
                const fid = `yl_w_${++_widgetCounter}`;
                const safeSrcDoc = escapeHtml(injectWidgetResizer(code, fid));
                out.push(`<iframe id="${fid}" srcdoc="${safeSrcDoc}" sandbox="allow-scripts allow-forms" allowtransparency="true" style="width:100%; height:64px; border:none; background:transparent; display:block; overflow:hidden; margin:6px 0; transition:height 0.2s ease;"></iframe>`);
                continue;
            }

            if (lang === 'APP') {
                const safeSrcDoc = escapeHtml(code);
                out.push(`
                    <div class="embed-app-box">
                        <div class="code-bar">
                            <span><i class="fi-filled fi-window_play"></i> Interactive App</span>
                            <div style="display:flex; gap:6px;">
                                <button type="button" class="code-copy-btn" data-action="toggle-app">&lt;/&gt; Code</button>
                                <button type="button" class="code-copy-btn" data-action="reload-app"><i class="fi fi-arrow_clockwise"></i></button>
                                <button type="button" class="code-copy-btn" data-action="copy-code"><i class="fi-filled fi-copy"></i> ${escapeHtml(t('copy'))}</button>
                            </div>
                        </div>
                        <iframe srcdoc="${safeSrcDoc}" sandbox="allow-scripts allow-forms" style="width:100%; height:440px; border:none; display:block; background:#15171a;"></iframe>
                        <pre style="display:none; margin:0; padding:12px; overflow-x:auto;"><code>${escapedCode}</code></pre>
                    </div>`);
                continue;
            }

            const previewBtn = (lang === 'HTML' || lang === 'HTM')
                ? `<button type="button" class="code-copy-btn" data-action="preview-html"><i class="fi-filled fi-play"></i> Preview</button>`
                : '';
            const bar = `<div class="code-bar"><span>${escapeHtml(lang)}</span><div style="display:flex; gap:6px;">${previewBtn}<button type="button" class="code-copy-btn" data-action="copy-code"><i class="fi-filled fi-copy"></i> ${escapeHtml(t('copy'))}</button></div></div>`;
            out.push(`<div class="code-wrapper">${bar}<pre><code>${escapedCode}</code></pre>${bar}</div>`);
        } else {
            let txt = escapeHtml(parts[i]);
            txt = parseMarkdownTables(txt);

            txt = txt.replace(/@inline\(([^)]+\.html)\)/gi, (_, url) => {
                const safeUrl = url.replace(/&#x2F;|&#47;/gi, '/').trim();
                if (!safeUrl.startsWith('/files/')) return _;
                return `<iframe src="${safeUrl}" sandbox="allow-scripts allow-forms" allowtransparency="true" style="width:100%; height:72px; border:none; background:transparent; display:block; overflow:hidden; margin:6px 0;"></iframe>`;
            });

            txt = txt.replace(/@\[(\d*)\]\((\/files\/[^)]+\.html)\)/gi, (_, h, url) => {
                const height = Math.min(800, Math.max(220, parseInt(h, 10) || 420));
                const safeUrl = url.trim();
                return `
                    <div class="embed-app-box">
                        <div class="code-bar">
                            <span><i class="fi-filled fi-window_play"></i> ${safeUrl}</span>
                            <div style="display:flex; gap:6px;">
                                <button type="button" class="code-copy-btn" data-action="reload-file-app"><i class="fi fi-text_align_justify"></i></button>
                                <a href="${safeUrl}" target="_blank" rel="noopener" class="code-copy-btn" style="text-decoration:none;">↗</a>
                            </div>
                        </div>
                        <iframe src="${safeUrl}" sandbox="allow-scripts allow-forms" style="width:100%; height:${height}px; border:none; display:block; background:#fff;"></iframe>
                    </div>`;
            });

            txt = txt.replace(/\[([^\]]+)\]\(((?:https?:\/\/|\/files\/)[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
            txt = txt.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_, alt, url) => {
                let src = url.trim();
                if (!src.startsWith('http') && !src.startsWith('/files/')) src = '/files/' + src.replace(/^\/+/, '');
                return `<img src="${src}" alt="${alt}">`;
            });
            txt = txt
                .replace(/^### (.*)$/gm, '<h3>$1</h3>')
                .replace(/^## (.*)$/gm, '<h2>$1</h2>')
                .replace(/^# (.*)$/gm, '<h1>$1</h1>')
                .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
                .replace(/\*([^*]+)\*/g, '<em>$1</em>')
                .replace(/`([^`\n]+)`/g, '<code>$1</code>')
                .replace(/\n/g, '<br>');
            out.push(txt);
        }
    }
    return out.join('');
}
