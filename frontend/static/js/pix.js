(function () {
    const CHECK_INTERVAL_MS = 5000;
    const COPIED_LABEL_MS = 2500;

    const card = document.querySelector("[data-pix]");

    if (!card) return;

    const code = card.querySelector("[data-pix-code]");
    const copyButton = card.querySelector("[data-pix-copy]");
    const copyLabel = copyButton.textContent;

    copyButton.addEventListener("click", async () => {
        await copyCode();

        copyButton.textContent = "Código copiado";
        window.setTimeout(() => {
            copyButton.textContent = copyLabel;
        }, COPIED_LABEL_MS);
    });

    code.addEventListener("focus", () => code.select());

    document.addEventListener("visibilitychange", checkPayment);
    window.setInterval(checkPayment, CHECK_INTERVAL_MS);

    async function copyCode() {
        try {
            await navigator.clipboard.writeText(code.value);
        } catch {
            code.select();
            document.execCommand("copy");
        }
    }

    async function checkPayment() {
        if (document.hidden) return;

        try {
            const response = await fetch(card.dataset.statusUrl, { headers: { Accept: "application/json" } });

            if (!response.ok) return;

            const { waiting } = await response.json();

            if (!waiting) window.location.reload();
        } catch {
            return;
        }
    }
})();
