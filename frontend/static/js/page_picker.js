(function () {
    const { translate } = window.BoostI18n;
    const PAGE_WIDTH = 260;
    const DRAG_TYPE = "text/x-boost-page";

    function initPagePickers() {
        document.querySelectorAll("[data-page-picker]").forEach(initPagePicker);
    }

    function initPagePicker(picker) {
        const form = picker.closest("form");
        const field = form?.elements[picker.dataset.pageField];
        const grid = picker.querySelector("[data-page-grid]");
        const status = picker.querySelector("[data-page-status]");

        if (!field || !grid || !status) return;

        const isOrder = picker.dataset.pagePicker === "order";
        const state = { file: null, pageCount: 0, selected: new Set(), order: [], cards: [] };

        const showStatus = () => {
            status.textContent = isOrder ? "" : describeSelection(picker.dataset.pagePicker, state.selected.size, state.pageCount);
        };

        const writeField = () => {
            field.value = isOrder ? formatOrder(state.order) : formatPages(Array.from(state.selected).sort((a, b) => a - b));
            showStatus();
        };

        const showSelection = () => {
            state.cards.forEach((card, index) => {
                const isSelected = state.selected.has(index + 1);
                card.classList.toggle("is-selected", isSelected);
                card.querySelector(".page-card-toggle").setAttribute("aria-pressed", String(isSelected));
            });
            showStatus();
        };

        const showOrder = () => grid.append(...state.order.map((page) => state.cards[page - 1]));

        const readField = () => {
            const pages = parsePages(field.value, state.pageCount, isOrder);

            if (isOrder) {
                state.order = completeOrder(pages, state.pageCount);
                showOrder();
                return;
            }

            state.selected = new Set(pages);
            showSelection();
        };

        const togglePage = (page) => {
            if (!state.selected.delete(page)) state.selected.add(page);
            showSelection();
            writeField();
        };

        const movePage = (page, position) => {
            const target = Math.max(0, Math.min(position, state.order.length - 1));

            state.order.splice(state.order.indexOf(page), 1);
            state.order.splice(target, 0, page);
            showOrder();
            writeField();
        };

        const createCard = (page, file) => {
            const thumbnail = createPageThumbnail(page, file);

            return isOrder
                ? createOrderCard(page, thumbnail, (offset) => movePage(page, state.order.indexOf(page) + offset), (source) => movePage(source, state.order.indexOf(page)))
                : createToggleCard(page, thumbnail, () => togglePage(page));
        };

        const loadFile = async (file) => {
            if (state.file) field.value = field.defaultValue;
            state.file = file;
            picker.hidden = true;
            grid.replaceChildren();
            if (!file) return;

            try {
                const pageCount = await window.BoostPdf.getPageCount(file);
                if (state.file !== file) return;

                state.pageCount = pageCount;
                state.cards = Array.from({ length: pageCount }, (_item, index) => createCard(index + 1, file));
                grid.append(...state.cards);
                picker.hidden = false;
                readField();
                window.lucide?.createIcons();
            } catch {
                picker.hidden = true;
            }
        };

        form.addEventListener("boost:files-changed", (event) => {
            const [file = null] = event.detail.files;
            picker.classList.toggle("has-many-files", event.detail.files.length > 1);
            if (file !== state.file) loadFile(file);
        });
        field.addEventListener("input", readField);
    }

    function createPageThumbnail(page, file) {
        const thumbnail = document.createElement("span");
        thumbnail.className = "page-card-thumbnail is-reading";

        whenVisible(thumbnail, async () => {
            try {
                thumbnail.replaceChildren(await window.BoostPdf.renderPage(file, page, PAGE_WIDTH));
            } catch {
                thumbnail.replaceChildren();
            } finally {
                thumbnail.classList.remove("is-reading");
            }
        });

        return thumbnail;
    }

    function whenVisible(element, action) {
        if (typeof IntersectionObserver === "undefined") {
            action();
            return;
        }

        const observer = new IntersectionObserver((entries) => {
            if (!entries.some((entry) => entry.isIntersecting)) return;

            observer.disconnect();
            action();
        }, { rootMargin: "150px" });

        observer.observe(element);
    }

    function createCardElement(page) {
        const card = document.createElement("li");
        const label = document.createElement("span");

        card.className = "page-card";
        label.className = "page-card-number";
        label.textContent = String(page);

        return { card, label };
    }

    function createToggleCard(page, thumbnail, onToggle) {
        const { card, label } = createCardElement(page);
        const button = document.createElement("button");

        button.type = "button";
        button.className = "page-card-toggle";
        button.setAttribute("aria-label", translate("Página {page}", { page }));
        button.setAttribute("aria-pressed", "false");
        button.append(thumbnail, label);
        button.addEventListener("click", onToggle);
        card.appendChild(button);

        return card;
    }

    function createOrderCard(page, thumbnail, onMove, onReceive) {
        const { card, label } = createCardElement(page);
        const controls = document.createElement("span");

        controls.className = "page-card-controls";
        controls.append(
            createMoveButton("chevron-left", translate("Mover página {page} para trás", { page }), () => onMove(-1)),
            label,
            createMoveButton("chevron-right", translate("Mover página {page} para frente", { page }), () => onMove(1))
        );
        card.draggable = true;
        card.append(thumbnail, controls);
        addDragEvents(card, page, onReceive);

        return card;
    }

    function createMoveButton(iconName, label, onClick) {
        const button = document.createElement("button");
        const icon = document.createElement("i");

        button.type = "button";
        button.className = "file-action";
        button.setAttribute("aria-label", label);
        icon.setAttribute("data-lucide", iconName);
        icon.setAttribute("aria-hidden", "true");
        button.appendChild(icon);
        button.addEventListener("click", () => {
            onClick();
            button.focus();
        });

        return button;
    }

    function addDragEvents(card, page, onReceive) {
        card.addEventListener("dragstart", (event) => {
            event.dataTransfer.effectAllowed = "move";
            event.dataTransfer.setData(DRAG_TYPE, String(page));
            card.classList.add("is-moving");
        });
        card.addEventListener("dragend", () => card.classList.remove("is-moving"));
        card.addEventListener("dragover", (event) => {
            if (!event.dataTransfer.types.includes(DRAG_TYPE)) return;

            event.preventDefault();
            card.classList.add("is-drop-target");
        });
        card.addEventListener("dragleave", () => card.classList.remove("is-drop-target"));
        card.addEventListener("drop", (event) => {
            const source = Number(event.dataTransfer.getData(DRAG_TYPE));

            card.classList.remove("is-drop-target");
            if (!source) return;

            event.preventDefault();
            onReceive(source);
        });
    }

    function replaceTypedWords(text) {
        return text
            .replace(/p[áa]g(?:ina|e)?s?(?![a-zà-ú])\.?/gi, " ")
            .trim()
            .replace(/\.$/, "")
            .replace(/[-\u2010-\u2015\u2212]+/g, "-")
            .replace(/(\d)\s*(?:at[ée]|ao|a|à|to|through|hasta|al)\s*(?=\d)/gi, "$1-")
            .replace(/(\d)\s*(?:e|y|and)\s*(?=\d)/gi, "$1,");
    }

    function parsePages(text, pageCount, keepDirection) {
        const pages = replaceTypedWords(text).split(/[,;]/).flatMap((part) => {
            const match = part.match(/^\s*(\d+)\s*(?:-\s*(\d+)\s*)?$/);
            if (!match) return [];

            const start = Number(match[1]);
            const end = Number(match[2] || match[1]);
            if (Math.min(start, end) < 1 || Math.max(start, end) > pageCount) return [];

            const range = Array.from({ length: Math.abs(end - start) + 1 }, (_item, index) => Math.min(start, end) + index);
            return keepDirection && start > end ? range.reverse() : range;
        });

        return Array.from(new Set(pages));
    }

    function completeOrder(pages, pageCount) {
        const chosen = new Set(pages);
        const others = Array.from({ length: pageCount }, (_item, index) => index + 1).filter((page) => !chosen.has(page));

        return pages.concat(others);
    }

    function formatOrder(order) {
        let end = order.length;

        while (end > 0 && isNaturalEnding(order, end - 1)) end -= 1;

        return end ? formatPages(order.slice(0, end)) : `1-${order.length}`;
    }

    function isNaturalEnding(order, start) {
        return start === order.length - 1 || order[start] < order[start + 1];
    }

    function formatPages(pages) {
        const ranges = [];

        pages.forEach((page) => {
            const last = ranges.at(-1);

            if (last && last[1] + 1 === page) last[1] = page;
            else ranges.push([page, page]);
        });

        return ranges.map(([start, end]) => (start === end ? String(start) : `${start}-${end}`)).join(",");
    }

    function describeSelection(mode, selectedCount, pageCount) {
        if (!selectedCount && mode === "apply") return translate("Vale para todas as {total} páginas", { total: pageCount });
        if (!selectedCount) return translate("Nenhuma página marcada");
        if (selectedCount === 1) return translate("1 página marcada de {total}", { total: pageCount });

        return translate("{count} páginas marcadas de {total}", { count: selectedCount, total: pageCount });
    }

    initPagePickers();
})();
