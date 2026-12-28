(function () {
    const SCOPE = "https://www.googleapis.com/auth/drive.file";
    const IDENTITY_SCRIPT = "https://accounts.google.com/gsi/client";
    const LOADER_SCRIPT = "https://apis.google.com/js/api.js";
    const LOAD_TIMEOUT_MS = 20 * 1000;
    const EXPIRY_MARGIN_MS = 60 * 1000;
    const TOKEN_ERROR_CODES = {
        access_denied: "denied",
        popup_closed: "popup-closed",
        popup_failed_to_open: "popup-blocked"
    };

    let loading = null;
    let isLoaded = false;
    let token = null;

    function createError(code) {
        return Object.assign(new Error(code), { code });
    }

    function load() {
        if (!loading) {
            loading = Promise.all([loadScript(IDENTITY_SCRIPT), loadPicker()]).then(
                () => {
                    isLoaded = true;
                },
                () => {
                    loading = null;
                    throw createError("unavailable");
                }
            );
        }

        return loading;
    }

    function loadScript(source) {
        return new Promise((resolve, reject) => {
            const script = document.createElement("script");
            const fail = () => {
                script.remove();
                reject(createError("unavailable"));
            };
            const timer = window.setTimeout(fail, LOAD_TIMEOUT_MS);

            script.src = source;
            script.async = true;
            script.addEventListener("load", () => {
                window.clearTimeout(timer);
                resolve();
            });
            script.addEventListener("error", () => {
                window.clearTimeout(timer);
                fail();
            });
            document.head.appendChild(script);
        });
    }

    async function loadPicker() {
        await loadScript(LOADER_SCRIPT);
        await new Promise((resolve, reject) => {
            window.gapi.load("picker", {
                callback: resolve,
                onerror: reject,
                timeout: LOAD_TIMEOUT_MS,
                ontimeout: reject
            });
        });
    }

    function getSavedToken() {
        return token && token.expiresAt > Date.now() ? token.value : "";
    }

    function forgetToken() {
        token = null;
    }

    function requestToken(clientId) {
        return new Promise((resolve, reject) => {
            const client = window.google.accounts.oauth2.initTokenClient({
                client_id: clientId,
                scope: SCOPE,
                include_granted_scopes: false,
                prompt: "",
                callback: (response) => {
                    if (response.error) {
                        reject(createError(TOKEN_ERROR_CODES[response.error] || "unavailable"));
                        return;
                    }

                    if (!window.google.accounts.oauth2.hasGrantedAllScopes(response, SCOPE)) {
                        reject(createError("denied"));
                        return;
                    }

                    token = {
                        value: response.access_token,
                        expiresAt: Date.now() + Number(response.expires_in) * 1000 - EXPIRY_MARGIN_MS
                    };
                    resolve(token.value);
                },
                error_callback: (error) => reject(createError(TOKEN_ERROR_CODES[error?.type] || "unavailable"))
            });

            client.requestAccessToken();
        });
    }

    function pickDocuments({ accessToken, apiKey, appId, mimeTypes, maxFiles, closeLabel }) {
        const { Action, DocsView, Feature, PickerBuilder, ViewId } = window.google.picker;

        return new Promise((resolve, reject) => {
            const finish = (settle, value) => {
                closeButton.remove();
                picker.setVisible(false);
                picker.dispose();
                settle(value);
            };
            const closeButton = createCloseButton(closeLabel, () => finish(resolve, []));
            const builder = new PickerBuilder()
                .addView(createView(new DocsView(ViewId.DOCS), mimeTypes))
                .addView(createView(new DocsView(ViewId.DOCS).setEnableDrives(true), mimeTypes))
                .setOAuthToken(accessToken)
                .setDeveloperKey(apiKey)
                .setAppId(appId)
                .setOrigin(window.location.origin)
                .setLocale(document.documentElement.lang || "pt-BR")
                .setCallback(({ action, docs }) => {
                    if (action === Action.PICKED) finish(resolve, docs || []);
                    if (action === Action.CANCEL) finish(resolve, []);
                    if (action === Action.ERROR) finish(reject, createError("unavailable"));
                });

            if (maxFiles > 1) builder.enableFeature(Feature.MULTISELECT_ENABLED);
            if (Number.isFinite(maxFiles)) builder.setMaxItems(maxFiles);

            const picker = builder.build();

            picker.setVisible(true);
            document.body.appendChild(closeButton);
        });
    }

    function createCloseButton(label, close) {
        const button = document.createElement("button");

        button.type = "button";
        button.className = "drive-close";
        button.textContent = "×";
        button.setAttribute("aria-label", label);
        button.addEventListener("click", close);

        return button;
    }

    function createView(view, mimeTypes) {
        view.setIncludeFolders(true);
        view.setSelectFolderEnabled(false);
        view.setMode(window.google.picker.DocsViewMode.LIST);
        if (mimeTypes.length) view.setMimeTypes(mimeTypes.join(","));

        return view;
    }

    window.BoostDriveAccess = {
        createError,
        forgetToken,
        getSavedToken,
        isReady: () => isLoaded,
        load,
        pickDocuments,
        requestToken
    };
})();
