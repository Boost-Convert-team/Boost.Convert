(function () {
    const AUTHORIZATION_URL = "https://accounts.google.com/o/oauth2/v2/auth";
    const SCOPE = "https://www.googleapis.com/auth/drive.file";
    const CHANNEL_NAME = "boost-google-drive";
    const WINDOW_NAME = "boost-google-drive";
    const WINDOW_WIDTH = 960;
    const WINDOW_HEIGHT = 720;
    const CLOSED_CHECK_MS = 500;

    let stopWaiting = () => {};

    function createError(code) {
        return Object.assign(new Error(code), { code });
    }

    function chooseDocuments({ clientId, returnPath, mimeTypes, allowMultiple, onWindowClosed }) {
        stopWaiting();

        const state = createState();
        const url = buildUrl({ clientId, returnPath, mimeTypes, allowMultiple, state });
        const googleWindow = window.open(url, WINDOW_NAME, getWindowFeatures());

        if (!googleWindow) return Promise.reject(createError("popup-blocked"));

        googleWindow.focus();

        return waitForAnswer(googleWindow, state, onWindowClosed).then(readAnswer);
    }

    function createState() {
        const bytes = window.crypto.getRandomValues(new Uint8Array(16));

        return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    }

    function buildUrl({ clientId, returnPath, mimeTypes, allowMultiple, state }) {
        const url = new URL(AUTHORIZATION_URL);

        url.search = new URLSearchParams({
            client_id: clientId,
            redirect_uri: new URL(returnPath, window.location.origin).href,
            response_type: "token",
            scope: SCOPE,
            prompt: "consent",
            trigger_onepick: "true",
            allow_multiple: String(allowMultiple),
            hl: document.documentElement.lang,
            state,
            ...(mimeTypes.length ? { mimetypes: mimeTypes.join(",") } : {})
        });

        return url.href;
    }

    function getWindowFeatures() {
        const left = Math.max(0, window.screenX + (window.outerWidth - WINDOW_WIDTH) / 2);
        const top = Math.max(0, window.screenY + (window.outerHeight - WINDOW_HEIGHT) / 2);

        return `popup,width=${WINDOW_WIDTH},height=${WINDOW_HEIGHT},left=${Math.round(left)},top=${Math.round(top)}`;
    }

    function waitForAnswer(googleWindow, state, onWindowClosed) {
        return new Promise((resolve) => {
            const channel = new BroadcastChannel(CHANNEL_NAME);
            const closedCheck = window.setInterval(() => {
                if (!googleWindow.closed) return;

                window.clearInterval(closedCheck);
                onWindowClosed();
            }, CLOSED_CHECK_MS);

            stopWaiting = () => {
                window.clearInterval(closedCheck);
                channel.close();
            };
            channel.addEventListener("message", ({ data }) => {
                if (data.state !== state) return;

                stopWaiting();
                resolve(data);
            });
        });
    }

    function readAnswer(answer) {
        if (answer.error) throw createError(answer.error === "access_denied" ? "denied" : "unavailable");
        if (!answer.access_token || !answer.scope?.split(" ").includes(SCOPE)) throw createError("denied");

        const fileIds = (answer.picked_file_ids || "").split(",").filter(Boolean);

        return {
            accessToken: answer.access_token,
            documents: fileIds.map((id) => ({ id }))
        };
    }

    window.BoostDriveAccess = { chooseDocuments, createError };
})();
