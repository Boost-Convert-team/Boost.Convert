(function () {
    const LITE_CLASS = "motion-lite";
    const STORAGE_KEY = "boost-motion-mode";
    const SETTLE_MS = 1000;
    const WINDOW_MS = 1000;
    const MAX_WINDOWS = 7;
    const SLOW_WINDOWS_IN_A_ROW = 3;
    const LONG_FRAME_MS = 45;
    const SLOW_TIME_SHARE = .5;

    function readStoredMode() {
        try {
            return window.sessionStorage.getItem(STORAGE_KEY);
        } catch {
            return null;
        }
    }

    function storeLiteMode() {
        try {
            window.sessionStorage.setItem(STORAGE_KEY, LITE_CLASS);
        } catch {}
    }

    function enableLiteMode() {
        document.documentElement.classList.add(LITE_CLASS);
    }

    function isWeakDevice() {
        const cores = navigator.hardwareConcurrency;
        const memory = navigator.deviceMemory;

        if (navigator.connection?.saveData) return true;
        if (!cores || !memory) return false;

        return cores <= 2 || memory <= 2 || (cores <= 4 && memory <= 4);
    }

    function sumDurations(frames) {
        return frames.reduce((total, duration) => total + duration, 0);
    }

    function isSlowWindow(frames) {
        const totalTime = sumDurations(frames);
        const slowTime = sumDurations(frames.filter((duration) => duration > LONG_FRAME_MS));

        return slowTime >= totalTime * SLOW_TIME_SHARE;
    }

    function measureFrames() {
        let frames = [];
        let previousFrame = null;
        let windowStart = null;
        let windowCount = 0;
        let slowWindows = 0;
        let isMeasuring = true;

        const resetWindow = () => {
            frames = [];
            previousFrame = null;
            windowStart = null;
        };

        const closeWindow = () => {
            windowCount += 1;
            slowWindows = isSlowWindow(frames) ? slowWindows + 1 : 0;

            if (slowWindows >= SLOW_WINDOWS_IN_A_ROW) {
                enableLiteMode();
                storeLiteMode();
            }

            isMeasuring = slowWindows < SLOW_WINDOWS_IN_A_ROW && windowCount < MAX_WINDOWS;
            resetWindow();
        };

        const recordFrame = (now) => {
            if (document.hidden) {
                resetWindow();
            } else if (previousFrame === null) {
                previousFrame = now;
                windowStart = now;
            } else {
                frames.push(now - previousFrame);
                previousFrame = now;

                if (now - windowStart >= WINDOW_MS) closeWindow();
            }

            if (isMeasuring) window.requestAnimationFrame(recordFrame);
        };

        document.addEventListener("visibilitychange", () => {
            slowWindows = 0;
            resetWindow();
        });

        window.requestAnimationFrame(recordFrame);
    }

    if (readStoredMode() === LITE_CLASS || isWeakDevice()) {
        enableLiteMode();
        return;
    }

    window.addEventListener("load", () => {
        window.setTimeout(measureFrames, SETTLE_MS);
    }, { once: true });
})();
