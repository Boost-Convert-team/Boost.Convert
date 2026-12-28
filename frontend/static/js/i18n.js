(function () {
    const messages = window.BoostMessages || {};

    function translate(source, values = {}) {
        const text = messages[source] || source;

        return text.replace(/\{(\w+)\}/g, (placeholder, name) => (name in values ? String(values[name]) : placeholder));
    }

    function translatable(source) {
        return source;
    }

    window.BoostI18n = { translatable, translate };
})();
