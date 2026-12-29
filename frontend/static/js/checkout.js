(() => {
    const { translate } = window.BoostI18n;
    const CHECK_INTERVAL_MS = 3000;
    const MAX_WAIT_MS = 60 * 60 * 1000;
    const dialog = document.querySelector("[data-checkout-waiting]");

    if (!dialog) {
        return;
    }

    let checkout = null;
    let paymentTab = null;
    let nextCheck = 0;
    let startedAt = 0;

    document.querySelectorAll("[data-checkout-form]").forEach((form) => {
        form.addEventListener("submit", openInNewTab);
    });
    dialog.querySelector("[data-checkout-reopen]").addEventListener("click", showPaymentTab);
    dialog.querySelector("[data-checkout-cancel]").addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", stopWaiting);
    document.addEventListener("visibilitychange", checkWhenVisible);

    async function openInNewTab(event) {
        const form = event.currentTarget;
        const tab = window.open("", "_blank");

        if (!tab) {
            return;
        }

        event.preventDefault();
        tab.document.title = translate("Abrindo o Mercado Pago");
        paymentTab = tab;

        try {
            checkout = await requestCheckout(form);
        } catch {
            tab.close();
            form.submit();
            return;
        }

        tab.location.replace(checkout.checkoutUrl);
        startedAt = Date.now();
        dialog.showModal();
        scheduleCheck();
    }

    async function requestCheckout(form) {
        const response = await fetch(form.action, {
            method: "POST",
            headers: { Accept: "application/json" },
            body: new FormData(form),
        });

        if (!response.ok) {
            throw new Error(`Checkout refused: ${response.status}`);
        }

        return response.json();
    }

    function scheduleCheck() {
        window.clearTimeout(nextCheck);

        if (checkout && Date.now() - startedAt < MAX_WAIT_MS) {
            nextCheck = window.setTimeout(checkPayment, CHECK_INTERVAL_MS);
        }
    }

    async function checkPayment() {
        const waitingFor = checkout;
        const status = await readStatus(waitingFor.statusUrl);

        if (checkout !== waitingFor) {
            return;
        }

        if (status?.paid) {
            finish(status.nextUrl);
            return;
        }

        scheduleCheck();
    }

    async function readStatus(url) {
        try {
            const response = await fetch(url, { headers: { Accept: "application/json" } });

            return response.ok ? await response.json() : null;
        } catch {
            return null;
        }
    }

    function finish(nextUrl) {
        stopWaiting();
        paymentTab?.close();
        window.location.assign(nextUrl);
    }

    function checkWhenVisible() {
        if (document.visibilityState === "visible" && checkout) {
            window.clearTimeout(nextCheck);
            checkPayment();
        }
    }

    function showPaymentTab() {
        if (paymentTab && !paymentTab.closed) {
            paymentTab.focus();
            return;
        }

        paymentTab = window.open(checkout.checkoutUrl, "_blank");
    }

    function stopWaiting() {
        window.clearTimeout(nextCheck);
        checkout = null;
    }
})();
