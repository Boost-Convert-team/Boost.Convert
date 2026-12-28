(() => {
    const { translate } = window.BoostI18n;
    const amount = new Intl.NumberFormat(document.documentElement.lang, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

    document.querySelectorAll("[data-team-form]").forEach(watchTotal);
    document.querySelectorAll("[data-copy-link]").forEach((button) => {
        button.addEventListener("click", () => copyLink(button));
    });

    function watchTotal(form) {
        const pricing = JSON.parse(form.dataset.pricing);
        const total = form.querySelector("[data-team-total]");
        const showTotal = () => {
            total.textContent = form.checkValidity() ? `R$\u00a0${amount.format(calculateTotal(form, pricing))}` : "";
        };

        form.addEventListener("input", showTotal);
        showTotal();
    }

    function calculateTotal(form, pricing) {
        const seats = Number(form.elements.seats.value);
        const months = form.elements.cycle.value === "anual" ? pricing.monthsPerYear : 1;
        const [, monthlyPrice] = pricing.tiers.findLast(([firstSeat]) => seats >= firstSeat);

        return seats * monthlyPrice * months;
    }

    async function copyLink(button) {
        try {
            await navigator.clipboard.writeText(button.dataset.copyLink);
            button.textContent = translate("Link copiado");
        } catch {
            window.prompt(translate("Copie o link:"), button.dataset.copyLink);
        }
    }
})();
