(function () {
    const { translatable, translate } = window.BoostI18n;
    const REMOVED_FILES_MESSAGES = {
        oversized: translatable("{count} arquivo(s) passam de {size}, o limite do plano {plan}, e ficaram de fora."),
        overflow: translatable("O plano {plan} aceita até {limit} arquivo(s) por envio; {count} ficaram de fora."),
        overTotal: translatable("Os arquivos juntos passam de {size}, o limite do plano {plan}; {count} ficaram de fora.")
    };
    const REFUSED_FILES_MESSAGES = {
        oversized: translatable("{count} arquivo(s) passam de {size}, o limite do plano {plan}, e não podem ser enviados."),
        overflow: translatable("O plano {plan} aceita até {limit} arquivo(s) por envio; {count} não podem ser enviados."),
        overTotal: translatable("Os arquivos juntos passam de {size}, o limite do plano {plan}; {count} não podem ser enviados.")
    };
    const MAX_HERO_THUMBNAILS = 3;

    function initUploadZones() {
        document.querySelectorAll(".upload-zone").forEach(initUploadZone);
    }

    function initUploadZone(zone) {
        const input = zone.querySelector('input[type="file"]');
        const list = zone.querySelector(".file-preview-list");
        const note = zone.querySelector(".upload-note");
        const addButton = zone.querySelector("[data-upload-add-button]");
        const upgradeHint = zone.querySelector("[data-upload-upgrade]");
        const form = zone.closest("form");
        const submitButton = form?.querySelector('button[type="submit"]');

        if (!input || !list) return;

        if (note) note.dataset.defaultText = note.textContent;

        const defaultAccept = input.getAttribute("accept") || "";
        const limits = readUploadLimits(zone);
        const rules = readFormatRules(zone, defaultAccept);
        const state = {
            files: Array.from(input.files || []),
            shownFiles: new WeakSet(),
            validationMessage: "",
            showUpgrade: false,
            isReceiving: false
        };

        const updateSubmitButton = () => {
            if (submitButton) submitButton.disabled = state.isReceiving || state.files.length === 0;
        };

        const commit = () => {
            if (!syncUploadInput(input, state.files)) state.files = Array.from(input.files || []);
            restoreInputAccept(input, defaultAccept);
            renderUploadFiles(zone, list, note, state, actions);
            if (upgradeHint) upgradeHint.hidden = !state.showUpgrade;
            updateSubmitButton();
            announceFiles(form, state.files);
        };

        const focusFile = (index, selector) => {
            const preview = list.children[Math.min(index, state.files.length - 1)];
            const button = preview?.querySelector(`${selector}:not(:disabled)`) || preview?.querySelector(".file-action:not(:disabled)");

            (button || input).focus({ preventScroll: true });
        };

        const actions = {
            focusFile,
            remove(index) {
                state.files.splice(index, 1);
                state.validationMessage = "";
                state.showUpgrade = false;
                commit();
            },
            move(from, to) {
                if (to < 0 || to >= state.files.length || from === to) return;

                const [file] = state.files.splice(from, 1);
                state.files.splice(to, 0, file);
                commit();
            }
        };

        const reviewFiles = (files) => {
            const usable = getUsableFiles(files, rules.accepted);
            const compatible = rules.sameFormat
                ? getSameExtensionFiles(state.files, usable.files, input.multiple)
                : { files: state.files.concat(usable.files), message: "" };
            const withinPlan = applyPlanLimits(compatible.files, limits);

            return {
                files: withinPlan.files,
                message: [usable.message, compatible.message, withinPlan.message].filter(Boolean).join(" "),
                showUpgrade: withinPlan.blocked && limits?.plan === "free"
            };
        };

        const acceptFiles = (files, previousReview = { message: "", showUpgrade: false }) => {
            const review = reviewFiles(files);

            state.files = review.files;
            state.validationMessage = [previousReview.message, review.message].filter(Boolean).join(" ");
            state.showUpgrade = previousReview.showUpgrade || review.showUpgrade;
            commit();
        };

        addUploadDragEvents(zone, acceptFiles);
        input.addEventListener("change", () => acceptFiles(input.files));
        if (addButton) addButton.addEventListener("click", (event) => {
            if (rules.sameFormat) restrictInputToFirstExtension(input, state.files);
            openUploadPicker(event, input);
        });
        input.addEventListener("cancel", () => restoreInputAccept(input, defaultAccept));
        renderUploadFiles(zone, list, note, state, actions);
        updateSubmitButton();

        window.addEventListener("pageshow", () => {
            if (state.files.length) {
                announceFiles(form, state.files);
                return;
            }

            if (!input.files.length) return;

            state.files = Array.from(input.files);
            commit();
        });

        window.BoostFileHandoff.receiveFiles().then((files) => {
            if (files.length) acceptFiles(files);
        });

        window.BoostDrive?.connect(zone, {
            getAccepted: () => rules.sameFormat && state.files.length ? [getFileExtension(state.files[0])] : rules.accepted,
            getFreeSlots: () => limits ? Math.max(1, limits.maxFiles - state.files.length) : Infinity,
            getNames: () => state.files.map((file) => file.name),
            review: reviewFiles,
            receive: acceptFiles,
            showMessage: (message) => renderUploadNote(note, state.files.length, message),
            setReceiving(isReceiving) {
                state.isReceiving = isReceiving;
                updateSubmitButton();
            }
        });

        const showError = (message) => {
            state.validationMessage = message;
            renderUploadNote(note, state.files.length, message);
            zone.scrollIntoView({ block: "center" });
        };

        if (form && submitButton) initUploadSubmit(form, submitButton, () => {
            if (state.files.length >= rules.minFiles) return true;

            showError(translate("Adicione pelo menos {count} arquivos para continuar.", { count: rules.minFiles }));
            return false;
        }, showError);
    }

    function announceFiles(form, files) {
        form?.dispatchEvent(new CustomEvent("boost:files-changed", { detail: { files: Array.from(files) } }));
    }

    function initUploadSubmit(form, button, canSubmit, showError) {
        const label = button.firstChild;
        const defaultLabel = label.textContent;
        let isSending = false;

        const setSending = (sending) => {
            isSending = sending;
            setButtonLoading(button, sending);
            label.textContent = sending ? translate("Enviando") : defaultLabel;
        };

        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (isSending || !canSubmit()) return;

            setSending(true);

            try {
                await window.BoostUpload.submitUpload(form, form.action, (percent) => {
                    label.textContent = window.BoostUpload.getProgressLabel(percent);
                });
            } catch (error) {
                setSending(false);
                showError(error.message);
            }
        });
        onPageRestored(() => setSending(false));
    }

    function setButtonLoading(button, isLoading) {
        button.classList.toggle("is-loading", isLoading);
        button.setAttribute("aria-busy", String(isLoading));
    }

    function onPageRestored(callback) {
        window.addEventListener("pageshow", (event) => {
            if (event.persisted) callback();
        });
    }

    function readFormatRules(zone, accept) {
        return {
            accepted: accept.split(",").map((extension) => extension.trim().slice(1).toLowerCase()).filter(Boolean),
            sameFormat: zone.hasAttribute("data-same-format"),
            minFiles: Number(zone.dataset.minFiles) || 1
        };
    }

    function getUsableFiles(files, accepted) {
        const incoming = Array.from(files || []);
        const supported = incoming.filter((file) => !accepted.length || accepted.includes(getFileExtension(file)));
        const filled = supported.filter((file) => file.size > 0);
        const unsupportedCount = incoming.length - supported.length;
        const emptyCount = supported.length - filled.length;
        const messages = [];

        if (unsupportedCount) {
            const formats = accepted.map((extension) => `.${extension}`).join(", ");
            messages.push(translate("Esta ferramenta aceita {formats}. {count} arquivo(s) ignorado(s).", { formats, count: unsupportedCount }));
        }

        if (emptyCount) messages.push(translate("{count} arquivo(s) vazio(s) ignorado(s).", { count: emptyCount }));

        return { files: filled, message: messages.join(" ") };
    }

    function readUploadLimits(zone) {
        const maxFiles = Number(zone.dataset.maxFiles);
        const maxBytes = Number(zone.dataset.maxBytes);

        if (!maxFiles || !maxBytes) return null;

        return {
            maxFiles,
            maxBytes,
            isTotal: zone.hasAttribute("data-total-size-limit"),
            plan: zone.dataset.plan || "free",
            planLabel: zone.dataset.plan === "pro" ? "PRO" : "Free",
            maxSizeLabel: zone.dataset.maxSizeLabel || window.BoostUtils.formatBytes(maxBytes)
        };
    }

    function applyPlanLimits(files, limits, texts = REMOVED_FILES_MESSAGES) {
        if (!limits) return { files, message: "", blocked: false };

        const fitting = files.filter((file) => file.size <= limits.maxBytes);
        const counted = fitting.slice(0, limits.maxFiles);
        const kept = limits.isTotal ? takeWithinTotal(counted, limits.maxBytes) : counted;
        const oversized = files.length - fitting.length;
        const overflow = fitting.length - counted.length;
        const overTotal = counted.length - kept.length;
        const values = { size: limits.maxSizeLabel, plan: limits.planLabel, limit: limits.maxFiles };
        const messages = [];

        if (oversized) messages.push(translate(texts.oversized, { ...values, count: oversized }));
        if (overflow) messages.push(translate(texts.overflow, { ...values, count: overflow }));
        if (overTotal) messages.push(translate(texts.overTotal, { ...values, count: overTotal }));

        return { files: kept, message: messages.join(" "), blocked: messages.length > 0 };
    }

    function getWidestLimits(tools) {
        const limits = tools.map((tool) => tool.limits);
        const widest = limits.reduce((largest, current) => current.maxBytes > largest.maxBytes ? current : largest);

        return {
            ...widest,
            isTotal: false,
            maxFiles: Math.max(...limits.map(({ maxFiles }) => maxFiles))
        };
    }

    function takeWithinTotal(files, maxBytes) {
        let total = 0;

        return files.filter((file) => {
            if (total + file.size > maxBytes) return false;

            total += file.size;
            return true;
        });
    }

    function renderUploadFiles(zone, list, note, state, actions) {
        list.innerHTML = "";
        zone.classList.toggle("has-files", state.files.length > 0);
        state.files.forEach((file, index) => {
            const preview = createFilePreview(file, index, state.files.length, actions);
            preview.classList.toggle("is-new", !state.shownFiles.has(file));
            state.shownFiles.add(file);
            list.appendChild(preview);
        });
        renderUploadNote(note, state.files.length, state.validationMessage);
        if (window.lucide) window.lucide.createIcons();
    }

    function renderUploadNote(note, fileCount, validationMessage = "") {
        if (!note) return;

        if (validationMessage) {
            note.textContent = validationMessage;
            return;
        }

        note.textContent = fileCount
            ? translate("{count} arquivo(s) pronto(s) para converter", { count: fileCount })
            : note.dataset.defaultText || "";
    }

    function getSameExtensionFiles(currentFiles, files, allowsMultiple = true) {
        const existingFiles = Array.from(currentFiles || []);
        const incomingFiles = Array.from(files || []);
        if (!incomingFiles.length) return { files: existingFiles, message: "" };
        if (!allowsMultiple) return { files: incomingFiles.slice(0, 1), message: "" };

        const requiredExtension = getFileExtension(existingFiles[0] || incomingFiles[0]);
        if (!requiredExtension) {
            return { files: existingFiles, message: translate("Não foi possível identificar a extensão do arquivo.") };
        }

        const acceptedFiles = incomingFiles.filter((file) => getFileExtension(file) === requiredExtension);
        const rejectedCount = incomingFiles.length - acceptedFiles.length;
        return {
            files: existingFiles.concat(acceptedFiles),
            message: rejectedCount
                ? translate("Adicione apenas arquivos .{extension}. {count} arquivo(s) ignorado(s).", { extension: requiredExtension.toUpperCase(), count: rejectedCount })
                : ""
        };
    }

    function getFileExtension(file) {
        const name = String(file?.name || "");
        const dotIndex = name.lastIndexOf(".");
        if (dotIndex < 0 || dotIndex === name.length - 1) return "";
        return name.slice(dotIndex + 1).toLowerCase();
    }

    function restrictInputToFirstExtension(input, files) {
        const extension = getFileExtension(Array.from(files || [])[0]);
        if (extension) input.setAttribute("accept", `.${extension}`);
    }

    function restoreInputAccept(input, defaultAccept) {
        if (defaultAccept) {
            input.setAttribute("accept", defaultAccept);
            return;
        }
        input.removeAttribute("accept");
    }

    function syncUploadInput(input, files) {
        if (typeof DataTransfer === "undefined") return false;

        try {
            const transfer = new DataTransfer();
            files.forEach((file) => transfer.items.add(file));
            input.files = transfer.files;
            return true;
        } catch {
            return false;
        }
    }

    function addUploadDragEvents(zone, acceptFiles) {
        addUploadStateEvents(zone, ["dragenter", "dragover"], true);
        addUploadStateEvents(zone, ["dragleave", "drop"], false);
        zone.addEventListener("drop", (event) => {
            const files = event.dataTransfer?.files;
            if (files?.length) acceptFiles(files);
        });
    }

    function addUploadStateEvents(zone, eventNames, isDragging) {
        eventNames.forEach((eventName) => {
            zone.addEventListener(eventName, (event) => {
                event.preventDefault();
                zone.classList.toggle("is-dragging", isDragging);
            });
        });
    }

    function openUploadPicker(event, input) {
        event.preventDefault();
        event.stopPropagation();
        input.click();
    }

    function createFilePreview(file, index, total, actions) {
        const item = document.createElement("li");
        item.className = "file-preview";
        item.style.animationDelay = `${Math.min(index, 6) * 70}ms`;

        const name = document.createElement("span");
        name.className = "file-name file-name-safe";
        name.textContent = file.name;

        const size = document.createElement("span");
        size.className = "file-size";
        size.textContent = window.BoostUtils.formatBytes(file.size);

        item.append(window.BoostThumbnails.create(file), name, size);

        if (total > 1) {
            item.draggable = true;
            addReorderEvents(item, index, actions);
            item.appendChild(createMoveControls(file, index, total, actions));
        }

        const removeButton = createFileAction("x", translate("Remover {name}", { name: file.name }), () => {
            actions.remove(index);
            return () => actions.focusFile(index, ".file-remove");
        });
        removeButton.classList.add("file-remove");
        item.appendChild(removeButton);
        return item;
    }

    function createIcon(name) {
        const glyph = document.createElement("i");
        glyph.setAttribute("data-lucide", name);
        glyph.setAttribute("aria-hidden", "true");
        return glyph;
    }

    function createMoveControls(file, index, total, actions) {
        const controls = document.createElement("span");
        const moveTo = (target, selector) => () => {
            actions.move(index, target);
            return () => actions.focusFile(target, selector);
        };
        const backButton = createFileAction("chevron-left", translate("Mover {name} para trás", { name: file.name }), moveTo(index - 1, ".file-move-back"));
        const position = document.createElement("span");
        const forwardButton = createFileAction("chevron-right", translate("Mover {name} para frente", { name: file.name }), moveTo(index + 1, ".file-move-forward"));

        controls.className = "file-move-controls";
        position.textContent = String(index + 1);
        backButton.classList.add("file-move-back");
        forwardButton.classList.add("file-move-forward");
        backButton.disabled = index === 0;
        forwardButton.disabled = index === total - 1;
        controls.append(backButton, position, forwardButton);
        return controls;
    }

    function createFileAction(iconName, label, onClick) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "file-action";
        button.setAttribute("aria-label", label);
        button.title = label;
        button.appendChild(createIcon(iconName));
        button.addEventListener("click", (event) => {
            event.preventDefault();
            event.stopPropagation();
            const restoreFocus = onClick();
            const usedKeyboard = event.detail === 0;

            if (usedKeyboard) restoreFocus();
        });
        return button;
    }

    function addReorderEvents(item, index, actions) {
        item.addEventListener("dragstart", (event) => {
            event.stopPropagation();
            event.dataTransfer.effectAllowed = "move";
            event.dataTransfer.setData("text/x-boost-file-index", String(index));
            item.classList.add("is-moving");
        });
        item.addEventListener("dragend", () => item.classList.remove("is-moving"));
        item.addEventListener("dragover", (event) => {
            if (!event.dataTransfer.types.includes("text/x-boost-file-index")) return;

            event.preventDefault();
            event.stopPropagation();
            item.classList.add("is-drop-target");
        });
        item.addEventListener("dragleave", () => item.classList.remove("is-drop-target"));
        item.addEventListener("drop", (event) => {
            const from = event.dataTransfer.getData("text/x-boost-file-index");

            if (from === "") return;

            event.preventDefault();
            event.stopPropagation();
            item.classList.remove("is-drop-target");
            actions.move(Number(from), index);
        });
    }

    function initLoadingForms() {
        document.querySelectorAll("form[data-loading-form]").forEach((form) => {
            const button = form.querySelector('button[type="submit"]');
            if (!button) return;

            form.addEventListener("submit", (event) => {
                if (button.classList.contains("is-loading")) {
                    event.preventDefault();
                    return;
                }

                setButtonLoading(button, true);
            });
            onPageRestored(() => setButtonLoading(button, false));
        });
    }

    function initOptionDependencies() {
        document.querySelectorAll("[data-visible-when]").forEach((field) => {
            const [name, value] = field.dataset.visibleWhen.split("=");
            const control = field.closest("form")?.elements[name];
            if (!control) return;

            const update = () => {
                const isVisible = control.value === value;
                field.hidden = !isVisible;
                field.querySelectorAll("input, select").forEach((input) => {
                    input.disabled = !isVisible;
                });
            };

            control.addEventListener("change", update);
            window.addEventListener("pageshow", update);
            update();
        });
    }

    function showHeroThumbnails(container, files) {
        if (!container) return;

        container.hidden = files.length === 0;
        container.replaceChildren(...files.slice(0, MAX_HERO_THUMBNAILS).map(window.BoostThumbnails.create));
        if (window.lucide) window.lucide.createIcons();
    }

    function initHeroUpload() {
        const form = document.querySelector("[data-hero-upload-form]");
        if (!form) return;

        const input = form.querySelector("#hero-upload-file");
        const dropzone = form.querySelector(".hero-upload-dropzone");
        const selectedFile = form.querySelector("[data-hero-selected-file]");
        const thumbnails = form.querySelector("[data-hero-thumbnails]");
        const uploadTitle = form.querySelector("[data-hero-upload-title]");
        const uploadButtonLabel = form.querySelector("[data-hero-upload-button-label]");
        const addFilesButton = form.querySelector("[data-hero-add-files]");
        const uploadLimit = form.querySelector("[data-hero-upload-limit]");
        const panel = form.querySelector("[data-hero-conversion-panel]");
        const optionsList = form.querySelector("[data-hero-conversion-options]");
        const message = form.querySelector("[data-hero-upload-message]");
        const defaultHeroAccept = input?.getAttribute("accept") || "";

        if (!input || !dropzone || !panel || !optionsList) return;

        let heroFiles = Array.from(input.files || []);
        let shouldAppendHeroFiles = false;
        let selectedTool = null;
        let isSending = false;

        window.BoostFileHandoff.discardExpired();

        const setMessage = (text) => {
            if (!message) return;
            message.textContent = text || "";
        };

        const setSelectedFiles = (files) => {
            if (!selectedFile) return;
            const fileList = Array.from(files || []);
            showHeroThumbnails(thumbnails, fileList);
            const hasFiles = fileList.length > 0;
            form.classList.toggle("has-file", hasFiles);
            if (addFilesButton) addFilesButton.hidden = !hasFiles;
            if (uploadLimit) uploadLimit.hidden = hasFiles;
            if (!fileList.length) {
                selectedFile.hidden = true;
                selectedFile.textContent = "";
                selectedFile.removeAttribute("title");
                if (uploadTitle) uploadTitle.textContent = translate("Arraste seu arquivo aqui");
                if (uploadButtonLabel) uploadButtonLabel.textContent = translate("Selecionar arquivo");
                return;
            }

            const totalSize = fileList.reduce((sum, currentFile) => sum + currentFile.size, 0);
            const firstFile = fileList[0];
            selectedFile.hidden = false;
            selectedFile.textContent = fileList.length === 1
                ? `${firstFile.name} - ${window.BoostUtils.formatBytes(firstFile.size)}`
                : translate("{count} arquivos selecionados - {size}", { count: fileList.length, size: window.BoostUtils.formatBytes(totalSize) });
            selectedFile.title = fileList.map((currentFile) => currentFile.name).join(", ");
            if (uploadTitle) uploadTitle.textContent = translate("Arquivo pronto para converter");
            if (uploadButtonLabel) uploadButtonLabel.textContent = translate("Trocar arquivo");
        };

        const setHeroFiles = (files, shouldAppend = false) => {
            const baseFiles = shouldAppend ? heroFiles : [];
            const result = getSameExtensionFiles(baseFiles, files, true);
            heroFiles = result.files;
            if (!syncUploadInput(input, heroFiles)) heroFiles = Array.from(input.files || []);
            restoreInputAccept(input, defaultHeroAccept);
            return result.message;
        };

        const resetOptions = () => {
            selectedTool = null;
            form.classList.remove("has-conversions");
            panel.hidden = true;
            optionsList.innerHTML = "";
        };

        const setUnknownFormatMessage = (extension, toolsUrl) => {
            if (!message) return;
            const link = document.createElement("a");
            link.href = toolsUrl || "/tools";
            link.textContent = translate("Ver todas as ferramentas");
            message.replaceChildren(`${translate("Ainda não convertemos .{extension}.", { extension })} `, link);
        };

        const createSubmitOption = (tool) => {
            const button = document.createElement("button");
            button.type = "submit";
            button.addEventListener("click", () => {
                selectedTool = tool;
            });
            return button;
        };

        const createPageOption = (tool) => {
            const link = document.createElement("a");
            link.href = tool.page_url;
            link.classList.add("is-page-link");
            link.addEventListener("click", (event) => {
                const opensElsewhere = event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;
                if (opensElsewhere) return;

                event.preventDefault();
                openToolPage(tool.page_url);
            });
            return link;
        };

        const openToolPage = async (pageUrl) => {
            if (isSending) return;

            setSending(true);
            setMessage(translate("Levando seu arquivo para a ferramenta"));
            await window.BoostFileHandoff.sendFiles(heroFiles, pageUrl);
            window.location.assign(pageUrl);
        };

        const getOptionHint = (tool) => {
            if (tool.submit_directly) return tool.output === tool.name ? translate("Converter agora") : tool.name;
            if (tool.pro_only && !tool.needs_options) return translate("Exclusivo PRO: ver na página");
            return translate("Ajustar opções na página");
        };

        const createOption = (tool) => {
            const option = tool.submit_directly ? createSubmitOption(tool) : createPageOption(tool);
            option.classList.add("hero-upload-output-option");
            option.dataset.route = tool.route;

            const output = document.createElement("span");
            output.textContent = tool.output || tool.name;
            if (tool.pro_only) {
                const badge = document.createElement("em");
                badge.className = "hero-upload-pro-badge";
                badge.textContent = "PRO";
                output.append(" ", badge);
            }

            const hint = document.createElement("small");
            hint.textContent = getOptionHint(tool);
            option.append(output, hint);
            return option;
        };

        const renderOptions = (tools, extension, toolsUrl) => {
            resetOptions();

            if (!tools.length) {
                setUnknownFormatMessage(extension, toolsUrl);
                return;
            }

            form.classList.add("has-conversions");
            panel.hidden = false;
            optionsList.replaceChildren(...tools.map(createOption));
            setMessage(translate("Escolha uma saída para converter agora."));
        };

        const fetchConversions = async (extension) => {
            const response = await fetch(`/api/conversion-options?extension=${encodeURIComponent(extension)}`);
            if (!response.ok) throw new Error("Erro ao buscar conversões.");
            return response.json();
        };

        const loadConversions = async (validationMessage = "") => {
            const file = heroFiles[0];
            resetOptions();
            setSelectedFiles(heroFiles);

            if (!file) {
                setMessage("");
                return;
            }

            const extension = getFileExtension(file);
            if (!extension) {
                setMessage(translate("Não consegui identificar o formato do arquivo."));
                return;
            }

            setMessage(translate("Buscando conversões disponíveis..."));

            try {
                const data = await fetchConversions(extension);
                renderOptions(data.tools || [], extension, data.tools_url);
                if (validationMessage) setMessage(validationMessage);
            } catch {
                resetOptions();
                setMessage(translate("Não foi possível carregar as conversões agora."));
            }
        };

        ["dragenter", "dragover"].forEach((eventName) => {
            dropzone.addEventListener(eventName, (event) => {
                event.preventDefault();
                dropzone.classList.add("is-dragging");
            });
        });

        ["dragleave", "drop"].forEach((eventName) => {
            dropzone.addEventListener(eventName, (event) => {
                event.preventDefault();
                dropzone.classList.remove("is-dragging");
            });
        });

        dropzone.addEventListener("drop", (event) => {
            const files = event.dataTransfer.files;
            if (!files?.length) return;

            const validationMessage = setHeroFiles(files, true);
            loadConversions(validationMessage);
        });

        input.addEventListener("change", () => {
            const validationMessage = setHeroFiles(input.files, shouldAppendHeroFiles);
            shouldAppendHeroFiles = false;
            loadConversions(validationMessage);
        });
        input.addEventListener("cancel", () => {
            shouldAppendHeroFiles = false;
            restoreInputAccept(input, defaultHeroAccept);
        });

        if (addFilesButton) {
            addFilesButton.addEventListener("click", (event) => {
                event.preventDefault();
                event.stopPropagation();
                shouldAppendHeroFiles = true;
                restrictInputToFirstExtension(input, heroFiles);
                input.click();
            });
            addFilesButton.addEventListener("keydown", (event) => {
                if (event.key !== "Enter" && event.key !== " ") return;
                event.preventDefault();
                event.stopPropagation();
                shouldAppendHeroFiles = true;
                restrictInputToFirstExtension(input, heroFiles);
                input.click();
            });
        }

        const reviewDriveFiles = async (files) => {
            const compatible = getSameExtensionFiles(heroFiles, files, true);
            const extension = getFileExtension(compatible.files[0]);
            if (!extension) return { files: [], message: compatible.message };

            const { tools } = await fetchConversions(extension);
            if (!tools.length) return { files: [], message: translate("Ainda não convertemos .{extension}.", { extension }) };

            const withinPlan = applyPlanLimits(compatible.files, getWidestLimits(tools));

            return {
                files: withinPlan.files,
                message: [compatible.message, withinPlan.message].filter(Boolean).join(" ")
            };
        };

        window.BoostDrive?.connect(form, {
            getAccepted: () => heroFiles.length ? [getFileExtension(heroFiles[0])] : [],
            getFreeSlots: () => Infinity,
            getNames: () => heroFiles.map((file) => file.name),
            review: reviewDriveFiles,
            receive(files, review) {
                if (!files.length) {
                    setMessage(review.message);
                    return;
                }

                const validationMessage = setHeroFiles(files, true);
                loadConversions([review.message, validationMessage].filter(Boolean).join(" "));
            },
            showMessage: setMessage,
            setReceiving(isReceiving) {
                panel.inert = isReceiving;
            }
        });

        const setSending = (sending) => {
            isSending = sending;
            form.classList.toggle("is-submitting", sending);
        };

        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            if (isSending) return;

            if (!input.files?.length) {
                setMessage(translate("Selecione um arquivo primeiro."));
                return;
            }

            if (!selectedTool) {
                setMessage(translate("Escolha uma saída antes de converter."));
                return;
            }

            const withinPlan = applyPlanLimits(heroFiles, selectedTool.limits, REFUSED_FILES_MESSAGES);

            if (withinPlan.blocked) {
                setMessage(withinPlan.message);
                return;
            }

            setSending(true);
            setMessage(translate("Enviando"));

            try {
                await window.BoostUpload.submitUpload(form, selectedTool.route, (percent) => {
                    setMessage(window.BoostUpload.getProgressLabel(percent));
                });
            } catch (error) {
                setSending(false);
                setMessage(error.message);
            }
        });
        onPageRestored(() => {
            setSending(false);
            if (!panel.hidden) setMessage(translate("Escolha uma saída para converter agora."));
        });
    }

    function initAuthToggle() {
        const authContainer = document.getElementById("auth-container");
        const registerButton = document.getElementById("register");
        const loginButton = document.getElementById("login");

        if (!authContainer || !registerButton || !loginButton) return;

        registerButton.addEventListener("click", () => {
            authContainer.classList.add("active");
            history.replaceState(null, "", "/registrar");
        });

        loginButton.addEventListener("click", () => {
            authContainer.classList.remove("active");
            history.replaceState(null, "", "/login");
        });
    }

    window.BoostForms = {
        initHeroUpload,
        initAuthToggle,
        initLoadingForms,
        initOptionDependencies,
        initUploadZones,
        getFileExtension,
        getSameExtensionFiles
    };
})();
