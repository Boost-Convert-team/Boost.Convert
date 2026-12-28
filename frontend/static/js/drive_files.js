(function () {
    const FILES_URL = "https://www.googleapis.com/drive/v3/files/";
    const DETAIL_FIELDS = "id,name,mimeType,size,modifiedTime,capabilities/canDownload";
    const PARALLEL_REQUESTS = 4;
    const DETAILS_TIMEOUT_MS = 30 * 1000;
    const RETRY_DELAYS_MS = [1000, 3000];
    const UNKNOWN_EXPORT_SIZE = 1;
    const NATIVE_PREFIX = "application/vnd.google-apps.";
    const UNIDENTIFIED_TYPE = "application/octet-stream";
    const TYPES_BY_EXTENSION = {
        pdf: ["application/pdf"],
        doc: ["application/msword"],
        docx: ["application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
        odt: ["application/vnd.oasis.opendocument.text"],
        ppt: ["application/vnd.ms-powerpoint"],
        pptx: ["application/vnd.openxmlformats-officedocument.presentationml.presentation"],
        odp: ["application/vnd.oasis.opendocument.presentation"],
        xls: ["application/vnd.ms-excel"],
        xlsx: ["application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"],
        ods: ["application/vnd.oasis.opendocument.spreadsheet"],
        txt: ["text/plain"],
        csv: ["text/csv", "application/csv", "text/comma-separated-values", "application/vnd.ms-excel", "text/plain"],
        json: ["application/json", "text/json", "text/plain"],
        md: ["text/markdown", "text/x-markdown", "text/plain"],
        html: ["text/html"],
        htm: ["text/html"],
        jpg: ["image/jpeg", "image/jpg"],
        jpeg: ["image/jpeg", "image/jpg"],
        png: ["image/png"],
        webp: ["image/webp"],
        heic: ["image/heic", "image/heif"],
        svg: ["image/svg+xml"],
        mp3: ["audio/mpeg", "audio/mp3"],
        wav: ["audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"],
        aac: ["audio/aac", "audio/x-aac", "audio/vnd.dlna.adts"],
        flac: ["audio/flac", "audio/x-flac"],
        ogg: ["audio/ogg", "application/ogg", "video/ogg"],
        wma: ["audio/x-ms-wma"],
        mp4: ["video/mp4"],
        mov: ["video/quicktime"],
        mkv: ["video/x-matroska", "video/matroska"],
        avi: ["video/x-msvideo", "video/avi", "video/msvideo"],
        webm: ["video/webm"],
        zip: ["application/zip", "application/x-zip-compressed", "application/x-zip"]
    };
    const NATIVE_EXPORTS = {
        [`${NATIVE_PREFIX}document`]: ["docx", "pdf"],
        [`${NATIVE_PREFIX}spreadsheet`]: ["xlsx", "pdf"],
        [`${NATIVE_PREFIX}presentation`]: ["pptx", "pdf"]
    };
    const ERROR_CODES_BY_REASON = {
        appNotAuthorizedToFile: "not-found",
        cannotDownloadAbusiveFile: "forbidden",
        cannotDownloadFile: "forbidden",
        exportSizeLimitExceeded: "export-too-large",
        insufficientFilePermissions: "forbidden",
        rateLimitExceeded: "busy",
        userRateLimitExceeded: "busy"
    };
    const ERROR_CODES_BY_STATUS = {
        0: "network",
        401: "expired",
        404: "not-found",
        429: "busy"
    };

    const { createError } = window.BoostDriveAccess;

    function getSelectableTypes(accepted) {
        if (!accepted.length) return [];

        const nativeTypes = Object.keys(NATIVE_EXPORTS).filter((type) => getExportExtension(type, accepted));
        const fileTypes = accepted.flatMap((extension) => TYPES_BY_EXTENSION[extension] || []);

        return [...new Set([...fileTypes, ...nativeTypes, UNIDENTIFIED_TYPE])];
    }

    function getExportExtension(type, accepted) {
        const extensions = NATIVE_EXPORTS[type] || [];

        return accepted.length ? extensions.find((extension) => accepted.includes(extension)) : extensions[0];
    }

    async function readDetails(documents, accepted, accessToken, signal) {
        return settleAll(documents, async (document) => {
            const response = await request({
                url: `${FILES_URL}${encodeURIComponent(document.id)}?fields=${encodeURIComponent(DETAIL_FIELDS)}&supportsAllDrives=true`,
                document,
                accessToken,
                signal,
                timeout: DETAILS_TIMEOUT_MS
            });

            return describe(JSON.parse(await response.text()), document, accepted);
        });
    }

    function describe(details, document, accepted) {
        const isNative = details.mimeType.startsWith(NATIVE_PREFIX);
        const exportExtension = getExportExtension(details.mimeType, accepted);

        if (isNative && !exportExtension) throw createError("unsupported");
        if (details.capabilities?.canDownload === false) throw createError("forbidden");

        return {
            id: details.id,
            resourceKey: document.resourceKey,
            name: isNative ? addExtension(details.name, exportExtension) : completeName(details.name, details.mimeType),
            size: isNative ? UNKNOWN_EXPORT_SIZE : Number(details.size || 0),
            type: isNative ? TYPES_BY_EXTENSION[exportExtension][0] : details.mimeType,
            lastModified: Date.parse(details.modifiedTime) || Date.now(),
            isNative
        };
    }

    function completeName(name, type) {
        const extension = window.BoostForms.getFileExtension({ name });
        if (Object.hasOwn(TYPES_BY_EXTENSION, extension)) return addExtension(name, extension);

        const expected = Object.keys(TYPES_BY_EXTENSION).find((candidate) => TYPES_BY_EXTENSION[candidate][0] === type)
            || Object.keys(TYPES_BY_EXTENSION).find((candidate) => TYPES_BY_EXTENSION[candidate].includes(type));

        return expected ? addExtension(name, expected) : cleanName(name);
    }

    function addExtension(name, extension) {
        const clean = cleanName(name);

        return clean.toLowerCase().endsWith(`.${extension}`) ? clean : `${clean}.${extension}`;
    }

    function cleanName(name) {
        return name.replace(/[\\/]/g, "-").trim() || "arquivo";
    }

    function nameWithoutRepeats(candidates, usedNames) {
        const used = new Set(usedNames.map((name) => name.toLowerCase()));

        return candidates.map((candidate) => {
            const name = findFreeName(candidate.name, used);
            used.add(name.toLowerCase());

            return { ...candidate, name };
        });
    }

    function findFreeName(name, used) {
        const dotIndex = name.lastIndexOf(".");
        const base = dotIndex > 0 ? name.slice(0, dotIndex) : name;
        const extension = dotIndex > 0 ? name.slice(dotIndex) : "";
        let freeName = name;

        for (let copy = 2; used.has(freeName.toLowerCase()); copy += 1) freeName = `${base} (${copy})${extension}`;

        return freeName;
    }

    async function download(candidates, accessToken, signal, onProgress) {
        const total = candidates.reduce((sum, candidate) => sum + (candidate.isNative ? 0 : candidate.size), 0);
        const loadedById = new Map();

        const reportProgress = (candidate, loaded) => {
            if (candidate.isNative) return;

            loadedById.set(candidate.id, Math.min(loaded, candidate.size));
            const loadedTotal = [...loadedById.values()].reduce((sum, value) => sum + value, 0);
            onProgress(Math.floor((loadedTotal / total) * 100));
        };

        return settleAll(candidates, async (candidate) => {
            const blob = await request({
                url: getContentUrl(candidate),
                document: candidate,
                accessToken,
                signal,
                onProgress: (loaded) => reportProgress(candidate, loaded)
            });

            return new File([blob], candidate.name, { type: candidate.type, lastModified: candidate.lastModified });
        });
    }

    function getContentUrl({ id, type, isNative }) {
        const fileUrl = `${FILES_URL}${encodeURIComponent(id)}`;

        return isNative
            ? `${fileUrl}/export?mimeType=${encodeURIComponent(type)}`
            : `${fileUrl}?alt=media&supportsAllDrives=true`;
    }

    async function settleAll(items, work) {
        const results = new Array(items.length);
        const queue = items.entries();

        const runNext = async () => {
            for (const [index, item] of queue) results[index] = await settle(item, work);
        };

        await Promise.all(Array.from({ length: PARALLEL_REQUESTS }, runNext));

        return {
            done: results.filter((result) => result.value).map((result) => result.value),
            failed: results.filter((result) => result.code)
        };
    }

    async function settle(item, work) {
        try {
            return { value: await work(item) };
        } catch (error) {
            if (error.code === "expired" || error.code === "cancelled") throw error;

            return { name: item.name, code: error.code || "unavailable" };
        }
    }

    async function request(options) {
        for (const delay of RETRY_DELAYS_MS) {
            try {
                return await send(options);
            } catch (error) {
                if (error.code !== "busy") throw error;

                await wait(delay);
            }
        }

        return send(options);
    }

    function send({ url, document, accessToken, signal, timeout = 0, onProgress }) {
        return new Promise((resolve, reject) => {
            if (signal.aborted) {
                reject(createError("cancelled"));
                return;
            }

            const call = new XMLHttpRequest();
            const cancel = () => call.abort();

            call.open("GET", url);
            call.responseType = "blob";
            call.timeout = timeout;
            call.setRequestHeader("Authorization", `Bearer ${accessToken}`);
            if (document.resourceKey) {
                call.setRequestHeader("X-Goog-Drive-Resource-Keys", `${document.id}/${document.resourceKey}`);
            }
            if (onProgress) call.addEventListener("progress", (event) => onProgress(event.loaded));
            call.addEventListener("load", async () => {
                if (call.status === 200) {
                    resolve(call.response);
                    return;
                }

                reject(createError(await readErrorCode(call)));
            });
            call.addEventListener("error", () => reject(createError("network")));
            call.addEventListener("timeout", () => reject(createError("network")));
            call.addEventListener("abort", () => reject(createError("cancelled")));
            call.addEventListener("loadend", () => signal.removeEventListener("abort", cancel));
            signal.addEventListener("abort", cancel);
            call.send();
        });
    }

    async function readErrorCode({ status, response }) {
        const reason = await readErrorReason(response);

        if (ERROR_CODES_BY_REASON[reason]) return ERROR_CODES_BY_REASON[reason];

        return ERROR_CODES_BY_STATUS[status] || (status >= 500 ? "busy" : "unavailable");
    }

    async function readErrorReason(response) {
        try {
            return JSON.parse(await response.text()).error.errors[0].reason;
        } catch {
            return "";
        }
    }

    function wait(milliseconds) {
        return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
    }

    window.BoostDriveFiles = {
        download,
        getSelectableTypes,
        nameWithoutRepeats,
        readDetails
    };
})();
