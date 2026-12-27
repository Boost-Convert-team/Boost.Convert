(function () {
    const SCRIPT_URL = document.currentScript.src;
    const VENDOR_URL = new URL("vendor/pdfjs-6.5.438/", SCRIPT_URL).href;
    const MAX_OPEN_DOCUMENTS = 2;
    const MAX_PARALLEL_RENDERS = 2;
    const MAX_CANVAS_SIDE = 4000;

    const openDocuments = new Map();
    const waitingRenders = [];
    let activeRenders = 0;
    let library = null;

    function loadLibrary() {
        library ||= import(`${VENDOR_URL}pdf.min.js`).then((pdfjs) => {
            pdfjs.GlobalWorkerOptions.workerSrc = `${VENDOR_URL}pdf.worker.min.js`;
            return pdfjs;
        }).catch((error) => {
            library = null;
            throw error;
        });

        return library;
    }

    async function openDocument(file) {
        const pdfjs = await loadLibrary();
        const transport = new pdfjs.PDFDataRangeTransport(file.size, null);

        transport.requestDataRange = async (begin, end) => {
            const chunk = await file.slice(begin, end).arrayBuffer();
            transport.onDataRange(begin, new Uint8Array(chunk));
        };

        return pdfjs.getDocument({
            range: transport,
            disableAutoFetch: true,
            disableStream: true,
            cMapUrl: `${VENDOR_URL}cmaps/`,
            standardFontDataUrl: `${VENDOR_URL}standard_fonts/`,
            wasmUrl: `${VENDOR_URL}wasm/`,
            iccUrl: `${VENDOR_URL}iccs/`,
            verbosity: 0
        }).promise;
    }

    async function useDocument(file, action) {
        const entry = openDocuments.get(file) || { document: openDocument(file), uses: 0 };

        entry.uses += 1;
        openDocuments.delete(file);
        openDocuments.set(file, entry);

        try {
            return await action(await entry.document);
        } finally {
            entry.uses -= 1;
            closeIdleDocuments();
        }
    }

    function closeIdleDocuments() {
        for (const [file, entry] of openDocuments) {
            if (openDocuments.size <= MAX_OPEN_DOCUMENTS) return;
            if (entry.uses > 0) continue;

            openDocuments.delete(file);
            entry.document.then((pdf) => pdf.loadingTask.destroy(), () => {});
        }
    }

    function takeTurn(render) {
        return new Promise((resolve, reject) => {
            waitingRenders.push(() => render().then(resolve, reject));
            startNextRender();
        });
    }

    function startNextRender() {
        if (activeRenders >= MAX_PARALLEL_RENDERS || !waitingRenders.length) return;

        activeRenders += 1;
        waitingRenders.shift()().finally(() => {
            activeRenders -= 1;
            startNextRender();
        });
    }

    async function drawPage(pdf, pageNumber, maxWidth) {
        const page = await pdf.getPage(pageNumber);
        const natural = page.getViewport({ scale: 1 });
        const scale = Math.min(maxWidth / natural.width, MAX_CANVAS_SIDE / natural.height);
        const viewport = page.getViewport({ scale });
        const canvas = document.createElement("canvas");

        canvas.width = Math.max(1, Math.round(viewport.width));
        canvas.height = Math.max(1, Math.round(viewport.height));

        await page.render({ canvas, viewport }).promise;
        page.cleanup();

        return canvas;
    }

    function getPageCount(file) {
        return useDocument(file, async (pdf) => pdf.numPages);
    }

    function renderPage(file, pageNumber, maxWidth) {
        return takeTurn(() => useDocument(file, (pdf) => drawPage(pdf, pageNumber, maxWidth)));
    }

    window.BoostPdf = { getPageCount, renderPage };
})();
