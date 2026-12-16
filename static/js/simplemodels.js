"use strict";

// Question/module models for the worker HIT page. Question text, help text, headers and
// category labels are survey-author HTML and are rendered as HTML; values are escaped.

function htmlToElement(html) {
    const template = document.createElement('template');
    template.innerHTML = html.trim();
    return template.content.firstElementChild;
}

function show(el) { el.hidden = false; }
function hide(el) { el.hidden = true; }

function helpIcon(helptext) {
    return helptext ? ' <span class="help" role="button" tabindex="0" aria-label="Help">?</span>' : '';
}

function hideAllPopovers() {
    document.querySelectorAll('.help').forEach((el) => {
        const popover = bootstrap.Popover.getInstance(el);
        if (popover) popover.hide();
    });
}

class CTypeGroup {
    constructor() {
        this.types = [];
    }
    addType(ctype) {
        this.types.push(ctype);
    }
    showType(ctype) {
        ctype = ctype || this.types[0];
        if (ctype.contentUpdate) {
            const frame = document.getElementById('hit-content-iframe').contentWindow;
            const update = ctype.contentUpdate.split(';');
            if (typeof frame[update[0]] === 'function') {
                frame[update[0]](update[1]);
            } else {
                console.error('contentUpdate function not found in task content: ' + update[0]);
            }
        }
        this.types.forEach((t) => (t === ctype ? t.show() : t.hide()));
    }
    serialize() {
        return this.types.map((t) => t.serialize());
    }
    validate() {
        const invalid = this.types.find((t) => !t.validate());
        if (invalid) {
            this.showType(invalid);
            return false;
        }
        return true;
    }
}

class CType {
    constructor(el, typeGroup, params) {
        params = params || {};
        this.el = el;
        this.typeGroup = typeGroup;
        typeGroup.addType(this);
        this.name = params.name || '';
        this.header = params.header || '';
        this.contentUpdate = params.contentUpdate;
        this.questionlist = new QuestionList(params.questions || []);
        this.el.replaceChildren();
    }
    renderDisplay() {
        const form = htmlToElement(`
            <form>
              <div class="ctype-when-hidden">
                <legend>
                  <div class="ctype-completion"><span data-prop="numCompleted">0</span>/<span data-prop="numQuestions">0</span> completed</div>
                  <span data-prop="header"></span> <span class="ellipses">...</span>
                </legend>
              </div>
              <fieldset class="ctype-when-visible">
                <legend data-prop="header"></legend>
                <ul class="question-display-container"></ul>
              </fieldset>
            </form>`);
        this.displayProps = form.querySelectorAll('[data-prop]');
        this.questionlist.renderDisplay(this.name, form.querySelector('.question-display-container'));
        this.el.append(form);
        this.hide();
        form.querySelector('.ctype-when-hidden').addEventListener('click', () => this.typeGroup.showType(this));
        form.addEventListener('submit', (e) => e.preventDefault());
        form.addEventListener('change', () => {
            document.querySelectorAll('.question-invalid').forEach((q) => q.classList.remove('question-invalid'));
        });
    }
    updateDisplay() {
        const values = {
            header: this.header,
            numQuestions: this.questionlist.numQuestions(),
            numCompleted: this.questionlist.numCompleted()
        };
        this.displayProps.forEach((el) => { el.innerHTML = values[el.dataset.prop]; });
    }
    serialize() {
        return { name: this.name, responses: this.questionlist.serialize() };
    }
    hide() {
        hide(this.el.querySelector('.ctype-when-visible'));
        show(this.el.querySelector('.ctype-when-hidden'));
        this.updateDisplay();
    }
    show() {
        show(this.el.querySelector('.ctype-when-visible'));
        hide(this.el.querySelector('.ctype-when-hidden'));
        this.updateDisplay();
    }
    validate() {
        return this.questionlist.validate();
    }
}

// Client-side evaluation of the lexed display conditions produced by helpers/lexer_machine.py.
function checkConditionSingle(condition, vals, status) {
    if (condition.op === "NOTINSET") {
        status.error = true;
        return true;
    }
    if (condition.op === "EXISTS") {
        const variable = condition.variables[0];
        if (variable.slice(-1) === "*") {
            const prefix = variable.substring(0, variable.length - 1);
            return Object.keys(vals).some((v) => v.startsWith(prefix) && vals[v] != "");
        }
        return vals[variable] !== undefined;
    }
    condition.variables.forEach((v) => {
        if (!(v in vals)) {
            status.error = true;
        }
    });
    if (status.error) { return true; }
    let lhsSum = 0;
    let lhs = "";
    if (condition.values_integers.length > 0) {
        condition.variables.forEach((v) => {
            const parsed = parseInt(vals[v]);
            if (isNaN(parsed)) {
                status.error = true;
            } else {
                lhsSum = lhsSum + parsed;
            }
        });
    } else {
        lhs = vals[condition.variables[0]];
    }
    const isInt = condition.values_integers.length > 0;
    switch (condition.op) {
        case "EQUAL":
            return isInt ? lhsSum == condition.values_integers[0] : lhs == condition.values_string[0];
        case "NOTEQUAL":
            return isInt ? lhsSum != condition.values_integers[0] : lhs != condition.values_string[0];
        case "GREATEREQUAL":
            if (isInt) return lhsSum >= condition.values_integers[0];
            break;
        case "LESSEQUAL":
            if (isInt) return lhsSum <= condition.values_integers[0];
            break;
    }
    return true;
}

function checkLexer(lex, vals, status) {
    const values = [];
    lex.conditions.forEach((c) => values.push(checkConditionSingle(c, vals, status)));
    lex.fragments.forEach((f) => values.push(checkLexer(f, vals, status)));
    switch (lex.logical) {
        case "NONE":
            return values[0];
        case "AND":
            return values.every(Boolean);
        case "OR":
            return values.some(Boolean);
    }
    return true;
}

function checkSingleCondition(vals, condition) {
    if (condition == null) { return true; }
    const status = { error: false };
    const result = checkLexer(JSON.parse(condition), vals, status);
    return status.error ? false : result;
}

function collectValues(questions) {
    const vals = {};
    questions.forEach((q) => { vals[q.varname] = q.response(); });
    return vals;
}

class QuestionList {
    constructor(questions) {
        this.questions = questions || [];
        this.renderedquestions = [];
        this.holders = [];
    }
    renderDisplay(moduleName, el) {
        this.el = el;
        this.el.replaceChildren();
        this.questions.forEach((q) => {
            const holder = document.createElement('li');
            holder.addEventListener('change', () => this.checkConditions());
            const question = createQuestion(holder, q, moduleName);
            question.renderDisplay();
            this.el.append(holder);
            this.holders.push(holder);
            this.renderedquestions.push(question);
        });
        this.checkConditions();
    }
    checkConditions() {
        const vals = collectValues(this.renderedquestions);
        this.renderedquestions.forEach((q, i) => {
            this.holders[i].hidden = !checkSingleCondition(vals, q.condition);
        });
    }
    serialize() {
        return this.renderedquestions.map((q) => q.serialize());
    }
    numQuestions() {
        return this.renderedquestions.length;
    }
    numCompleted() {
        return this.renderedquestions.filter((q) => q.validate()).length;
    }
    validate() {
        const vals = collectValues(this.renderedquestions);
        for (let i = 0; i < this.renderedquestions.length; i++) {
            const q = this.renderedquestions[i];
            if (checkSingleCondition(vals, q.condition) && !q.validate()) {
                this.holders[i].classList.add("question-invalid");
                return false;
            }
        }
        return true;
    }
}

class Question {
    constructor(el, question) {
        this.el = el;
        Object.assign(this, {
            valuetype: question.valuetype,
            questiontext: question.questiontext,
            helptext: question.helptext,
            fullVarname: question.fullVarname,
            varname: question.varname,
            condition: question.condition,
            content: question.content,
            options: question.options || {}
        });
    }
    serialize() {
        return { varname: this.varname, response: this.response() };
    }
    validate() {
        return this.response() !== undefined;
    }
    label() {
        return `<label class="form-label question-label">${this.questiontext}${helpIcon(this.helptext)}</label>`;
    }
    render(html) {
        this.el.innerHTML = html;
        this.renderHelpText();
    }
    renderHelpText() {
        const help = this.el.querySelector('.help');
        if (this.helptext && help) {
            const popover = new bootstrap.Popover(help, {
                placement: 'bottom',
                content: this.helptext,
                trigger: 'manual',
                html: true
            });
            help.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                popover.toggle();
            });
        }
    }
}

class TextQuestion extends Question {
    renderDisplay() {
        this.render(`<div class="mb-3">${this.label()}
            <textarea class="form-control" name="${escapeHtml(this.fullVarname)}"></textarea></div>`);
    }
    validate() {
        return this.response() != "";
    }
    response() {
        return this.el.querySelector('textarea').value;
    }
}

class ApproximateTextQuestion extends TextQuestion {}

class CommentQuestion extends TextQuestion {
    validate() {
        return true;
    }
}

const URL_PATTERN = /^(?:(?:(?:https?|ftp):)?\/\/)(?:\S+(?::\S*)?@)?(?:(?!(?:10|127)(?:\.\d{1,3}){3})(?!(?:169\.254|192\.168)(?:\.\d{1,3}){2})(?!172\.(?:1[6-9]|2\d|3[0-1])(?:\.\d{1,3}){2})(?:[1-9]\d?|1\d\d|2[01]\d|22[0-3])(?:\.(?:1?\d{1,2}|2[0-4]\d|25[0-5])){2}(?:\.(?:[1-9]\d?|1\d\d|2[0-4]\d|25[0-4]))|(?:(?:[a-z\u00a1-\uffff0-9]-*)*[a-z\u00a1-\uffff0-9]+)(?:\.(?:[a-z\u00a1-\uffff0-9]-*)*[a-z\u00a1-\uffff0-9]+)*(?:\.(?:[a-z\u00a1-\uffff]{2,})).?)(?::\d{2,5})?(?:[/?#]\S*)?$/i;

class URLQuestion extends TextQuestion {
    validate() {
        const value = this.response();
        return value != "" && URL_PATTERN.test(value);
    }
}

class NumericQuestion extends Question {
    renderDisplay() {
        this.render(`<div class="mb-3">${this.label()}
            <input class="form-control" type="number" name="${escapeHtml(this.fullVarname)}"></div>`);
    }
    validate() {
        const value = this.response();
        return Boolean(value) && !isNaN(+value);
    }
    response() {
        return this.el.querySelector('input').value;
    }
}

class AutoCompleteQuestion extends Question {
    renderDisplay() {
        const name = escapeHtml(this.fullVarname);
        this.render(`<div class="mb-3">${this.label()}
            <div class="form-check">
              <input class="form-check-input" type="radio" name="${name}" value="sureLabel" id="${name}_sure">
              <label class="form-check-label" for="${name}_sure">${this.options.sureLabel || ''}</label>
            </div>
            <div class="autocomplete position-relative ms-4 mb-2" hidden>
              <input type="text" class="form-control" autocomplete="off" placeholder="${escapeHtml(this.options.sureLabelPlaceholder || '')}">
              <ul class="dropdown-menu w-100"></ul>
            </div>
            <div class="form-check">
              <input class="form-check-input" type="radio" name="${name}" value="unsureLabel" id="${name}_unsure">
              <label class="form-check-label" for="${name}_unsure">${this.options.unsureLabel || ''}</label>
            </div></div>`);
        const box = this.el.querySelector('.autocomplete');
        this.el.querySelectorAll('input[type=radio]').forEach((radio) => {
            radio.addEventListener('change', () => { box.hidden = radio.value !== 'sureLabel'; });
        });
        attachAutocomplete(box.querySelector('input'), box.querySelector('.dropdown-menu'), this.options.autoCompleteUrl);
    }
    validate() {
        return this.response() != "";
    }
    response() {
        const checked = this.el.querySelector('input[type=radio]:checked');
        const radioValue = checked ? checked.value : undefined;
        if (radioValue == "unsureLabel") {
            return "unsure";
        }
        const specificInput = this.el.querySelector('input[type=text]').value;
        if (radioValue == "sureLabel" && specificInput != "") {
            return "sure:" + specificInput;
        }
        return "";
    }
}

// Suggestion list for a text input. The service gets ?q=<text> and returns a JSON array of
// strings or of {value, text} objects.
function attachAutocomplete(input, menu, url) {
    let timer = null;
    let requestId = 0;
    function close() {
        menu.classList.remove('show');
        menu.replaceChildren();
    }
    function choose(value) {
        input.value = value;
        close();
        input.dispatchEvent(new Event('change', { bubbles: true }));
    }
    async function lookup() {
        const query = input.value.trim();
        const id = ++requestId;
        if (!url || query.length < 2) {
            close();
            return;
        }
        let items;
        try {
            const sep = url.includes('?') ? '&' : '?';
            const response = await fetch(url + sep + 'q=' + encodeURIComponent(query));
            items = await response.json();
        } catch (e) {
            console.error('Autocomplete lookup failed', e);
            close();
            return;
        }
        if (id !== requestId || !Array.isArray(items)) return;
        menu.replaceChildren(...items.slice(0, 10).map((item) => {
            const value = typeof item === 'object' && item !== null ? (item.value !== undefined ? item.value : item.text) : item;
            const text = typeof item === 'object' && item !== null ? (item.text !== undefined ? item.text : item.value) : item;
            const li = document.createElement('li');
            const a = document.createElement('a');
            a.className = 'dropdown-item';
            a.href = '#';
            a.textContent = text;
            a.addEventListener('mousedown', (e) => { e.preventDefault(); choose(String(value)); });
            li.append(a);
            return li;
        }));
        menu.classList.toggle('show', items.length > 0);
    }
    input.addEventListener('input', () => {
        clearTimeout(timer);
        timer = setTimeout(lookup, 250);
    });
    input.addEventListener('blur', () => setTimeout(close, 150));
    input.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') close();
    });
}

class UploadQuestion extends Question {
    renderDisplay() {
        this.render(`<div class="mb-3">${this.label()}
            <input class="form-control" type="file" accept="image/*">
            <input type="hidden" name="${escapeHtml(this.fullVarname)}">
            <img class="img-thumbnail mt-2" alt="uploaded image" hidden></div>`);
        const fileInput = this.el.querySelector('input[type=file]');
        const hidden = this.el.querySelector('input[type=hidden]');
        const img = this.el.querySelector('img');
        fileInput.addEventListener('change', () => {
            const file = Array.from(fileInput.files).find((f) => /image.*/.test(f.type));
            if (!file) return;
            const reader = new FileReader();
            reader.onload = (e) => {
                img.src = e.target.result;
                img.hidden = false;
                hidden.value = e.target.result;
                this.el.dispatchEvent(new Event('change', { bubbles: true }));
            };
            reader.readAsDataURL(file);
        });
    }
    validate() {
        const value = this.response();
        return value != "" && value.length <= 16 * 1024 * 1024;
    }
    response() {
        return this.el.querySelector('input[type=hidden]').value;
    }
}

// Task content can resize the two panels with
// window.parent.dispatchEvent(new CustomEvent("ResizeWindow", {detail: {left: "30%", right: "70%"}}))
class ResizeWindowQuestion extends Question {
    renderDisplay() {
        this.el.replaceChildren();
        window.addEventListener("ResizeWindow", (e) => {
            document.querySelector(".splitscreen-left").style.width = e.detail.left;
            document.querySelector(".splitscreen-right").style.width = e.detail.right;
        });
    }
    validate() {
        return true;
    }
    response() {
        return "true";
    }
}

// Task content reports a value with
// window.parent.dispatchEvent(new CustomEvent("<module>:<varname>", {detail: {...}}))
class EventListenerQuestion extends Question {
    renderDisplay() {
        this.render(`<div class="mb-3">${this.label()}</div>`);
        this.responseValue = "";
        window.addEventListener(this.fullVarname, (e) => {
            this.responseValue = JSON.stringify(e.detail);
        });
    }
    validate() {
        return this.response() != "";
    }
    response() {
        return this.responseValue;
    }
}

class CategoricalQuestion extends Question {
    shouldBeSideways() {
        return this.options.layout === 'horizontal' ||
            (this.content.length >= 5 && this.content.every((choice) => choice.text.length <= 2));
    }
    shouldBeDropdown() {
        return this.options.layout === 'dropdown';
    }
    isNested() {
        return this.content.some((c) => c.text.includes('|'));
    }
    renderDisplay() {
        if (this.isNested()) {
            this.renderNested();
        } else if (this.shouldBeDropdown()) {
            this.render(this.dropdownHtml());
        } else if (this.shouldBeSideways()) {
            this.render(this.sidewaysHtml());
        } else {
            this.render(this.verticalHtml());
        }
    }
    radioHtml(name, value, text, id, extra) {
        return `<div class="form-check">
            <input class="form-check-input" type="radio" name="${escapeHtml(name)}" value="${escapeHtml(value)}" id="${escapeHtml(id)}" ${extra || ''}>
            <label class="form-check-label" for="${escapeHtml(id)}">${text}</label></div>`;
    }
    verticalHtml() {
        return `<div class="mb-3">${this.label()}
            ${this.content.map((choice, i) => this.radioHtml(this.fullVarname, choice.value, choice.text, this.fullVarname + '_' + i)).join('')}</div>`;
    }
    dropdownHtml() {
        return `<div class="mb-3">${this.label()}
            <select class="form-select" name="${escapeHtml(this.fullVarname)}">
              <option value="">Please make a selection</option>
              ${this.content.map((choice) => `<option value="${escapeHtml(choice.value)}">${choice.text}</option>`).join('')}
            </select></div>`;
    }
    sidewaysHtml() {
        const name = this.fullVarname;
        const o = this.options;
        const outside = Array.isArray(o.outsideCategories) ? o.outsideCategories : [];
        const id = (v) => escapeHtml(name + '_' + v);
        const radio = (v) => `<td><input class="form-check-input" id="${id(v)}" type="radio" name="${escapeHtml(name)}" value="${escapeHtml(v)}"></td>`;
        const spacer = outside.length ? '<th><div style="display: block; width: 2em;"></div></th>' : '';
        return `<div class="mb-3">
            <label class="form-label question-label">${this.questiontext}</label>
            <table class="radio-table">
              <tr>
                ${o.lowLabel ? '<th></th>' : ''}
                ${this.content.map((c) => `<th><label for="${id(c.value)}">${c.text}</label></th>`).join('')}
                ${o.highLabel ? '<th></th>' : ''}
                ${spacer}${outside.map((cat) => `<th><label for="${id(cat)}">${escapeHtml(cat)}</label></th>`).join('')}
              </tr>
              <tr>
                ${o.lowLabel ? `<td>${o.lowLabel}</td>` : ''}
                ${this.content.map((c) => radio(c.value)).join('')}
                ${o.highLabel ? `<td>${o.highLabel}</td>` : ''}
                ${spacer.replace(/th>/g, 'td>')}${outside.map(radio).join('')}
              </tr>
            </table></div>`;
    }
    constructNesting() {
        const nest = {};
        this.content.forEach((c) => {
            let pointer = nest;
            c.text.split(/\s*\|\s*/).forEach((token) => {
                pointer = pointer[token] || (pointer[token] = {});
            });
            pointer['__val__'] = c.value;
        });
        return nest;
    }
    nestedHtml(nest, n) {
        n = n + 1;
        const name = '__' + this.fullVarname + '__' + n;
        let html = n <= 1 ? `<label class="form-label question-label">${this.questiontext}</label>` : '';
        html += `<div class="nested-group" nesting-level="${n}" ${n > 1 ? 'hidden' : ''}>`;
        Object.keys(nest).forEach((choice, i) => {
            if (choice === '__val__') return;
            const node = nest[choice];
            const isLeaf = Object.prototype.hasOwnProperty.call(node, '__val__');
            const id = name + '_' + i + '_' + Math.random().toString(36).slice(2, 8);
            html += `<div class="form-check">
                <input class="form-check-input" type="radio" nesting-level="${n}" name="${escapeHtml(name)}" value="${escapeHtml(isLeaf ? node['__val__'] : '')}" id="${escapeHtml(id)}">
                <label class="form-check-label" for="${escapeHtml(id)}">${choice}</label>
                ${isLeaf ? '' : this.nestedHtml(node, n)}
              </div>`;
        });
        return html + '</div>';
    }
    renderNested() {
        this.render(`<div class="mb-3">${this.nestedHtml(this.constructNesting(), 0)}</div>`);
        const top = this.el;
        top.querySelectorAll('input[type="radio"]').forEach((radio) => {
            radio.addEventListener('change', () => {
                const level = parseInt(radio.getAttribute('nesting-level'), 10);
                // clear selections of other terminal options
                top.querySelectorAll('input[type="radio"]').forEach((other) => {
                    if (other.value && other !== radio) other.checked = false;
                });
                top.querySelectorAll('.nested-group').forEach((group) => {
                    if (parseInt(group.getAttribute('nesting-level'), 10) > level) group.hidden = true;
                });
                const child = radio.parentElement.querySelector(':scope > .nested-group');
                if (child) child.hidden = false;
            });
        });
    }
    validate() {
        const resp = this.response();
        return !(resp == "" || resp === undefined);
    }
    response() {
        if (this.shouldBeDropdown() && !this.isNested()) {
            return this.el.querySelector('select').value;
        }
        const checked = Array.from(this.el.querySelectorAll('input[type=radio]:checked')).find((r) => r.value !== "");
        return checked ? checked.value : undefined;
    }
}

const QUESTION_TYPES = {
    numeric: NumericQuestion,
    categorical: CategoricalQuestion,
    eventlistener: EventListenerQuestion,
    resizewindow: ResizeWindowQuestion,
    text: TextQuestion,
    autocomplete: AutoCompleteQuestion,
    approximatetext: ApproximateTextQuestion,
    url: URLQuestion,
    comment: CommentQuestion,
    imageupload: UploadQuestion
};

function createQuestion(el, question, moduleName) {
    const QuestionType = QUESTION_TYPES[question.valuetype];
    if (!QuestionType) {
        throw new Error("Error: could not find type " + question.valuetype);
    }
    return new QuestionType(el, Object.assign({}, question, { fullVarname: moduleName + ":" + question.varname }));
}
