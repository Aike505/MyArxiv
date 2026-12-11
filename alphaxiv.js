/* MyArxiv: lazy same-origin snapshot reader. No direct alphaXiv API calls. */
(function () {
    "use strict";
    let indexTask;
    const states = new Set(["available","missing","unindexed","pending","failed","unknown","error"]);
    async function getStatic(path) {
        const controller = new AbortController();
        const timeout = setTimeout(()=>controller.abort(), 4000);
        try {
            const url = new URL(path, location.href);
            if (url.origin !== location.origin) throw Error("Invalid static origin");
            const response = await fetch(url, {signal:controller.signal, cache:"no-cache"});
            if (!response.ok) throw Error("Static HTTP "+response.status);
            return await response.json();
        } finally { clearTimeout(timeout); }
    }
    function statusIndex() {
        if (!indexTask) indexTask=getStatic("overview/status.json").then(data=>{
            if(data?.schema!==1 || !data.papers || typeof data.papers!=="object")throw Error("Invalid status index");
            return data;
        }).catch(error=>{indexTask=null;throw error;});
        return indexTask;
    }
    async function loadOverview(id) {
        const index=await statusIndex();
        const entry=Object.prototype.hasOwnProperty.call(index.papers,id)?index.papers[id]:null;
        if(!entry)return {kind:"unchecked",builtAt:index.built_at, coverage:index.counts, candidates:index.candidates, scope:index.scope, stopReason:index.stop_reason};
        if(!states.has(entry.state))return {kind:"unknown",checkedAt:entry.checked_at};
        const result={kind:entry.state,checkedAt:entry.checked_at,lastError:entry.last_error,error:entry.error,contentError:entry.content_error,publicationEnabled:index.content_publication_enabled===true};
        if(entry.state!=="available" || !entry.content_file || index.content_publication_enabled!==true)return result;
        const expected="content/"+id.replace("/","_")+".json";
        if(entry.content_file!==expected)return {...result,contentError:"invalid content file"};
        try{
            const data=await getStatic("overview/"+expected);
            if(data.paper_id!==id || data.version_id!==entry.version_id || typeof data.markdown!=="string" || !data.markdown.trim() || data.markdown.length>500000)throw Error("Invalid content file");
            return {...result,kind:"content",markdown:data.markdown};
        }catch(error){return {...result,contentError:"local content file unavailable"};}
    }
    function paperId(value) {
        try {
            const u = new URL(value);
            if (!["arxiv.org", "www.arxiv.org", "export.arxiv.org"].includes(u.hostname)) return null;
            const id = decodeURIComponent(u.pathname.replace(/^\/(?:abs|pdf)\//, "").replace(/\.pdf$/, ""));
            return /^(?:\d{4}\.\d{4,5}|[a-zA-Z][a-zA-Z.-]*\/\d{7})(?:v\d+)?$/.test(id) ? id : null;
        } catch (_) { return null; }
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
            busy=true; retry.hidden=true; status.textContent="Loading saved overview status…";
            status.dataset.state="checking";
            panel.setAttribute("aria-busy","true");
            try {
                const result=await loadOverview(id);
                const messages={
                    unchecked:"Not checked yet. This paper has no saved status; open alphaXiv or request a priority refresh in GitHub Actions.",
                    unindexed:"Paper was not indexed by alphaXiv at the last check.",
                    missing:"No existing AI Overview at the last check.",
                    pending:"Overview was not ready at the last check. No generation was requested.",
                    unknown:"alphaXiv returned an unrecognized status.",
                    failed:"alphaXiv reported overview generation failed.",
                    error:"The last alphaXiv status check failed; availability is unknown.",
                    available:"AI Overview is available on alphaXiv. Use the source icon to read it."
                };
                status.dataset.state=result.kind;
                if(result.kind==="content"){
                    renderMarkdown(result.markdown,content);
                    loaded=true;status.textContent="Existing overview · Provided by alphaXiv";
                } else {
                    status.textContent=messages[result.kind];
                    retry.hidden=true;
                    abstract.hidden=false;
                }
                const checked=result.checkedAt||result.builtAt;
                if(checked && Number.isFinite(Date.parse(checked)))status.textContent+=" Last snapshot: "+new Date(checked).toLocaleString()+".";
                if(result.kind==="unchecked" && Number.isInteger(result.candidates) && Number.isInteger(result.coverage?.unchecked)) {
                    status.textContent+=" Coverage: "+(result.candidates-result.coverage.unchecked)+"/"+result.candidates+".";
                    if(result.stopReason)status.textContent+=" Last scan stopped: "+result.stopReason+".";
                }
                if(result.lastError)status.textContent+=" Latest refresh failed; showing last known status.";
                if(result.contentError)status.textContent+=" Inline content unavailable.";
                else if(result.kind==="available")status.textContent+=result.publicationEnabled?" Inline content has not been cached yet.":" Inline content publication is not active.";
                if(result.error)status.textContent+=" ("+result.error+")";
             } catch (error) {
                status.dataset.state="request-error";
                status.textContent="Could not load the local Overview status index. Availability is unknown; use the alphaXiv icon.";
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
