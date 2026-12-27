(function () {
    const END_OF_DIRECTORY = 0x06054b50;
    const DIRECTORY_ENTRY = 0x02014b50;
    const DIRECTORY_SEARCH_BYTES = 66 * 1024;
    const MAX_DIRECTORY_BYTES = 4 * 1024 * 1024;
    const MAX_ENTRY_BYTES = 512 * 1024;
    const STORED = 0;
    const DEFLATED = 8;
    const MAX_LINES = 34;
    const MAX_COLUMNS = 6;
    const OPEN_DOCUMENT_PICTURE = "Thumbnails/thumbnail.png";
    const OFFICE_PICTURE = "docProps/thumbnail.jpeg";
    const TEXT_ENTRIES = ["word/document.xml", "ppt/slides/slide1.xml", "content.xml"];

    async function readBytes(blob) {
        return new DataView(await blob.arrayBuffer());
    }

    async function readDirectory(file) {
        const tailStart = Math.max(0, file.size - DIRECTORY_SEARCH_BYTES);
        const tail = await readBytes(file.slice(tailStart));

        for (let offset = tail.byteLength - 22; offset >= 0; offset -= 1) {
            if (tail.getUint32(offset, true) !== END_OF_DIRECTORY) continue;

            const size = Math.min(tail.getUint32(offset + 12, true), MAX_DIRECTORY_BYTES);
            const start = tail.getUint32(offset + 16, true);

            return parseDirectory(await readBytes(file.slice(start, start + size)));
        }

        return new Map();
    }

    function parseDirectory(view) {
        const entries = new Map();
        const decoder = new TextDecoder();
        let offset = 0;

        while (offset + 46 <= view.byteLength && view.getUint32(offset, true) === DIRECTORY_ENTRY) {
            const nameLength = view.getUint16(offset + 28, true);
            const extraLength = view.getUint16(offset + 30, true);
            const commentLength = view.getUint16(offset + 32, true);
            const name = decoder.decode(new Uint8Array(view.buffer, offset + 46, Math.min(nameLength, view.byteLength - offset - 46)));

            entries.set(name, {
                method: view.getUint16(offset + 10, true),
                size: view.getUint32(offset + 20, true),
                start: view.getUint32(offset + 42, true)
            });
            offset += 46 + nameLength + extraLength + commentLength;
        }

        return entries;
    }

    async function readEntry(file, entry) {
        const header = await readBytes(file.slice(entry.start, entry.start + 30));
        const dataStart = entry.start + 30 + header.getUint16(26, true) + header.getUint16(28, true);
        const data = file.slice(dataStart, dataStart + entry.size);

        if (entry.method === STORED) return data.slice(0, MAX_ENTRY_BYTES);
        if (entry.method !== DEFLATED || typeof DecompressionStream === "undefined") return new Blob();

        return readLimited(data.stream().pipeThrough(new DecompressionStream("deflate-raw")));
    }

    async function readLimited(stream) {
        const reader = stream.getReader();
        const chunks = [];
        let size = 0;

        while (size < MAX_ENTRY_BYTES) {
            const { done, value } = await reader.read();
            if (done) break;

            chunks.push(value);
            size += value.length;
        }

        reader.cancel().catch(() => {});
        return new Blob(chunks);
    }

    async function readText(file, entries, name) {
        return entries.has(name) ? (await readEntry(file, entries.get(name))).text() : "";
    }

    function decodeEntities(text) {
        const entities = { lt: "<", gt: ">", quot: '"', apos: "'", amp: "&" };

        return text
            .replace(/&#(\d+);/g, (_match, code) => String.fromCodePoint(Math.min(Number(code), 0x10ffff)))
            .replace(/&(lt|gt|quot|apos|amp);/g, (_match, name) => entities[name]);
    }

    function removeTags(xml) {
        return decodeEntities(xml.replace(/<[^>]*>/g, "")).trim();
    }

    function readParagraphs(xml) {
        const body = xml.slice(Math.max(0, xml.search(/<(?:w:body|p:spTree|office:body)[ >]/)));

        return body
            .split(/<\/(?:w:p|a:p|text:p|text:h)>/)
            .slice(0, -1)
            .map((paragraph) => removeTags(paragraph.replace(/<w:instrText.*?<\/w:instrText>/gs, "")))
            .filter(Boolean)
            .slice(0, MAX_LINES);
    }

    function readRows(sheetXml, sharedXml) {
        const shared = Array.from(sharedXml.matchAll(/<si>(.*?)<\/si>/gs), (match) => removeTags(match[1]));

        return Array.from(sheetXml.matchAll(/<row\b[^>]*>(.*?)<\/row>/gs))
            .slice(0, MAX_LINES)
            .map((row) => readCells(row[1], shared));
    }

    function readCells(rowXml, shared) {
        return Array.from(rowXml.matchAll(/<c\b([^>]*?)(?:\/>|>(.*?)<\/c>)/gs))
            .slice(0, MAX_COLUMNS)
            .map(([, attributes, content]) => {
                const value = removeTags(content || "");
                return /\bt="s"/.test(attributes) ? shared[Number(value)] || "" : value;
            });
    }

    function hasPicture(entries, name) {
        return entries.has(name) && entries.get(name).size < MAX_ENTRY_BYTES;
    }

    async function readPicture(file, entries, name) {
        return { picture: await readEntry(file, entries.get(name)) };
    }

    async function read(file) {
        const entries = await readDirectory(file);

        if (hasPicture(entries, OPEN_DOCUMENT_PICTURE)) return readPicture(file, entries, OPEN_DOCUMENT_PICTURE);

        const sheet = Array.from(entries.keys()).find((name) => /^xl\/worksheets\/sheet\d+\.xml$/.test(name));

        if (sheet) {
            return { rows: readRows(await readText(file, entries, sheet), await readText(file, entries, "xl/sharedStrings.xml")) };
        }

        const textEntry = TEXT_ENTRIES.find((name) => entries.has(name));

        const lines = textEntry ? readParagraphs(await readText(file, entries, textEntry)) : [];

        if (!lines.length && hasPicture(entries, OFFICE_PICTURE)) return readPicture(file, entries, OFFICE_PICTURE);

        return { lines };
    }

    window.BoostOffice = { read };
})();
