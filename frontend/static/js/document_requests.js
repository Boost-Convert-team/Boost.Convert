(() => {
    const { translate } = window.BoostI18n;
    const CSRF_SELECTOR = 'input[name="_csrf_token"]';
    const CONNECTION_MESSAGE = translate("A internet caiu durante o envio. Tente de novo.");
    const SERVER_MESSAGE = translate("Não deu para enviar agora. Tente de novo em instantes.");
    const sendPage = document.querySelector("[data-send-page]");
    let isSending = false;

    document.querySelectorAll("[data-request-suggestions]").forEach(showSuggestions);

    if (sendPage) {
        watchSendPage();
    }

    function showSuggestions(container) {
        const list = document.getElementById("request-items");

        container.hidden = false;
        container.addEventListener("click", (event) => {
            const suggestion = event.target.closest("[data-suggestion]")?.dataset.suggestion;

            if (suggestion) {
                addLine(list, suggestion);
            }
        });
    }

    function addLine(list, line) {
        const lines = list.value.split("\n").map((text) => text.trim()).filter(Boolean);

        if (!lines.includes(line)) {
            list.value = [...lines, line].join("\n");
        }
    }

    function watchSendPage() {
        sendPage.classList.add("is-automatic");
        sendPage.addEventListener("change", (event) => {
            const form = event.target.closest("[data-send-form]");

            if (form && event.target.files.length) {
                sendFiles(form, [...event.target.files]);
            }
        });
        sendPage.addEventListener("submit", (event) => {
            if (isSending) {
                event.preventDefault();
                return;
            }

            if (event.target.matches("[data-send-remove]")) {
                event.preventDefault();
                removeFile(event.target);
            }
        });
        window.addEventListener("beforeunload", (event) => {
            if (isSending) {
                event.preventDefault();
            }
        });
    }

    async function sendFiles(form, files) {
        const item = form.closest("[data-send-item]");

        await updateItem(item, async () => {
            for (const [index, file] of files.entries()) {
                const data = new FormData();

                data.append("files", file);
                await postData(form, data, (percent) => showProgress(item, index + 1, files.length, percent));
            }
        });
    }

    async function removeFile(form) {
        const item = form.closest("[data-send-item]");

        await updateItem(item, () => postData(form, new FormData(), () => {}));
    }

    async function updateItem(item, action) {
        if (isSending) {
            return;
        }

        let errorMessage = "";
        setSending(item, true);

        try {
            refreshTokens(await loadPage());
            await action();
        } catch (error) {
            errorMessage = error.message;
        }

        await showCurrentPage(item.id, errorMessage);
        setSending(item, false);
    }

    function setSending(item, value) {
        isSending = value;
        sendPage.classList.toggle("is-sending", value);

        if (value) {
            showStatus(item, translate("Enviando..."), false);
        }
    }

    function showProgress(item, position, total, percent) {
        if (percent === 100) {
            showStatus(item, translate("Conferindo o arquivo..."), false);
            return;
        }

        const text = total === 1
            ? translate("Enviando {percent}%", { percent })
            : translate("Enviando {position} de {total}: {percent}%", { position, total, percent });

        showStatus(item, text, false);
    }

    function showStatus(item, text, isError) {
        const status = item.querySelector("[data-send-status]");

        status.textContent = text;
        status.classList.toggle("is-error", isError);
    }

    async function showCurrentPage(itemId, errorMessage) {
        try {
            replaceContent(await loadPage());
        } catch (error) {
            errorMessage = errorMessage || error.message;
        }

        const item = document.getElementById(itemId);

        if (item && errorMessage) {
            showStatus(item, errorMessage, true);
        }
    }

    function replaceContent(page) {
        [".send-list", "[data-send-finish]"].forEach((selector) => {
            sendPage.querySelector(selector).replaceWith(page.querySelector(selector));
        });
        window.lucide?.createIcons({ attrs: { "stroke-width": 1.8 } });
    }

    function refreshTokens(page) {
        const token = page.querySelector(CSRF_SELECTOR).value;

        sendPage.querySelectorAll(CSRF_SELECTOR).forEach((field) => {
            field.value = token;
        });
    }

    async function loadPage() {
        let response;

        try {
            response = await fetch(window.location.pathname, { cache: "no-store" });
        } catch {
            throw new Error(CONNECTION_MESSAGE);
        }

        const page = new DOMParser().parseFromString(await response.text(), "text/html");

        if (response.ok && page.querySelector("[data-send-page]")) {
            return page;
        }

        if (response.ok || response.status === 404) {
            isSending = false;
            window.location.reload();
            return new Promise(() => {});
        }

        throw new Error(SERVER_MESSAGE);
    }

    function postData(form, data, onProgress) {
        data.append("_csrf_token", form.querySelector(CSRF_SELECTOR).value);

        return new Promise((resolve, reject) => {
            const request = new XMLHttpRequest();

            request.open("POST", form.action);
            request.setRequestHeader("Accept", "application/json");
            request.upload.addEventListener("progress", ({ loaded, total }) => {
                onProgress(Math.round((loaded / total) * 100));
            });
            request.addEventListener("load", () => {
                if (request.status === 200) {
                    resolve();
                    return;
                }

                reject(new Error(readError(request)));
            });
            request.addEventListener("error", () => reject(new Error(CONNECTION_MESSAGE)));
            request.addEventListener("abort", () => reject(new Error(CONNECTION_MESSAGE)));
            request.send(data);
        });
    }

    function readError({ responseText }) {
        try {
            return JSON.parse(responseText).error || SERVER_MESSAGE;
        } catch {
            return SERVER_MESSAGE;
        }
    }
})();
