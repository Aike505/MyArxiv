/* Optional, read-only alphaXiv integration. No model, MCP, token or proxy.
 * Enable only after alphaXiv authorizes third-party display and the browser
 * endpoints are confirmed to allow this site's origin. */
(function () {
    "use strict";
    const ENABLE_REMOTE_OVERVIEW = false;
    const API = "https://api.alphaxiv.org/papers/v3";
    const LANG = "en";
    const TTL = 24 * 60 * 60 * 1000;
    const cache = new Map();
    const pending = new Map();
    function paperId(value) {
        try {
            const u = new URL(value);
            if (!["arxiv.org", "www.arxiv.org", "export.arxiv.org"].includes(u.hostname)) return null;
            const id = decodeURIComponent(u.pathname.replace(/^\/(?:abs|pdf)\//, "").replace(/\.pdf$/, ""));
            return /^(?:\d{4}\.\d{4,5}|[a-zA-Z][a-zA-Z.-]*\/\d{7})(?:v\d+)?$/.test(id) ? id : null;
        } catch (_) { return null; }
    }
    function versionId(data) {
        const id = data?.paper?.paper_version?.id;
        if (typeof id !== "string" || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id))
            throw new Error("Unsupported paper metadata format");
        return id;
    }
    async function getJSON(path) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 15000);
        try {
            const response = await fetch(API + path, {method:"GET", credentials:"omit", signal:controller.signal});
            if (response.status === 404) return null;
            if (!response.ok) throw new Error("HTTP " + response.status);
            return await response.json();
        } finally { clearTimeout(timer); }
    }
    function loadOverview(id) {
        const key = id + ":" + LANG;
        const saved = cache.get(key);
        if (saved && Date.now() - saved.time < TTL) return Promise.resolve(saved.value);
        if (pending.has(key)) return pending.get(key);
        const task = (async () => {
            const meta = await getJSON("/legacy/" + id.split("/").map(encodeURIComponent).join("/"));
            if (!meta) return null;
            const data = await getJSON("/" + versionId(meta) + "/overview/" + LANG);
            if (!data) return null;
            if (typeof data.overview !== "string") throw new Error("Unsupported overview format");
            const markdown = data.overview.trim();
            if (!markdown) return null;
            if (markdown.length > 500000) throw new Error("Overview exceeds size limit");
            if (cache.size >= 100) cache.delete(cache.keys().next().value);
            cache.set(key, {time:Date.now(),value:markdown});
            return markdown;
        })().finally(() => pending.delete(key));
        pending.set(key,task);
        return task;
    }
    // Render plain Markdown as DOM nodes rather than injecting remote HTML.
    // The deliberately limited syntax covers headings, lists, fenced code,
    // emphasis, links, inline images and KaTeX delimiters.
    function safeUrl(value, image) {
        try {
            const u = new URL(value, "https://www.alphaxiv.org/");
            if (u.protocol !== "https:" || u.username || u.password) return null;
            if (image && !["paper-assets.alphaxiv.org","pdfs.assets.alphaxiv.org","www.alphaxiv.org","alphaxiv.org"].includes(u.hostname)) return null;
            return u.href;
        } catch (_) { return null; }
    }
    function inline(parent, text) {
        const re = /(!?)\[([^\]\n]*)\]\(([^\s)]+)\)|\*\*([^*\n]+)\*\*|`([^`\n]+)`/g;
        let start = 0;
        for (const m of text.matchAll(re)) {
            parent.append(document.createTextNode(text.slice(start, m.index)));
            if (m[4] || m[5]) {
                const el = document.createElement(m[4] ? "strong" : "code");
                el.textContent = m[4] || m[5]; parent.append(el);
            } else {
                const src = safeUrl(m[3], Boolean(m[1]));
                if (src && m[1]) {
                    const img = document.createElement("img");
                    img.src = src; img.alt = m[2]; img.loading = "lazy"; img.decoding = "async"; img.referrerPolicy = "no-referrer";
                    parent.append(img);
                } else if (src) {
                    // Keep only the two paper source links as external navigation.
                    parent.append(document.createTextNode(m[2]));
                } else parent.append(document.createTextNode(m[2]));
            }
            start = m.index + m[0].length;
        }
        parent.append(document.createTextNode(text.slice(start)));
    }
    function renderMarkdown(markdown, target) {
        const frag = document.createDocumentFragment();
        let list = null, code = null, math = null;
        for (const line of markdown.replace(/\r\n/g,"\n").split("\n")) {
            if (/^\s*```/.test(line)) {
                if (code) { code = null; } else {
                    const pre = document.createElement("pre");
                    code = document.createElement("code"); pre.append(code); frag.append(pre);
                }
                list = null; continue;
            }
            if (code) { code.append(document.createTextNode(line+"\n")); continue; }
            if (math) { math.textContent += "\n"+line; if (line.includes("$$")) math=null; continue; }
            if (line.trim().startsWith("$$") && line.trim().indexOf("$$",2) < 0) {
                math=document.createElement("p"); math.textContent=line; frag.append(math); continue;
            }
            if (!line.trim()) { list=null; continue; }
            const h = line.match(/^(#{1,6})\s+(.+)/);
            const li = line.match(/^\s*([-*+] |\d+\. )(.+)/);
            if (li) {
                const type = /\d/.test(li[1][0]) ? "ol" : "ul";
                if (!list || list.localName !== type) { list=document.createElement(type); frag.append(list); }
                const el=document.createElement("li"); inline(el,li[2]); list.append(el);
            } else {
                list=null;
                const el=document.createElement(h ? "h"+Math.min(h[1].length+2,6) : "p");
                inline(el,h ? h[2] : line); frag.append(el);
            }
        }
        target.replaceChildren(frag);
        if (typeof window.renderMathInElement === "function") {
            window.renderMathInElement(target,{delimiters:[{left:"$$",right:"$$",display:true},{left:"$",right:"$",display:false},{left:"\\(",right:"\\)",display:false},{left:"\\[",right:"\\]",display:true}],throwOnError:false,trust:false});
        }
    }
    function init(reading) {
        const id = paperId(reading.dataset.arxiv);
        const source = reading.closest(".article-expander")?.querySelector(".alphaxiv-source");
        if (id && source) { source.href="https://www.alphaxiv.org/abs/"+id; source.hidden=false; }
        const abstract=reading.querySelector(".reading-abstract");
        const panel=reading.querySelector(".reading-overview");
        const status=panel.querySelector(".overview-status");
        const content=panel.querySelector(".overview-content");
        const retry=panel.querySelector(".overview-retry");
        const tabs=reading.querySelectorAll(".reading-tab");
        let busy=false, loaded=false;
        async function showOverview() {
            if (busy || loaded) return;
            if (!id) { status.textContent="No valid arXiv ID for this paper."; return; }
            if (!ENABLE_REMOTE_OVERVIEW) {
                status.textContent="Inline Overview is pending alphaXiv API/display authorization. Use the alphaXiv link above to read the existing overview.";
                return;
            }
            busy=true; retry.hidden=true; status.textContent="Loading existing overview…";
            panel.setAttribute("aria-busy","true");
            try {
                const markdown=await loadOverview(id);
                if (!markdown) {
                    status.textContent="No existing English overview is available. No new overview was generated.";
                    retry.hidden=false; return;
                }
                renderMarkdown(markdown,content);
                loaded=true; status.textContent="Existing overview · Provided by alphaXiv";
            } catch (_) {
                status.textContent="Overview unavailable (network, API or cross-origin restriction). The original abstract and alphaXiv link remain available.";
                retry.hidden=false;
            } finally { busy=false; panel.removeAttribute("aria-busy"); }
        }
        function select(mode) {
            const overview=mode==="overview";
            abstract.hidden=overview; panel.hidden=!overview;
            tabs.forEach(t=>t.setAttribute("aria-pressed",String(t.dataset.reading===mode)));
            if (overview) showOverview();
        }
        tabs.forEach(t=>t.addEventListener("click",()=>select(t.dataset.reading)));
        retry.addEventListener("click",showOverview);
    }
    document.querySelectorAll(".paper-reading").forEach(init);
})();
