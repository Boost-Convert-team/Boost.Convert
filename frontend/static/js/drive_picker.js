(function () {
    const { translate } = window.BoostI18n;
    const MESSAGES = {
        button: "Google Drive",
        buttonLabel: translate("Escolher arquivos do Google Drive"),
        cancel: translate("Cancelar"),
        cancelLabel: translate("Cancelar o download do Google Drive"),
        choosing: translate("Escolha os arquivos na janela do Google."),
        checking: translate("Conferindo os arquivos do Google Drive"),
        downloading: translate("Baixando do Google Drive"),
        progress: (percent) => translate("Baixando do Google Drive {percent}%", { percent }),
        cancelled: translate("O download do Google Drive foi cancelado."),
        denied: translate("Você não liberou o acesso ao Google Drive. Para escolher arquivos, clique de novo e permita."),
        popupBlocked: translate("O navegador bloqueou a janela do Google. Libere os pop-ups deste site e clique de novo."),
        expired: translate("O acesso ao Google Drive expirou. Clique de novo em Google Drive e escolha os arquivos."),
        unavailable: translate("Não foi possível abrir o Google Drive agora. Tente de novo em instantes."),
        unknownFile: translate("um dos arquivos"),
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
        "popup-blocked": MESSAGES.popupBlocked
    };
    const MAX_NAMES_IN_MESSAGE = 3;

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
                target.showMessage(MESSAGES.choosing);
                const { accessToken, documents } = await chooseDocuments(button.dataset, target);
                if (!isCurrent()) return;

                button.focus({ preventScroll: true });
                target.showMessage("");
                if (documents.length) await transferDocuments(documents, accessToken);
            } catch (error) {
                if (!isCurrent()) return;

                if (!error.code) console.warn("O Google Drive falhou.", error);
                target.showMessage(MESSAGES_BY_CODE[error.code] || MESSAGES.unavailable);
            }
        };

        const transferDocuments = async (documents, accessToken) => {
            transfer = new AbortController();
            setTransferring(button, true);
            target.setReceiving(true);

            try {
                const { files, review } = await bringFiles(documents, accessToken, target, transfer.signal);
                target.receive(files, review);
            } finally {
                transfer.abort();
                transfer = null;
                setTransferring(button, false);
                target.setReceiving(false);
            }
        };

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

    function chooseDocuments({ clientId, returnPath }, target) {
        return window.BoostDriveAccess.chooseDocuments({
            clientId,
            returnPath,
            mimeTypes: window.BoostDriveFiles.getSelectableTypes(target.getAccepted()),
            allowMultiple: target.getFreeSlots() > 1,
            onWindowClosed: () => target.showMessage("")
        });
    }

    async function bringFiles(documents, accessToken, target, signal) {
        const { download, nameWithoutRepeats, readDetails } = window.BoostDriveFiles;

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
        const shown = names.slice(0, MAX_NAMES_IN_MESSAGE).map((name) => name ? `“${name}”` : MESSAGES.unknownFile).join(", ");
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
