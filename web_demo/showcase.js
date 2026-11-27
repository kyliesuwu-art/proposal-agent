() => {
    function displayLocation(focusTarget) {
        const target = document.getElementById(location.hash.slice(1));
        const selected = target?.matches(".source-entry") ? target : document.querySelector(".source-entry.is-default");
        for (const entry of document.querySelectorAll(".source-entry")) {
            entry.classList.toggle("is-active", entry === selected);
        }
        if (target && focusTarget) {
            target.scrollIntoView({ block: "nearest" });
            target.focus({ preventScroll: true });
        }
    }

    document.addEventListener("click", (event) => {
        const link = event.target.closest("a[href^='#']");
        const hash = link?.getAttribute("href");
        if (!hash || !/^#(?:source-[a-z-]+-\d+|case-findings|full-proposal)$/.test(hash)) return;
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        event.stopPropagation();
        if (location.hash !== hash) history.pushState(null, "", hash);
        displayLocation(true);
    }, true);

    window.addEventListener("popstate", () => displayLocation(true));
    window.addEventListener("hashchange", () => displayLocation(true));
    displayLocation(Boolean(location.hash));
}
