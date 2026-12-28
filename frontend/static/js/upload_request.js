(function () {
    const { translate } = window.BoostI18n;
    const UPLOAD_HEADER = "X-Boost-Upload";
    const CSRF_SELECTOR = 'input[name="_csrf_token"]';
    const CONNECTION_MESSAGE = translate("A conexão caiu durante o envio. Verifique sua internet e tente de novo.");
    const TOO_LARGE_MESSAGE = translate("O envio passou do limite de tamanho aceito.");
    const SERVER_MESSAGE = translate("Não foi possível enviar agora. Tente de novo em instantes.");

    async function submitUpload(form, action, onProgress) {
        await refreshCsrfToken(form);

        const response = await postForm(form, action, onProgress);

        if (isRedirected(response.url, action)) {
            window.location.assign(response.url);
            return;
        }

        throw new Error(readErrorMessage(response));
    }

    async function refreshCsrfToken(form) {
        const field = form.querySelector(CSRF_SELECTOR);
        if (!field) return;

        const page = await fetchCurrentPage();
        const token = page?.querySelector(CSRF_SELECTOR)?.value;

        if (token) field.value = token;
    }

    async function fetchCurrentPage() {
        let response;

        try {
            response = await fetch(window.location.pathname, { cache: "no-store" });
        } catch {
            throw new Error(CONNECTION_MESSAGE);
        }

        if (isRedirected(response.url, window.location.href)) {
            window.location.assign(response.url);
            return new Promise(() => {});
        }

        if (!response.ok) return null;

        return parseHtml(await response.text());
    }

    function postForm(form, action, onProgress) {
        return new Promise((resolve, reject) => {
            const request = new XMLHttpRequest();

            request.open("POST", action);
            request.setRequestHeader("Accept", "text/html");
            request.setRequestHeader(UPLOAD_HEADER, "1");
            request.upload.addEventListener("progress", (event) => {
                if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
            });
            request.addEventListener("load", () => resolve({
                status: request.status,
                url: request.responseURL,
                html: request.responseText
            }));
            request.addEventListener("error", () => reject(new Error(CONNECTION_MESSAGE)));
            request.addEventListener("abort", () => reject(new Error(CONNECTION_MESSAGE)));
            request.send(new FormData(form));
        });
    }

    function isRedirected(url, action) {
        return new URL(url).pathname !== new URL(action, window.location.href).pathname;
    }

    function readErrorMessage({ status, html }) {
        const page = parseHtml(html);
        const parts = [".conversion-status-text", ".conversion-status-help"]
            .map((selector) => page.querySelector(selector)?.textContent.trim())
            .filter(Boolean);

        if (parts.length) return parts.join(" ");

        return status === 413 ? TOO_LARGE_MESSAGE : SERVER_MESSAGE;
    }

    function parseHtml(html) {
        return new DOMParser().parseFromString(html, "text/html");
    }

    function getProgressLabel(percent) {
        return percent < 100 ? translate("Enviando {percent}%", { percent }) : translate("Processando");
    }

    window.BoostUpload = {
        getProgressLabel,
        submitUpload
    };
})();
