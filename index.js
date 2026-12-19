/* MyArxiv: load categories and paper bodies only when opened. */
(function () {
    "use strict";
    const categoryTasks = new WeakMap();
    let mathTask;
    window.myarxivMath = async function (el) {
        if (!el || el.dataset.mathDone || ! /[$\\]/.test(el.textContent)) return;
        if (!mathTask) {
            const css = document.createElement("link");
            css.rel = "stylesheet"; css.href = "https://cdn.jsdelivr.net/npm/katex@0.15.1/dist/katex.min.css";
            css.integrity = "sha384-R4558gYOUz8mP9YWpZJjofhk+zx0AS11p36HnD2ZKj/6JR5z27gSSULCNHIRReVs"; css.crossOrigin="anonymous";
            document.head.append(css);
            function script(url, integrity) {
                return new Promise((resolve,reject) => {
                    const s=document.createElement("script"); s.src=url; s.integrity=integrity; s.crossOrigin="anonymous";
                    s.onload=resolve; s.onerror=reject; document.head.append(s);
                });
            }
            mathTask=script("https://cdn.jsdelivr.net/npm/katex@0.15.1/dist/katex.min.js","sha384-z1fJDqw8ZApjGO3/unPWUPsIymfsJmyrDVWC8Tv/a1HeOtGmkwNd/7xUS0Xcnvsx")
                .then(()=>script("https://cdn.jsdelivr.net/npm/katex@0.15.1/dist/contrib/auto-render.min.js","sha384-+XBljXPPiv+OzfbB3cVmLHf4hdUFHlWNZN5spNQ7rmHTXpd7WvJum6fIACpNNfIR"))
                .catch(()=>{mathTask=null;});
        }
        await mathTask;
        if (typeof window.renderMathInElement === "function" && !el.dataset.mathDone) {
            window.renderMathInElement(el,{delimiters:[{left:"$$",right:"$$",display:true},{left:"$",right:"$",display:false},{left:"\\(",right:"\\)",display:false},{left:"\\[",right:"\\]",display:true}],throwOnError:false,trust:false});
            el.dataset.mathDone="1";
        }
    };
    async function loadCategory(details) {
        const panel=details.querySelector(":scope > .category-content");
        if (!panel || panel.dataset.loaded) return;
        if (categoryTasks.has(panel)) return categoryTasks.get(panel);
        panel.textContent="Loading papers…";
        const task=(async()=>{
            try {
                const url=new URL(panel.dataset.src,location.href);
                if(url.origin!==location.origin || !/\/categories\/[a-f0-9]{24}\.html$/.test(url.pathname))throw Error("Invalid fragment");
                const controller=new AbortController();
                const timer=setTimeout(()=>controller.abort(),8000);
                let body;
                try {
                    const response=await fetch(url,{signal:controller.signal});
                    if(!response.ok)throw Error("HTTP "+response.status);
                    body=await response.text();
                } finally {clearTimeout(timer);}
                const template=document.createElement("template");
                template.innerHTML=body; // same-origin, build-generated category fragment
                panel.replaceChildren(template.content);
                panel.dataset.loaded="1";
            } catch (_) {
                const button=document.createElement("button");button.type="button";button.className="category-retry";button.textContent="Unable to load papers. Retry";
                panel.replaceChildren(button);
            }
        })().finally(()=>categoryTasks.delete(panel));
        categoryTasks.set(panel,task);
        return task;
    }
    function openPaper(details) {
        const tpl=details.querySelector(":scope > .paper-body-template");
        if(tpl){tpl.replaceWith(tpl.content.cloneNode(true));}
        const reading=details.querySelector(".paper-reading");
        if(reading && typeof window.myarxivInitPaper==="function")window.myarxivInitPaper(reading);
        const abs=details.querySelector(".reading-abstract");
        if(abs)window.myarxivMath(abs);
    }
    document.addEventListener("toggle",event=>{
        const el=event.target;
        if(!(el instanceof HTMLDetailsElement)||!el.open)return;
        if(el.matches(".feed-category"))loadCategory(el);
        else if(el.matches(".article-expander"))openPaper(el);
    },true);
    document.addEventListener("click",event=>{
        const button=event.target.closest(".category-retry");
        if(button)loadCategory(button.closest(".feed-category"));
    });
    // Bulk toggle only category headers, never expand every paper or issue overview requests.
    let expanded=false;
    document.addEventListener("keydown",e=>{
        if(e.altKey&&!e.ctrlKey&&!e.metaKey&&e.key.toLowerCase()==="t"){
            e.preventDefault();expanded=!expanded;
            document.querySelectorAll(".feed-category").forEach(d=>{d.open=expanded;});
        }
    });
    const theme=document.querySelector('.theme-switch input[type="checkbox"]');
    function apply(light){
        document.documentElement.setAttribute("data-theme",light?"light":"dark");
        document.getElementById("theme-icon").className=light?"ri-sun-line":"ri-moon-line";
    }
    if(theme){
        try{theme.checked=localStorage.getItem("theme")==="light";}catch(_){}
        apply(theme.checked);
        theme.addEventListener("change",()=>{apply(theme.checked);try{localStorage.setItem("theme",theme.checked?"light":"dark");}catch(_){}});
    }
})();
