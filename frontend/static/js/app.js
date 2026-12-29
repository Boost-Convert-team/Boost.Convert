document.addEventListener("DOMContentLoaded", () => {
    document.body.classList.add("is-ready");
    createIcons();
    initMotionRegions();
    initHeroHeadlineRotator();

    window.BoostNavigation?.initTopbar();
    window.BoostNavigation?.initMegaMenu();
    window.BoostNavigation?.initProfileMenu();
    window.BoostNavigation?.initMobileMenu();
    window.BoostToolSearch?.initToolSearch();
    window.BoostReveal?.initRevealAnimations();
    window.BoostForms?.initUploadZones();
    window.BoostForms?.initHeroUpload();
    window.BoostForms?.initLoadingForms();
    window.BoostForms?.initOptionDependencies();
    window.BoostForms?.initAuthToggle();
    initFaqAccordion();
    initConversionStatusPage();
    window.BoostNavigation?.initPageTransitions();
    window.BoostNavigation?.initToolsSidebar();
});

function createIcons() {
    if (!window.lucide) return;
    window.lucide.createIcons({
        attrs: {
            "stroke-width": 1.8
        }
    });
}

function initMotionRegions() {
    const regions = document.querySelectorAll("[data-motion-region]");
    if (!regions.length || !("IntersectionObserver" in window)) return;

    const observer = new IntersectionObserver((entries) => {
        entries.forEach(({ target, isIntersecting }) => {
            target.classList.toggle("is-motion-paused", !isIntersecting);
        });
    });

    regions.forEach((region) => observer.observe(region));
}

function initHeroHeadlineRotator() {
    const root = document.querySelector("[data-hero-headline-rotator]");
    if (!root) return;

    const copy = root.querySelector("[data-hero-headline-copy]");
    const phrases = getHeroHeadlinePhrases(root);
    if (!copy || phrases.length < 2) return;

    let index = 0;
    window.setInterval(() => {
        if (document.hidden || root.closest(".is-motion-paused")) return;

        index = (index + 1) % phrases.length;
        swapHeroHeadlinePhrase(copy, phrases[index]);
    }, 3000);
}

function getHeroHeadlinePhrases(root) {
    return String(root.dataset.heroPhrases || "")
        .split("|")
        .map((phrase) => phrase.trim())
        .filter(Boolean)
        .map(splitHeroHeadlinePhrase);
}

function splitHeroHeadlinePhrase(phrase) {
    const separatorIndex = phrase.indexOf(" ");
    if (separatorIndex < 0) return { prefix: "", word: phrase };

    return {
        prefix: phrase.slice(0, separatorIndex),
        word: phrase.slice(separatorIndex + 1)
    };
}

function swapHeroHeadlinePhrase(copy, phrase) {
    copy.classList.remove("is-active");
    copy.classList.add("is-exiting");

    window.setTimeout(() => {
        renderHeroHeadlinePhrase(copy, phrase);
        copy.classList.remove("is-exiting");
        copy.classList.add("is-entering");
        requestAnimationFrame(() => activateHeroHeadlinePhrase(copy));
    }, 640);
}

function renderHeroHeadlinePhrase(copy, phrase) {
    const prefix = copy.querySelector("[data-hero-headline-prefix]");
    const word = copy.querySelector("[data-hero-headline-word]");
    if (!prefix || !word) return;

    prefix.textContent = phrase.prefix;
    word.textContent = phrase.word;
}

function activateHeroHeadlinePhrase(copy) {
    requestAnimationFrame(() => {
        copy.classList.remove("is-entering");
        copy.classList.add("is-active");
    });
}

function initFaqAccordion() {
    const root = document.querySelector("[data-faq-accordion]");
    if (!root) return;

    const items = Array.from(root.querySelectorAll(".faq-item"));
    const buttons = items
        .map((item) => item.querySelector(".faq-question"))
        .filter(Boolean);

    items.forEach((item) => {
        const button = item.querySelector(".faq-question");
        const answer = getFaqAnswer(item);
        if (!button || !answer) return;

        setFaqItemOpen(item, item.classList.contains("is-open"));

        button.addEventListener("click", () => {
            if (item.classList.contains("is-open")) {
                closeFaqItem(item);
                return;
            }

            items.forEach((otherItem) => {
                if (otherItem !== item) closeFaqItem(otherItem);
            });
            openFaqItem(item);
        });

        button.addEventListener("keydown", (event) => {
            handleFaqKeyboard(event, buttons);
        });
    });
}

function getFaqAnswer(item) {
    const button = item.querySelector(".faq-question");
    if (!button) return null;

    return document.getElementById(button.getAttribute("aria-controls"));
}

function setFaqItemOpen(item, isOpen) {
    const button = item.querySelector(".faq-question");
    const answer = getFaqAnswer(item);
    if (!button || !answer) return;

    item.classList.toggle("is-open", isOpen);
    button.setAttribute("aria-expanded", String(isOpen));
    answer.hidden = false;
    answer.setAttribute("aria-hidden", String(!isOpen));
}

function openFaqItem(item) {
    setFaqItemOpen(item, true);
}

function closeFaqItem(item) {
    setFaqItemOpen(item, false);
}

function handleFaqKeyboard(event, buttons) {
    const currentIndex = buttons.indexOf(event.currentTarget);
    if (currentIndex < 0) return;

    const keyActions = {
        ArrowDown: () => buttons[(currentIndex + 1) % buttons.length].focus(),
        ArrowUp: () => buttons[(currentIndex - 1 + buttons.length) % buttons.length].focus(),
        Home: () => buttons[0].focus(),
        End: () => buttons[buttons.length - 1].focus()
    };

    const action = keyActions[event.key];
    if (!action) return;

    event.preventDefault();
    action();
}

const CONVERSION_POLL_STEPS = [
    { untilMs: 2000, delayMs: 250 },
    { untilMs: 10000, delayMs: 500 },
    { untilMs: 60000, delayMs: 1000 },
    { untilMs: Infinity, delayMs: 3000 }
];
const PENDING_CONVERSION_STATUSES = ["queued", "processing"];
const MISSING_CONVERSION_CODES = [401, 403, 404];

function initConversionStatusPage() {
    const root = document.querySelector("[data-conversion-status-page]");
    if (!root) return;

    showLongConversionMessage(root);
    watchConversionStatus(root);
}

function showLongConversionMessage(root) {
    const note = root.querySelector("[data-delayed-conversion-note]");
    if (!note) return;

    window.setTimeout(() => {
        note.hidden = false;
        note.classList.add("is-visible");
    }, 10000);
}

async function watchConversionStatus(root) {
    const pendingUrls = getConversionStatusUrls(root);
    if (pendingUrls.length === 0) return;

    const startedAt = performance.now();

    while (pendingUrls.length > 0) {
        const status = await fetchConversionStatus(pendingUrls[0]);
        showConnectionNote(root, status === "offline");

        if (status === "missing") {
            showMissingConversion(root);
            return;
        }

        if (isConversionFinished(status)) {
            pendingUrls.shift();
            continue;
        }

        await waitBeforeNextCheck(performance.now() - startedAt);
    }

    window.location.reload();
}

function waitBeforeNextCheck(elapsedMs) {
    const { delayMs } = CONVERSION_POLL_STEPS.find(({ untilMs }) => elapsedMs < untilMs);

    return new Promise((resolve) => window.setTimeout(resolve, delayMs));
}

function getConversionStatusUrls(root) {
    try {
        return JSON.parse(root.dataset.statusUrls || "[]");
    } catch (error) {
        return [];
    }
}

async function fetchConversionStatus(url) {
    try {
        const response = await fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" });
        if (MISSING_CONVERSION_CODES.includes(response.status)) return "missing";
        if (!response.ok) return "offline";

        const payload = await response.json();
        return String(payload.status || "");
    } catch (error) {
        return "offline";
    }
}

function isConversionFinished(status) {
    return status !== "" && status !== "offline" && !PENDING_CONVERSION_STATUSES.includes(status);
}

function showConnectionNote(root, isOffline) {
    const text = root.querySelector(".conversion-status-text");
    if (!text) return;

    text.dataset.defaultText = text.dataset.defaultText || text.textContent;
    const message = isOffline ? window.BoostI18n.translate("Sem conexão com o Boost. Vamos continuar tentando.") : text.dataset.defaultText;
    if (text.textContent !== message) text.textContent = message;
}

function showMissingConversion(root) {
    const title = root.querySelector("h1");
    const text = root.querySelector(".conversion-status-text");
    const link = document.createElement("a");

    link.href = "/tools";
    link.textContent = window.BoostI18n.translate("Enviar de novo");
    root.querySelector(".conversion-status-spinner")?.remove();
    root.querySelector("[data-delayed-conversion-note]")?.remove();
    if (title) title.textContent = window.BoostI18n.translate("Conversão não encontrada");
    if (text) text.replaceChildren(`${window.BoostI18n.translate("Sua sessão expirou ou o arquivo já foi removido.")} `, link);
}
