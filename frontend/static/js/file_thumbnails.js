(function () {
    const THUMBNAIL_WIDTH = 320;
    const VIDEO_TIMEOUT_MS = 8000;
    const TEXT_PREVIEW_BYTES = 4096;
    const MAX_LINES = 34;
    const MAX_COLUMNS = 6;

    const readers = [
        { extensions: ["pdf"], read: (file) => window.BoostPdf.renderPage(file, 1, THUMBNAIL_WIDTH) },
        { extensions: ["jpg", "jpeg", "png", "webp", "gif"], read: readPicture },
        { extensions: ["svg", "heic"], read: loadPicture },
        { extensions: ["mp4", "mov", "mkv", "avi", "webm"], read: readVideo },
        { extensions: ["docx", "pptx", "xlsx", "odt", "ods", "odp"], read: readOffice },
        { extensions: ["txt", "md", "json", "html", "htm"], read: readTextFile },
        { extensions: ["csv"], read: readTable }
    ];
    const iconsByExtension = {
        mp3: "music", wav: "music", aac: "music", flac: "music", ogg: "music", wma: "music",
        mp4: "video", mov: "video", mkv: "video", avi: "video", webm: "video",
        jpg: "image", jpeg: "image", png: "image", webp: "image", heic: "image", svg: "image", gif: "image",
        xls: "file-spreadsheet", xlsx: "file-spreadsheet", ods: "file-spreadsheet", csv: "file-spreadsheet",
        ppt: "presentation", pptx: "presentation", odp: "presentation",
        zip: "archive"
    };

    const thumbnails = new WeakMap();
    const pendingReads = new WeakMap();
    const observer = typeof IntersectionObserver === "undefined"
        ? null
        : new IntersectionObserver(readVisible, { rootMargin: "200px" });

    function create(file) {
        if (thumbnails.has(file)) return thumbnails.get(file);

        const extension = getExtension(file);
        const thumbnail = document.createElement("span");
        const reader = readers.find((candidate) => candidate.extensions.includes(extension));

        thumbnail.className = "file-thumbnail";
        thumbnail.setAttribute("aria-hidden", "true");
        thumbnail.appendChild(createPlaceholder(extension));
        thumbnails.set(file, thumbnail);

        if (reader) scheduleRead(thumbnail, () => fill(thumbnail, reader.read, file, extension));

        return thumbnail;
    }

    function scheduleRead(thumbnail, read) {
        if (!observer) {
            read();
            return;
        }

        pendingReads.set(thumbnail, read);
        observer.observe(thumbnail);
    }

    function readVisible(entries) {
        entries.filter((entry) => entry.isIntersecting).forEach(({ target }) => {
            observer.unobserve(target);
            pendingReads.get(target)?.();
            pendingReads.delete(target);
        });
    }

    async function fill(thumbnail, read, file, extension) {
        thumbnail.classList.add("is-reading");

        try {
            const content = await read(file);
            if (content) thumbnail.replaceChildren(content);
        } catch (error) {
            if (error?.name === "PasswordException") {
                thumbnail.replaceChildren(createPlaceholder(extension, "lock"));
                window.lucide?.createIcons();
            }
        } finally {
            thumbnail.classList.remove("is-reading");
        }
    }

    function getExtension(file) {
        const name = String(file.name || "");
        return name.includes(".") ? name.split(".").pop().toLowerCase() : "";
    }

    function createPlaceholder(extension, iconName = iconsByExtension[extension] || "file-text") {
        const placeholder = document.createElement("span");
        const icon = document.createElement("i");
        const label = document.createElement("span");

        placeholder.className = "file-thumbnail-placeholder";
        icon.setAttribute("data-lucide", iconName);
        label.textContent = extension.toUpperCase();
        placeholder.append(icon, label);

        return placeholder;
    }

    async function readPicture(file) {
        return drawPicture(await createImageBitmap(file, { resizeWidth: THUMBNAIL_WIDTH, resizeQuality: "medium" }));
    }

    function drawPicture(source, width = source.width, height = source.height) {
        const canvas = document.createElement("canvas");

        canvas.width = width;
        canvas.height = height;
        canvas.getContext("2d").drawImage(source, 0, 0, width, height);
        source.close?.();

        return canvas;
    }

    async function loadPicture(blob) {
        const picture = new Image();
        const url = URL.createObjectURL(blob);

        try {
            picture.src = url;
            await picture.decode();
        } finally {
            URL.revokeObjectURL(url);
        }

        return picture;
    }

    async function readVideo(file) {
        const video = document.createElement("video");
        const url = URL.createObjectURL(file);

        video.muted = true;
        video.playsInline = true;
        video.preload = "auto";
        video.src = url;

        try {
            await waitFor(video, "loadeddata");
            video.currentTime = Math.min(1, (video.duration || 0) / 2);
            await waitFor(video, "seeked");

            const height = Math.round(THUMBNAIL_WIDTH * video.videoHeight / video.videoWidth);
            return height > 0 ? drawPicture(video, THUMBNAIL_WIDTH, height) : null;
        } finally {
            video.removeAttribute("src");
            video.load();
            URL.revokeObjectURL(url);
        }
    }

    function waitFor(target, eventName) {
        return new Promise((resolve, reject) => {
            const timeout = setTimeout(() => reject(new Error(`${eventName} timeout`)), VIDEO_TIMEOUT_MS);

            target.addEventListener("error", reject, { once: true });
            target.addEventListener(eventName, () => {
                clearTimeout(timeout);
                resolve();
            }, { once: true });
        });
    }

    async function readOffice(file) {
        const preview = await window.BoostOffice.read(file);

        if (preview.picture) return loadPicture(preview.picture);
        if (preview.rows) return createTable(preview.rows);

        return createPaper(preview.lines);
    }

    async function readTextFile(file) {
        const text = await file.slice(0, TEXT_PREVIEW_BYTES).text();
        return createPaper(text.split(/\r?\n/).slice(0, MAX_LINES));
    }

    async function readTable(file) {
        const lines = (await file.slice(0, TEXT_PREVIEW_BYTES).text()).split(/\r?\n/).filter(Boolean).slice(0, MAX_LINES);
        const separator = lines[0]?.includes(";") ? ";" : ",";

        return createTable(lines.map((line) => line.split(separator).slice(0, MAX_COLUMNS)));
    }

    function createPaper(lines) {
        if (!lines.some((line) => line.trim())) return null;

        const paper = document.createElement("span");
        paper.className = "file-thumbnail-paper";
        paper.append(...lines.map(createLine));

        return paper;
    }

    function createLine(text) {
        const line = document.createElement("span");
        line.textContent = text || "\u00a0";
        return line;
    }

    function createTable(rows) {
        if (!rows.some((cells) => cells.some(Boolean))) return null;

        const columns = Math.max(...rows.map((cells) => cells.length));
        const table = document.createElement("span");

        table.className = "file-thumbnail-paper is-table";
        table.style.gridTemplateColumns = `repeat(${columns}, minmax(0, 1fr))`;
        rows.forEach((cells) => {
            for (let column = 0; column < columns; column += 1) table.appendChild(createLine(cells[column]));
        });

        return table;
    }

    window.BoostThumbnails = { create };
})();
