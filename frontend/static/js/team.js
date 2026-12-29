(() => {
    const { translate } = window.BoostI18n;
    const amount = new Intl.NumberFormat(document.documentElement.lang, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

    document.querySelectorAll("[data-team-calculator]").forEach(watchTeamPrice);
    document.querySelectorAll("[data-copy-link]").forEach((button) => {
        button.addEventListener("click", () => copyLink(button));
    });

    function watchTeamPrice(calculator) {
        const pricing = JSON.parse(calculator.dataset.pricing);
        const seatsInput = calculator.querySelector("[name=seats]");
        const showPrice = () => {
            if (!seatsInput.checkValidity()) {
                return;
            }

            const cycle = calculator.querySelector("[name=cycle]:checked").value;
            const { seatPrice, total } = calculatePrice(Number(seatsInput.value), cycle, pricing);

            showText(calculator, "[data-team-seat-price]", amount.format(seatPrice));
            showText(calculator, "[data-team-total]", `R$\u00a0${amount.format(total)}`);
        };

        calculator.addEventListener("input", showPrice);
        calculator.querySelectorAll("[data-seat-step]").forEach((button) => {
            button.addEventListener("click", () => {
                changeSeats(seatsInput, Number(button.dataset.seatStep));
                showPrice();
            });
        });
        showPrice();
    }

    function calculatePrice(seats, cycle, pricing) {
        const isAnnual = cycle === "anual";
        const monthsCharged = isAnnual ? pricing.monthsPerYear : 1;
        const monthsUsed = isAnnual ? 12 : 1;
        const [, monthlyPrice] = pricing.tiers.findLast(([firstSeat]) => seats >= firstSeat);

        return {
            seatPrice: (monthlyPrice * monthsCharged) / monthsUsed,
            total: seats * monthlyPrice * monthsCharged,
        };
    }

    function changeSeats(input, step) {
        const seats = Number(input.value) + step;

        input.value = Math.min(Math.max(seats, Number(input.min)), Number(input.max));
    }

    function showText(calculator, selector, text) {
        calculator.querySelectorAll(selector).forEach((element) => {
            element.textContent = text;
        });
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
