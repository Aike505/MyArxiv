/* Optional, read-only alphaXiv integration. No model, MCP, token or proxy.
 * Enable only after alphaXiv authorizes third-party display and the browser
 * endpoints are confirmed to allow this site's origin. */
(function () {
    "use strict";
    const ENABLE_INLINE_CONTENT = false; // Set true only with alphaXiv display permission.
    const API = "https://api.alphaxiv.org/papers/v3";
    const LANG = "en";
    const TTL = 24 * 60 * 60 * 1000;
    const cache = new Map();
    const pending = new Map();
    // The CI probe records only CORS metadata for one known paper.
    // A recent confirmed restriction is site-wide, not evidence of a missing overview.
    function knownCorsBlock() {
        const marker = document.querySelector('meta[name="alphaxiv-cors"]');
        if (location.origin !== "https://arxiv.zkkk123.cn" || !marker || marker.content !== "blocked") return false;
        const age = Date.now() - Date.parse(marker.dataset.checked || "");
        return Number.isFinite(age) && age >= -300000 && age < 36 * 60 * 60 * 1000;
    }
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
    async function getJSON(path, stage) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 3000);
        try {
            const response = await fetch(API + path, {method:"GET", credentials:"omit", signal:controller.signal});
            if (response.status === 404) return null;
            if (!response.ok) throw new Error(stage + ": HTTP " + response.status);
            try { return await response.json(); }
            catch (error) {
                if (controller.signal.aborted) throw error;
                throw new Error(stage + ": invalid JSON response");
            }
        } catch (error) {
            if (controller.signal.aborted) throw new Error(stage + ": request timed out (3s)");
            if (error instanceof TypeError) throw new Error(stage + ": browser blocked the request or network failed (check DevTools Console for CORS)");
            throw error;
        } finally { clearTimeout(timer); }
    }
    function loadOverview(id) {
        const key = id + ":" + LANG;
        const saved = cache.get(key);
        if (saved && Date.now() - saved.time < (saved.value.kind==="missing"?120000:TTL)) return Promise.resolve(saved.value);
        if (pending.has(key)) return pending.get(key);
        const task = (async () => {
            const meta = await getJSON("/legacy/" + id.split("/").map(encodeURIComponent).join("/"), "Paper lookup");
            if (!meta) return {kind:"unindexed"};
            const version = versionId(meta);
            // Check availability, never request generation or poll.
            const data = await getJSON("/" + version + "/overview/status", "Overview status");
            let result;
            if (!data) result={kind:"missing"};
            else {
                const state=String(data.state||"").trim().toLowerCase();
                if (["done","complete","completed","success","succeeded","ready","finished"].includes(state)) {
                    if (!ENABLE_INLINE_CONTENT) result={kind:"available"};
                    else {
                        const payload=await getJSON("/"+version+"/overview/"+LANG, "Overview content");
                        if(!payload) result={kind:"missing"};
                        else if(typeof payload.overview!=="string")throw Error("Unsupported overview format");
                        else if(!payload.overview.trim())result={kind:"missing"};
                        else if(payload.overview.length>500000)throw Error("Overview exceeds size limit");
                        else result={kind:"content",markdown:payload.overview.trim()};
                    }
                } else if (["pending","queued","processing","running","extracting","generating","in_progress","in-progress","requested"].includes(state)) result={kind:"pending"};
                else if (["not_found","missing","not_started"].includes(state)) result={kind:"missing"};
                else if (["failed","error","cancelled"].includes(state)) result={kind:"failed"};
                else result={kind:"unknown"};
            }
            if(cache.size>=100)cache.delete(cache.keys().next().value);
            if(["missing","available","content"].includes(result.kind)) cache.set(key,{time:Date.now(),value:result});
            return result;
        })().finally(()=>pending.delete(key));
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
        if (window.myarxivMath) window.myarxivMath(target);
    }
    function init(reading) {
        if (reading.dataset.initialized) return;
        reading.dataset.initialized="1";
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
            if (knownCorsBlock()) {
                status.textContent="Cross-origin access blocked (CORS). alphaXiv does not allow MyArxiv to read its API responses. Overview availability for this paper is unknown; open the alphaXiv icon to check.";
                status.dataset.state="cors-blocked";
                retry.hidden=true;
                abstract.hidden=false;
                return;
            }
            busy=true; retry.hidden=true; status.textContent="Checking existing overview…";
            status.dataset.state="checking";
            panel.setAttribute("aria-busy","true");
            try {
                const result=await loadOverview(id);
                const messages={
                    unindexed:"Paper not indexed by alphaXiv yet.",
                    missing:"No existing AI Overview reported by alphaXiv (status endpoint returned missing/not found).",
                    pending:"Overview is not ready yet. No generation or polling started.",
                    unknown:"alphaXiv returned an unrecognized overview status.",
                    failed:"alphaXiv reports that overview generation failed. No new generation was requested.",
                    available:"AI Overview exists. Open the alphaXiv icon to read it; inline display requires permission."
                };
                status.dataset.state=result.kind;
                if(result.kind==="content"){
                    renderMarkdown(result.markdown,content);
                    loaded=true;status.textContent="Existing overview · Provided by alphaXiv";
                } else {
                    status.textContent=messages[result.kind];
                    retry.hidden=false;
                    if(result.kind!=="available") abstract.hidden=false;
                }
             } catch (error) {
                status.dataset.state="request-error";
                status.textContent="Could not check alphaXiv — " + (error instanceof Error ? error.message : "unknown error") + ". Overview availability is unknown; use the alphaXiv icon.";
                abstract.hidden=false;
                console.warn("MyArxiv alphaXiv check failed:", id, error);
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
    window.myarxivInitPaper=init;
})();
