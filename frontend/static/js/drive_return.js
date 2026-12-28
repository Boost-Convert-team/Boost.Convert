(function () {
    const CHANNEL_NAME = "boost-google-drive";
    const answer = {
        ...Object.fromEntries(new URLSearchParams(window.location.search)),
        ...Object.fromEntries(new URLSearchParams(window.location.hash.slice(1)))
    };
    const channel = new BroadcastChannel(CHANNEL_NAME);

    window.history.replaceState(null, "", window.location.pathname);
    channel.postMessage(answer);
    channel.close();
    window.close();
})();
