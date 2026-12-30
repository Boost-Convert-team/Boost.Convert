(() => {
    const tokenInput = document.querySelector("[data-reset-token]");
    const languageForm = document.querySelector(".language-switcher");
    const token = window.location.hash.slice(1) || tokenInput?.value;

    if (!tokenInput || !token) return;

    tokenInput.value = token;

    if (languageForm) {
        languageForm.action = `${languageForm.action}#${token}`;
    }

    history.replaceState(null, "", window.location.pathname);
})();
