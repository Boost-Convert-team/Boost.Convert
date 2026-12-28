(function () {
    const { translatable, translate } = window.BoostI18n;
    const MAX_DATA_URL_LENGTH = 400000;
    const EXPORT_PAD_WIDTH = 1200;
    const PEN_WIDTH = 0.008;
    const MIN_INK_SIZE = 0.04;
    const INK_COLOR = "#111111";
    const MAX_IMAGE_SIDE = 1000;
    const IMAGE_TYPES = ["image/png", "image/jpeg"];
    const LIGHT_MAP_SIDE = 32;
    const MIN_PAPER_WHITENESS = 110;
    const MIN_SHADOW_RATIO = 0.7;
    const PAPER_RATIO = 0.86;
    const INK_RATIO = 0.6;
    const VISIBLE_ALPHA = 24;
    const POSITION_SCALE = 1000;
    const MIN_WIDTH = 50;
    const DEFAULT_WIDTH = 300;
    const DEFAULT_MAX_HEIGHT = 120;
    const DEFAULT_BOTTOM = 880;
    const MOVE_STEP = 10;
    const RESIZE_STEP = 20;
    const MOVES_BY_KEY = {
        ArrowLeft: [-MOVE_STEP, 0],
        ArrowRight: [MOVE_STEP, 0],
        ArrowUp: [0, -MOVE_STEP],
        ArrowDown: [0, MOVE_STEP]
    };
    const RESIZES_BY_KEY = { "+": RESIZE_STEP, "=": RESIZE_STEP, "-": -RESIZE_STEP };
    const MESSAGES = {
        noFile: translate("Adicione um PDF para escolher onde a assinatura vai ficar."),
        loading: translate("Abrindo a página..."),
        noSignature: translate("Desenhe ou envie sua assinatura para colocá-la na página."),
        ready: translate("Arraste a assinatura até o lugar certo. Puxe a bolinha laranja para mudar o tamanho."),
        noPreview: translatable("Não foi possível mostrar este PDF aqui. A assinatura vai ficar na parte de baixo da página {page}."),
        missingDrawing: translate("Falta a assinatura. Desenhe no quadro ou envie uma imagem antes de continuar."),
        missingImage: translate("Falta a assinatura. Escolha a imagem ou desenhe no quadro antes de continuar."),
        wrongType: translate("Use uma imagem PNG ou JPG."),
        brokenImage: translate("Não foi possível abrir esta imagem. Tente outra em PNG ou JPG."),
        blankImage: translate("Não encontramos a assinatura nesta imagem. Use uma foto mais nítida, em papel branco.")
    };

    function initSignatureField(field) {
        const form = field.closest("form");
        const find = (name) => field.querySelector(`[data-signature-${name}]`);
        const imageInput = form.elements.signature_image;
        const error = find("error");
        const signatures = { draw: null, upload: null };
        const placement = createPlacement(find, form.elements);
        let source = "draw";

        const showError = (message) => {
            error.textContent = message;
            error.hidden = !message;
        };

        const useSignature = () => {
            const signature = signatures[source];

            imageInput.value = signature?.dataUrl || "";
            placement.setSignature(signature);
            showError("");
        };

        initTabs(field, (selected) => {
            source = selected;
            useSignature();
        });
        initDrawingPad(find, (signature) => {
            signatures.draw = signature;
            useSignature();
        });
        initImageUpload(find, (signature) => {
            signatures.upload = signature;
            useSignature();
        }, showError);

        form.addEventListener("boost:files-changed", (event) => placement.setFiles(event.detail.files));
        form.addEventListener("submit", (event) => {
            if (imageInput.value) return;

            event.preventDefault();
            event.stopImmediatePropagation();
            showError(source === "draw" ? MESSAGES.missingDrawing : MESSAGES.missingImage);
            error.scrollIntoView({ block: "center" });
        }, true);
        placement.setFiles(Array.from(form.elements.files?.files || []));
    }

    function initTabs(field, onSelect) {
        const tabs = Array.from(field.querySelectorAll("[data-signature-tab]"));

        const select = (selected) => {
            tabs.forEach((tab) => {
                const isSelected = tab === selected;
                const panel = field.querySelector(`[data-signature-panel="${tab.dataset.signatureTab}"]`);

                tab.setAttribute("aria-selected", String(isSelected));
                tab.tabIndex = isSelected ? 0 : -1;
                panel.hidden = !isSelected;
            });
            onSelect(selected.dataset.signatureTab);
        };

        tabs.forEach((tab, index) => {
            tab.addEventListener("click", () => select(tab));
            tab.addEventListener("keydown", (event) => {
                if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;

                const next = tabs[(index + 1) % tabs.length];

                event.preventDefault();
                next.focus();
                select(next);
            });
        });
    }

    function initDrawingPad(find, onChange) {
        const canvas = find("canvas");
        const hint = find("pad-hint");
        const clearButton = find("clear");
        let strokes = [];
        let activeStroke = null;

        const redraw = () => {
            const width = Math.round(canvas.clientWidth * getPixelRatio());

            if (!width) return;

            canvas.width = width;
            canvas.height = Math.round(width * getPadRatio(canvas));
            paintStrokes(canvas.getContext("2d"), strokes, width);
            hint.hidden = strokes.length > 0;
            clearButton.hidden = strokes.length === 0;
        };

        const finishStroke = () => {
            if (!activeStroke) return;

            activeStroke = null;
            onChange(exportDrawing(strokes, getPadRatio(canvas)));
        };

        canvas.addEventListener("pointerdown", (event) => {
            if (!event.isPrimary || event.button !== 0) return;

            event.preventDefault();
            canvas.setPointerCapture(event.pointerId);
            activeStroke = [readPadPoint(canvas, event)];
            strokes.push(activeStroke);
            redraw();
        });
        canvas.addEventListener("pointermove", (event) => {
            if (!activeStroke || !event.isPrimary) return;

            const moves = event.getCoalescedEvents?.() || [];

            activeStroke.push(...(moves.length ? moves : [event]).map((move) => readPadPoint(canvas, move)));
            redraw();
        });
        canvas.addEventListener("pointerup", finishStroke);
        canvas.addEventListener("pointercancel", finishStroke);
        clearButton.addEventListener("click", () => {
            strokes = [];
            redraw();
            onChange(null);
        });
        new ResizeObserver(redraw).observe(canvas);
    }

    function getPixelRatio() {
        return Math.min(window.devicePixelRatio || 1, 2);
    }

    function getPadRatio(canvas) {
        return canvas.clientHeight / canvas.clientWidth;
    }

    function readPadPoint(canvas, event) {
        const box = canvas.getBoundingClientRect();

        return {
            x: (event.clientX - box.left) / box.width,
            y: (event.clientY - box.top) / box.width
        };
    }

    function paintStrokes(context, strokes, scale) {
        context.lineCap = "round";
        context.lineJoin = "round";
        context.lineWidth = PEN_WIDTH * scale;
        context.strokeStyle = INK_COLOR;
        strokes.forEach((stroke) => paintStroke(context, stroke, scale));
    }

    function paintStroke(context, stroke, scale) {
        const last = stroke[stroke.length - 1];

        context.beginPath();
        context.moveTo(stroke[0].x * scale, stroke[0].y * scale);

        for (let index = 1; index < stroke.length - 1; index += 1) {
            const point = stroke[index];
            const next = stroke[index + 1];

            context.quadraticCurveTo(
                point.x * scale,
                point.y * scale,
                ((point.x + next.x) / 2) * scale,
                ((point.y + next.y) / 2) * scale
            );
        }

        context.lineTo(last.x * scale, last.y * scale);
        context.stroke();
    }

    function exportDrawing(strokes, padRatio) {
        const points = strokes.flat();
        const left = Math.max(getSmallest(points, "x") - PEN_WIDTH, 0);
        const top = Math.max(getSmallest(points, "y") - PEN_WIDTH, 0);
        const right = Math.min(getLargest(points, "x") + PEN_WIDTH, 1);
        const bottom = Math.min(getLargest(points, "y") + PEN_WIDTH, padRatio);

        if (Math.max(right - left, bottom - top) < MIN_INK_SIZE) return null;

        const canvas = createCanvas((right - left) * EXPORT_PAD_WIDTH, (bottom - top) * EXPORT_PAD_WIDTH);
        const context = canvas.getContext("2d");

        context.translate(-left * EXPORT_PAD_WIDTH, -top * EXPORT_PAD_WIDTH);
        paintStrokes(context, strokes, EXPORT_PAD_WIDTH);

        return createSignature(canvas);
    }

    function getSmallest(points, axis) {
        return points.reduce((smallest, point) => Math.min(smallest, point[axis]), Infinity);
    }

    function getLargest(points, axis) {
        return points.reduce((largest, point) => Math.max(largest, point[axis]), -Infinity);
    }

    function createCanvas(width, height) {
        const canvas = document.createElement("canvas");

        canvas.width = Math.max(Math.round(width), 1);
        canvas.height = Math.max(Math.round(height), 1);

        return canvas;
    }

    function createSignature(canvas) {
        let fitted = canvas;
        let dataUrl = fitted.toDataURL("image/png");

        while (dataUrl.length > MAX_DATA_URL_LENGTH) {
            fitted = scaleCanvas(fitted, 0.8);
            dataUrl = fitted.toDataURL("image/png");
        }

        return { dataUrl, ratio: fitted.height / fitted.width };
    }

    function scaleCanvas(source, scale) {
        const canvas = createCanvas(source.width * scale, source.height * scale);
        const context = canvas.getContext("2d");

        context.imageSmoothingQuality = "high";
        context.drawImage(source, 0, 0, canvas.width, canvas.height);

        return canvas;
    }

    function initImageUpload(find, onChange, showError) {
        const input = find("file");
        const image = find("upload-image");
        const label = find("upload-label");

        const showSignature = (signature) => {
            image.hidden = !signature;
            label.textContent = signature ? translate("Trocar imagem") : translate("Escolher imagem da assinatura");

            if (signature) image.src = signature.dataUrl;

            onChange(signature);
        };

        input.addEventListener("change", async () => {
            const file = input.files[0];

            if (!file) return;

            input.value = "";

            try {
                showSignature(await readImageSignature(file));
            } catch (error) {
                showSignature(null);
                showError(error.message);
            }
        });
    }

    async function readImageSignature(file) {
        if (!IMAGE_TYPES.includes(file.type)) throw new Error(MESSAGES.wrongType);

        const canvas = trimCanvas(removePaper(drawImageFile(await loadImage(file))));

        if (!canvas) throw new Error(MESSAGES.blankImage);

        return createSignature(canvas);
    }

    function loadImage(file) {
        return new Promise((resolve, reject) => {
            const fail = () => reject(new Error(MESSAGES.brokenImage));
            const reader = new FileReader();
            const image = new Image();

            image.addEventListener("load", () => resolve(image));
            image.addEventListener("error", fail);
            reader.addEventListener("load", () => {
                image.src = reader.result;
            });
            reader.addEventListener("error", fail);
            reader.readAsDataURL(file);
        });
    }

    function drawImageFile(image) {
        const scale = Math.min(MAX_IMAGE_SIDE / Math.max(image.naturalWidth, image.naturalHeight), 1);
        const canvas = createCanvas(image.naturalWidth * scale, image.naturalHeight * scale);
        const context = canvas.getContext("2d", { willReadFrequently: true });

        context.imageSmoothingQuality = "high";
        context.drawImage(image, 0, 0, canvas.width, canvas.height);

        return canvas;
    }

    function removePaper(canvas) {
        const context = canvas.getContext("2d");
        const picture = context.getImageData(0, 0, canvas.width, canvas.height);
        const paperWhiteness = findPaperWhiteness(picture.data);

        if (hasTransparency(picture.data) || paperWhiteness < MIN_PAPER_WHITENESS) return canvas;

        const light = createLightMap(canvas);

        for (let index = 0; index < picture.data.length; index += 4) {
            const localPaper = Math.max(getWhiteness(light, index), paperWhiteness * MIN_SHADOW_RATIO);
            const ratio = getWhiteness(picture.data, index) / localPaper;
            const opacity = (PAPER_RATIO - ratio) / (PAPER_RATIO - INK_RATIO);

            picture.data[index + 3] = Math.round(255 * Math.min(Math.max(opacity, 0), 1));
        }

        context.putImageData(picture, 0, 0);

        return canvas;
    }

    function hasTransparency(pixels) {
        for (let index = 3; index < pixels.length; index += 4) {
            if (pixels[index] < 255) return true;
        }

        return false;
    }

    function getWhiteness(pixels, index) {
        return Math.min(pixels[index], pixels[index + 1], pixels[index + 2]);
    }

    function findPaperWhiteness(pixels) {
        const counts = new Array(256).fill(0);

        for (let index = 0; index < pixels.length; index += 4) counts[getWhiteness(pixels, index)] += 1;

        const brighterPixels = pixels.length / 4 / 10;
        let whiteness = 255;

        for (let seen = counts[whiteness]; seen < brighterPixels; seen += counts[whiteness]) whiteness -= 1;

        return whiteness;
    }

    // A foto de um papel tem sombra: cada ponto é comparado com a luz média ao redor dele.
    function createLightMap(canvas) {
        let map = canvas;

        while (Math.max(map.width, map.height) > LIGHT_MAP_SIDE) map = scaleCanvas(map, 0.5);

        const enlarged = createCanvas(canvas.width, canvas.height);
        const context = enlarged.getContext("2d");

        context.imageSmoothingQuality = "high";
        context.drawImage(map, 0, 0, canvas.width, canvas.height);

        return context.getImageData(0, 0, canvas.width, canvas.height).data;
    }

    function trimCanvas(canvas) {
        const pixels = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
        let left = canvas.width;
        let top = canvas.height;
        let right = -1;
        let bottom = -1;

        for (let index = 0; index < canvas.width * canvas.height; index += 1) {
            if (pixels[index * 4 + 3] < VISIBLE_ALPHA) continue;

            const x = index % canvas.width;
            const y = Math.floor(index / canvas.width);

            left = Math.min(left, x);
            top = Math.min(top, y);
            right = Math.max(right, x);
            bottom = Math.max(bottom, y);
        }

        if (right < 0) return null;

        const trimmed = createCanvas(right - left + 1, bottom - top + 1);
        trimmed.getContext("2d").drawImage(canvas, -left, -top);

        return trimmed;
    }

    function createPlacement(find, inputs) {
        const hint = find("hint");
        const pages = find("pages");
        const pageInput = find("page-input");
        const pageTotal = find("page-total");
        const previousButton = find("previous");
        const nextButton = find("next");
        const stage = find("stage");
        const stagePage = find("stage-page");
        const box = find("box");
        const boxImage = find("box-image");
        const state = {
            files: [],
            pageNumber: 1,
            pageCount: 1,
            pageRatio: null,
            signature: null,
            position: { x: 350, y: 780, width: DEFAULT_WIDTH },
            isAdjusted: false,
            renderId: 0
        };

        const getHeight = (width) => width * state.signature.ratio / (state.pageRatio || Math.SQRT2);

        const getMaxWidth = (x, y) => Math.min(POSITION_SCALE - x, (POSITION_SCALE - y) / getHeight(1));

        const getDefaultPosition = () => {
            const width = Math.min(DEFAULT_WIDTH, DEFAULT_MAX_HEIGHT / getHeight(1));

            return {
                x: (POSITION_SCALE - width) / 2,
                y: DEFAULT_BOTTOM - getHeight(width),
                width
            };
        };

        const setPosition = (position) => {
            const width = Math.min(position.width, getMaxWidth(0, 0));

            state.position = {
                x: clamp(position.x, 0, POSITION_SCALE - width),
                y: clamp(position.y, 0, POSITION_SCALE - getHeight(width)),
                width
            };
            inputs.signature_x.value = Math.round(state.position.x);
            inputs.signature_y.value = Math.round(state.position.y);
            inputs.signature_width.value = Math.round(state.position.width);
            box.style.left = toPercent(state.position.x);
            box.style.top = toPercent(state.position.y);
            box.style.width = toPercent(state.position.width);
            box.style.height = toPercent(getHeight(state.position.width));
        };

        const adjust = (position) => {
            state.isAdjusted = true;
            setPosition(position);
        };

        const resize = (start, change) => {
            const maxWidth = getMaxWidth(start.x, start.y);

            adjust({ ...start, width: clamp(start.width + change, Math.min(MIN_WIDTH, maxWidth), maxWidth) });
        };

        const move = (start, changeX, changeY) => {
            adjust({ ...start, x: start.x + changeX, y: start.y + changeY });
        };

        const renderSignature = () => {
            box.hidden = !state.signature;

            if (!state.signature) return;

            boxImage.src = state.signature.dataUrl;
            setPosition(state.isAdjusted ? state.position : getDefaultPosition());
        };

        const renderHint = () => {
            if (!state.files.length) {
                hint.textContent = MESSAGES.noFile;
                return;
            }

            const manyFiles = state.files.length > 1
                ? ` ${translate("A mesma página e posição valem para os {count} arquivos.", { count: state.files.length })}`
                : "";

            hint.textContent = `${state.signature ? MESSAGES.ready : MESSAGES.noSignature}${manyFiles}`;
        };

        const renderPageControls = () => {
            inputs.signature_page.value = state.pageNumber;
            pageInput.value = state.pageNumber;
            pageInput.max = state.pageCount;
            pageTotal.textContent = `de ${state.pageCount}`;
            previousButton.disabled = state.pageNumber <= 1;
            nextButton.disabled = state.pageNumber >= state.pageCount;
        };

        const showPage = (canvas) => {
            state.pageRatio = canvas.height / canvas.width;
            canvas.removeAttribute("style");
            stagePage.replaceChildren(canvas);
            stage.hidden = false;
            pages.hidden = state.pageCount < 2;
            renderSignature();
            renderHint();
        };

        const showMissingPreview = () => {
            state.pageRatio = null;
            state.isAdjusted = false;
            stage.hidden = true;
            pages.hidden = true;
            renderSignature();
            hint.textContent = translate(MESSAGES.noPreview, { page: state.pageNumber });
        };

        const renderPage = async () => {
            const [file] = state.files;
            const renderId = state.renderId + 1;
            const isCurrent = () => renderId === state.renderId;

            state.renderId = renderId;
            hint.textContent = MESSAGES.loading;
            stage.setAttribute("aria-busy", "true");

            try {
                const pageCount = await window.BoostPdf.getPageCount(file);

                if (!isCurrent()) return;

                state.pageCount = pageCount;
                state.pageNumber = clamp(state.pageNumber, 1, pageCount);
                renderPageControls();
                const canvas = await window.BoostPdf.renderPage(file, state.pageNumber, getStageWidth(stage));

                if (isCurrent()) showPage(canvas);
            } catch {
                if (isCurrent()) showMissingPreview();
            } finally {
                if (isCurrent()) stage.removeAttribute("aria-busy");
            }
        };

        const goToPage = (pageNumber) => {
            const wantedPage = clamp(Math.round(pageNumber) || 1, 1, state.pageCount);
            const hasChanged = wantedPage !== state.pageNumber;

            state.pageNumber = wantedPage;
            renderPageControls();

            if (hasChanged) renderPage();
        };

        const setFiles = (files) => {
            const hasNewPreview = files[0] !== state.files[0];

            state.files = files;

            if (!files.length) {
                state.renderId += 1;
                stage.hidden = true;
                pages.hidden = true;
                renderHint();
                return;
            }

            if (!hasNewPreview) {
                if (state.pageRatio) renderHint();
                return;
            }

            state.pageNumber = 1;
            renderPageControls();
            renderPage();
        };

        const setSignature = (signature) => {
            state.signature = signature;
            renderSignature();

            if (state.pageRatio || !state.files.length) renderHint();
        };

        previousButton.addEventListener("click", () => goToPage(state.pageNumber - 1));
        nextButton.addEventListener("click", () => goToPage(state.pageNumber + 1));
        pageInput.addEventListener("change", () => goToPage(Number(pageInput.value)));
        pageInput.addEventListener("keydown", (event) => {
            if (event.key !== "Enter") return;

            event.preventDefault();
            goToPage(Number(pageInput.value));
        });
        addDrag(box, stage, () => state.position, move);
        addDrag(find("handle"), stage, () => state.position, resize);
        box.addEventListener("keydown", (event) => {
            const steps = MOVES_BY_KEY[event.key];
            const change = RESIZES_BY_KEY[event.key];

            if (!steps && !change) return;

            event.preventDefault();

            if (steps) move(state.position, ...steps);
            if (change) resize(state.position, change);
        });

        return { setFiles, setSignature };
    }

    function addDrag(element, stage, getPosition, onDrag) {
        let start = null;

        element.addEventListener("pointerdown", (event) => {
            if (!event.isPrimary || event.button !== 0) return;

            event.stopPropagation();
            element.setPointerCapture(event.pointerId);
            start = { x: event.clientX, y: event.clientY, position: getPosition() };
        });
        element.addEventListener("pointermove", (event) => {
            if (!start || !event.isPrimary) return;

            const area = stage.getBoundingClientRect();

            onDrag(
                start.position,
                ((event.clientX - start.x) / area.width) * POSITION_SCALE,
                ((event.clientY - start.y) / area.height) * POSITION_SCALE
            );
        });
        ["pointerup", "pointercancel"].forEach((eventName) => {
            element.addEventListener(eventName, () => {
                start = null;
            });
        });
    }

    function getStageWidth(stage) {
        const width = stage.clientWidth || stage.parentElement.clientWidth;

        return Math.round(Math.min(width, 560) * getPixelRatio());
    }

    function clamp(value, smallest, largest) {
        return Math.min(Math.max(value, smallest), largest);
    }

    function toPercent(value) {
        return `${(value / POSITION_SCALE) * 100}%`;
    }

    document.querySelectorAll("[data-signature-field]").forEach(initSignatureField);
})();
