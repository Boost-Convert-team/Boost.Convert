(() => {
    document.querySelectorAll("[data-routine-form]").forEach(initRoutineForm);

    function initRoutineForm(form) {
        const list = form.querySelector("[data-routine-steps]");
        const picker = form.querySelector("[data-routine-picker]");
        const addField = form.querySelector("[data-routine-add]");
        const fullNote = form.querySelector("[data-routine-full]");
        const maxSteps = Number(form.dataset.maxSteps);
        let createdSteps = 0;

        const refresh = () => {
            const steps = Array.from(list.children);
            const isFull = steps.length >= maxSteps;

            addField.hidden = isFull;
            fullNote.hidden = !isFull;
            picker.required = steps.length === 0;
            steps.forEach((step, index) => {
                step.querySelector("[data-step-up]").disabled = index === 0;
                step.querySelector("[data-step-down]").disabled = index === steps.length - 1;
            });
        };

        const addStep = (slug, options = {}) => {
            const template = document.querySelector(`[data-routine-template="${CSS.escape(slug)}"]`);

            if (!template || list.children.length >= maxSteps) return null;

            createdSteps += 1;
            const step = template.content.firstElementChild.cloneNode(true);

            nameFields(step, `step${createdSteps}`, slug, options);
            connectActions(step, refresh);
            list.appendChild(step);
            refresh();

            return step;
        };

        picker.addEventListener("change", () => {
            const step = addStep(picker.value);

            picker.value = "";
            step?.querySelector("select, input:not([type=hidden]), button")?.focus();
        });

        JSON.parse(form.dataset.steps).forEach((step) => addStep(step.tool, step.options));
        refresh();
    }

    function nameFields(step, key, slug, options) {
        step.querySelectorAll("label").forEach((label) => {
            label.htmlFor = `${key}.${label.htmlFor}`;
        });
        step.querySelectorAll("select, input").forEach((field) => {
            if (field.name in options) field.value = options[field.name];

            field.id = `${key}.${field.name}`;
            field.name = field.id;
        });
        step.append(createHiddenField("step_key", key), createHiddenField(`${key}.tool`, slug));
    }

    function createHiddenField(name, value) {
        const field = document.createElement("input");

        field.type = "hidden";
        field.name = name;
        field.value = value;

        return field;
    }

    function connectActions(step, refresh) {
        step.querySelector("[data-step-up]").addEventListener("click", (event) => {
            step.previousElementSibling?.before(step);
            refresh();
            event.currentTarget.focus();
        });
        step.querySelector("[data-step-down]").addEventListener("click", (event) => {
            step.nextElementSibling?.after(step);
            refresh();
            event.currentTarget.focus();
        });
        step.querySelector("[data-step-remove]").addEventListener("click", () => {
            step.remove();
            refresh();
        });
    }
})();
