(() => {
    const tokenInput = document.querySelector("[data-reset-token]");
    const token = window.location.hash.slice(1);

    if (!tokenInput || !token) return;

    tokenInput.value = token;
    history.replaceState(null, "", window.location.pathname);
})();
