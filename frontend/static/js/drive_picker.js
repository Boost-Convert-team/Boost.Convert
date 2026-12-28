(function () {
    const { translate } = window.BoostI18n;
    const MESSAGES = {
        button: "Google Drive",
        buttonLabel: translate("Escolher arquivos do Google Drive"),
        cancel: translate("Cancelar"),
        cancelLabel: translate("Cancelar o download do Google Drive"),
        close: translate("Fechar o Google Drive"),
        opening: translate("Abrindo o Google Drive"),
        checking: translate("Conferindo os arquivos do Google Drive"),
        downloading: translate("Baixando do Google Drive"),
        progress: (percent) => translate("Baixando do Google Drive {percent}%", { percent }),
        cancelled: translate("O download do Google Drive foi cancelado."),
        tapAgain: translate("Tudo pronto. Clique de novo em Google Drive para abrir."),
        denied: translate("Você não liberou o acesso ao Google Drive. Para escolher arquivos, clique de novo e permita."),
        popupBlocked: translate("O navegador bloqueou a janela do Google. Libere os pop-ups deste site e clique de novo."),
        popupClosed: translate("A janela do Google foi fechada antes de liberar o acesso."),
        expired: translate("O acesso ao Google Drive expirou. Clique de novo em Google Drive e escolha os arquivos."),
        unavailable: translate("Não foi possível abrir o Google Drive agora. Tente de novo em instantes."),
        failures: {
            "busy": (names) => translate("O Google Drive está ocupado e não entregou {names}. Tente de novo em instantes.", { names }),
            "export-too-large": (names) => translate("O Google só exporta documentos de até 10 MB. Baixe pelo Google Drive e envie daqui: {names}.", { names }),
            "forbidden": (names) => translate("O dono não permite baixar {names}.", { names }),
            "network": (names) => translate("A conexão caiu ao baixar {names}. Verifique sua internet e tente de novo.", { names }),
            "not-found": (names) => translate("O Google Drive não encontrou {names}.", { names }),
            "unavailable": (names) => translate("Não foi possível baixar {names} do Google Drive.", { names }),
            "unsupported": (names) => translate("Este tipo de arquivo do Google não pode ser usado aqui: {names}.", { names })
        }
    };
    const MESSAGES_BY_CODE = {
        "cancelled": MESSAGES.cancelled,
        "denied": MESSAGES.denied,
        "expired": MESSAGES.expired,
        "popup-blocked": MESSAGES.popupBlocked,
        "popup-closed": MESSAGES.popupClosed,
        "tap-again": MESSAGES.tapAgain
    };
    const MAX_NAMES_IN_MESSAGE = 3;
    const INTENT_EVENTS = ["pointerenter", "touchstart", "focus"];

    function connect(root, target) {
        const button = root.querySelector("[data-drive-button]");
        if (!button) return;

        let currentAttempt = 0;
        let transfer = null;

        const startAttempt = async () => {
            currentAttempt += 1;
            const attempt = currentAttempt;
            const isCurrent = () => attempt === currentAttempt;

            try {
                target.showMessage(MESSAGES.opening);
                const documents = await chooseDocuments(button.dataset, target);
                if (!isCurrent()) return;

                button.focus({ preventScroll: true });
                target.showMessage("");
                if (documents.length) await transferDocuments(documents);
            } catch (error) {
                if (!isCurrent()) return;

                if (error.code === "expired") window.BoostDriveAccess.forgetToken();
                if (!error.code) console.warn("O Google Drive falhou.", error);
                target.showMessage(MESSAGES_BY_CODE[error.code] || MESSAGES.unavailable);
            }
        };

        const transferDocuments = async (documents) => {
            transfer = new AbortController();
            setTransferring(button, true);
            target.setReceiving(true);

            try {
                const { files, review } = await bringFiles(documents, target, transfer.signal);
                target.receive(files, review);
            } finally {
                transfer.abort();
                transfer = null;
                setTransferring(button, false);
                target.setReceiving(false);
            }
        };

        INTENT_EVENTS.forEach((eventName) => {
            button.addEventListener(eventName, () => window.BoostDriveAccess.load().catch(() => {}), { passive: true });
        });
        button.addEventListener("click", (event) => {
            event.preventDefault();
            event.stopPropagation();

            if (transfer) {
                transfer.abort();
                return;
            }

            startAttempt();
        });
    }

    async function chooseDocuments({ clientId, apiKey, appId }, target) {
        const accessToken = window.BoostDriveAccess.isReady()
            ? await getToken(clientId)
            : await getTokenAfterLoading(clientId);

        return window.BoostDriveAccess.pickDocuments({
            accessToken,
            apiKey,
            appId,
            mimeTypes: window.BoostDriveFiles.getSelectableTypes(target.getAccepted()),
            maxFiles: target.getFreeSlots(),
            closeLabel: MESSAGES.close
        });
    }

    function getToken(clientId) {
        return window.BoostDriveAccess.getSavedToken() || window.BoostDriveAccess.requestToken(clientId);
    }

    async function getTokenAfterLoading(clientId) {
        await window.BoostDriveAccess.load();

        const { createError, getSavedToken } = window.BoostDriveAccess;
        const canOpenPopup = navigator.userActivation?.isActive !== false;
        if (!getSavedToken() && !canOpenPopup) throw createError("tap-again");

        try {
            return await getToken(clientId);
        } catch (error) {
            throw error.code === "popup-blocked" ? createError("tap-again") : error;
        }
    }

    async function bringFiles(documents, target, signal) {
        const { download, nameWithoutRepeats, readDetails } = window.BoostDriveFiles;
        const accessToken = window.BoostDriveAccess.getSavedToken();
        if (!accessToken) throw window.BoostDriveAccess.createError("expired");

        target.showMessage(MESSAGES.checking);
        const details = await readDetails(documents, target.getAccepted(), accessToken, signal);
        const candidates = nameWithoutRepeats(details.done, target.getNames());
        const review = await target.review(candidates);
        const allowed = candidates.filter((candidate) => review.files.includes(candidate));

        if (allowed.length) target.showMessage(MESSAGES.downloading);
        const downloads = await download(allowed, accessToken, signal, (percent) => {
            target.showMessage(MESSAGES.progress(percent));
        });

        return {
            files: downloads.done,
            review: {
                message: [describeFailures([...details.failed, ...downloads.failed]), review.message].filter(Boolean).join(" "),
                showUpgrade: Boolean(review.showUpgrade)
            }
        };
    }

    function describeFailures(failures) {
        const codes = [...new Set(failures.map(({ code }) => code))];

        return codes
            .map((code) => {
                const names = failures.filter((failure) => failure.code === code).map(({ name }) => name);
                const describe = MESSAGES.failures[code] || MESSAGES.failures.unavailable;

                return describe(joinNames(names));
            })
            .join(" ");
    }

    function joinNames(names) {
        const shown = names.slice(0, MAX_NAMES_IN_MESSAGE).map((name) => `“${name}”`).join(", ");
        const hiddenCount = names.length - MAX_NAMES_IN_MESSAGE;

        return hiddenCount > 0 ? translate("{names} e mais {count}", { names: shown, count: hiddenCount }) : shown;
    }

    function setTransferring(button, isTransferring) {
        button.classList.toggle("is-transferring", isTransferring);
        button.querySelector("[data-drive-label]").textContent = isTransferring ? MESSAGES.cancel : MESSAGES.button;
        button.setAttribute("aria-label", isTransferring ? MESSAGES.cancelLabel : MESSAGES.buttonLabel);
    }

    window.BoostDrive = { connect };
})();
