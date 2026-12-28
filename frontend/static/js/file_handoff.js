(function () {
    const DATABASE_NAME = "boost-file-handoff";
    const STORE_NAME = "chunks";
    const TICKET_KEY = "boost:file-handoff";
    const MAX_AGE_MS = 10 * 60 * 1000;
    const CHUNK_BYTES = 8 * 1024 * 1024;

    async function sendFiles(files, pageUrl) {
        const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
        const path = new URL(pageUrl, window.location.href).pathname;

        try {
            await discardExpired();
            await withStore(async (run) => {
                for (const [index, file] of files.entries()) await saveFile(run, [id, index], file);
            });

            const details = files.map(({ name, type, size, lastModified }) => ({ name, type, size, lastModified }));
            window.sessionStorage.setItem(TICKET_KEY, JSON.stringify({ id, path, files: details }));
        } catch (error) {
            console.warn("O arquivo não pôde ser levado para a ferramenta.", error);
            await discard(id);
        }
    }

    async function receiveFiles() {
        let ticket = null;

        try {
            ticket = takeTicket();
            if (ticket?.path !== window.location.pathname) return [];

            return await withStore(async (run) => {
                const files = [];

                for (const [index, details] of ticket.files.entries()) files.push(await readFile(run, [ticket.id, index], details));

                return files;
            });
        } catch (error) {
            console.warn("O arquivo escolhido não pôde ser recuperado.", error);
            return [];
        } finally {
            if (ticket) await discard(ticket.id);
        }
    }

    function takeTicket() {
        const ticket = window.sessionStorage.getItem(TICKET_KEY);

        window.sessionStorage.removeItem(TICKET_KEY);

        return JSON.parse(ticket);
    }

    async function saveFile(run, fileKey, file) {
        for (let start = 0; start < file.size; start += CHUNK_BYTES) {
            const content = await file.slice(start, start + CHUNK_BYTES).arrayBuffer();

            await run((store) => store.put(content, [...fileKey, start]));
        }
    }

    async function readFile(run, fileKey, { name, type, size, lastModified }) {
        const parts = [];

        for (let start = 0; start < size; start += CHUNK_BYTES) {
            const content = await run((store) => store.get([...fileKey, start]));

            if (!content) throw new Error("Parte do arquivo não foi encontrada.");

            parts.push(new Blob([content]));
        }

        return new File(parts, name, { type, lastModified });
    }

    async function discard(id) {
        await withStore((run) => run((store) => store.delete(getChunkRange(id)))).catch(() => {});
    }

    async function discardExpired() {
        await withStore(async (run) => {
            const keys = await run((store) => store.getAllKeys());
            const oldest = Date.now() - MAX_AGE_MS;
            const expiredIds = new Set(keys.map(([id]) => id).filter((id) => parseInt(id, 10) < oldest));

            for (const id of expiredIds) await run((store) => store.delete(getChunkRange(id)));
        });
    }

    function getChunkRange(id) {
        return window.IDBKeyRange.bound([id], [id, []]);
    }

    async function withStore(work) {
        const database = await openDatabase();

        try {
            return await work((operation) => runTransaction(database, operation));
        } finally {
            database.close();
        }
    }

    function runTransaction(database, operation) {
        return new Promise((resolve, reject) => {
            const transaction = database.transaction(STORE_NAME, "readwrite");
            const request = operation(transaction.objectStore(STORE_NAME));

            transaction.addEventListener("complete", () => resolve(request.result));
            transaction.addEventListener("abort", () => reject(transaction.error));
        });
    }

    function openDatabase() {
        return new Promise((resolve, reject) => {
            const request = window.indexedDB.open(DATABASE_NAME, 1);

            request.addEventListener("upgradeneeded", () => {
                request.result.createObjectStore(STORE_NAME);
            });
            request.addEventListener("success", () => resolve(request.result));
            request.addEventListener("error", () => reject(request.error));
        });
    }

    window.BoostFileHandoff = {
        discardExpired: () => discardExpired().catch(() => {}),
        receiveFiles,
        sendFiles
    };
})();
