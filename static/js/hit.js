"use strict";

const $id = (id) => document.getElementById(id);
const $q = (selector) => document.querySelector(selector);

function setVisible(el, visible) {
    if (el) el.hidden = !visible;
}

function getAdminTask() {
    const prefix = '#task=';
    return window.location.hash.startsWith(prefix) ? window.location.hash.slice(prefix.length) : undefined;
}

let haveUsedForcedHit = false;
function getForcedHit() {
    if (haveUsedForcedHit) return undefined;
    haveUsedForcedHit = true;
    const prefix = '#id=';
    return window.location.hash.startsWith(prefix) ? window.location.hash.slice(prefix.length) : undefined;
}

function scrollModules(toBottom) {
    const div = $id('hit-modules-scroll');
    div.scrollTo({ top: toBottom ? div.scrollHeight : 0, behavior: 'smooth' });
}

async function ping() {
    try {
        await Api.post('/worker/ping', {});
        setVisible($id('ping-error'), false);
    } catch (e) {
        if ($id('ping-error').hidden) {
            setVisible($id('ping-error'), true);
            scrollModules(false);
        }
    }
    setTimeout(ping, 5000);
}

let currentTypeGroup = null;

function whenContentFrameReady(callback) {
    const frame = $id('hit-content-iframe');
    const doc = frame.contentDocument;
    if (doc && doc.readyState === 'complete' && doc.getElementById('content')) {
        callback(doc);
    } else {
        frame.addEventListener('load', () => callback(frame.contentDocument), { once: true });
    }
}

// Inserts task HTML into the content frame and runs its inline/external scripts in order,
// so that functions used by <contentUpdate> are defined in the frame.
function setTaskContent(doc, html) {
    const container = doc.getElementById('content');
    container.innerHTML = html;
    container.querySelectorAll('script').forEach((oldScript) => {
        const script = doc.createElement('script');
        Array.from(oldScript.attributes).forEach((attr) => script.setAttribute(attr.name, attr.value));
        if (oldScript.src) {
            script.async = false;
        }
        script.textContent = oldScript.textContent;
        oldScript.replaceWith(script);
    });
}

function showWithData(task, modules) {
    setVisible($q('.content-main'), true);
    setVisible($id('login-panel'), false);
    whenContentFrameReady((doc) => {
        setTaskContent(doc, task.content);
        currentTypeGroup = new CTypeGroup();
        const holder = $id('hit-modules');
        holder.replaceChildren();
        task.modules.forEach((name, i) => {
            const li = document.createElement('li');
            const moduleContainer = document.createElement('div');
            li.append(moduleContainer);
            holder.append(li);
            const module = new CType(moduleContainer, currentTypeGroup, modules[name]);
            module.renderDisplay();
            if (i === 0) {
                currentTypeGroup.showType(module);
            }
        });
    });
}

let hitLoadingTime = undefined;

function showError(id, text) {
    const el = $id(id);
    if (text !== undefined) el.textContent = text;
    setVisible(el, true);
}

async function requestNextTask(response) {
    // Response is from the server indicating whether validation succeeded.
    $id('next-task-button').disabled = false;
    if (response && response.error) {
        switch (response.explanation) {
            case 'no_cookies':
                $id('next-task-button').disabled = true;
                showError('other-error', 'Your cookies were cleared and you are no longer authenticated. Please reload this page and login with your worker id again.');
                scrollModules(false);
                break;
            case 'not_logged_in':
                $id('next-task-button').disabled = true;
                showError('other-error', 'You are not logged in. Please reload this page and login with your worker id again.');
                scrollModules(false);
                break;
            case 'invalid_response':
                showError('validation-error');
                scrollModules(true);
                break;
            default:
                showError('unknown-error');
                scrollModules(true);
                break;
        }
        return;
    }

    if (hitLoadingTime === undefined) {
        hitLoadingTime = Date.now();
    }
    const adminTask = getAdminTask();
    if (adminTask !== undefined) {
        $id('next-task-button').disabled = true;
        $id('return-hit').disabled = true;
        $id('hit-progress').textContent = "Single task view";
        const data = await Api.get('/admin/tasks/' + encodeURIComponent(adminTask));
        setVisible($q('.loading-holder'), false);
        showWithData(data.task, data.modules);
        return;
    }
    const postData = {};
    const forcedId = getForcedHit();
    if (forcedId !== undefined) {
        postData.force = true;
        postData.hitid = forcedId;
        postData.workerid = $q('#login-panel input').value;
    }
    const data = await Api.post('/HIT/view/', postData);
    setVisible($q('.loading-holder'), false);

    if (data.no_hits) {
        setVisible($q('.content-main'), false);
        setVisible($id('login-panel'), false);
        setVisible($q('.turk-verify-content'), false);
        if (data.unfinished_hits && (Date.now() - hitLoadingTime) < 45000) {
            setVisible($q('.loading-holder'), true);
            setTimeout(requestNextTask, 5000);
        } else {
            setVisible($q('.turk-no-hits'), true);
        }
        return;
    }

    if (data.needs_login) {
        if (data.reforce) {
            haveUsedForcedHit = false;
        }
        setVisible($id('login-panel'), true);
        $q('#login-panel input').focus();
        return;
    }

    setVisible($q('.content-main'), true);
    setVisible($id('login-panel'), false);

    if (data.reload_for_first_task) {
        requestNextTask();
    } else if (data.completed_hit) {
        setVisible($q('.content-main'), false);
        setVisible($id('login-panel'), false);
        setVisible($q('.turk-verify-content'), true);
        $q('.turk-verify-content .secret-code').textContent = data.verify_code;
    } else {
        $id('hit-progress').textContent = "You are on task " + (+data.task_num + 1) + " of " + data.num_tasks + ".";
        showWithData(data.task, data.modules);
    }
}

async function submitTask() {
    $id('next-task-button').disabled = true;
    let response;
    try {
        response = await Api.post('/HIT/submit/', { data: JSON.stringify(currentTypeGroup.serialize()) });
    } catch (e) {
        showError('unknown-error');
        scrollModules(true);
        $id('next-task-button').disabled = false;
        return;
    }
    await requestNextTask(response);
}

function onLoad() {
    ping();

    $id('return-hit').addEventListener('click', (e) => {
        e.preventDefault();
        if (window.confirm('Are you sure you want to return this HIT? You will lose all of your progress and this HIT will be assigned to another worker.')) {
            window.location.href = '/HIT/return';
        }
    });

    $id('next-task-button').addEventListener('click', (evt) => {
        evt.preventDefault();
        setVisible($id('validation-error'), false);
        setVisible($id('unknown-error'), false);
        if (currentTypeGroup.validate()) {
            submitTask();
        } else {
            const invalid = $q('.question-invalid');
            if (invalid) {
                $id('hit-modules-scroll').scrollTop = invalid.offsetTop - 16 * 5;
            }
        }
    });

    $id('login-form').addEventListener('submit', async (evt) => {
        evt.preventDefault();
        await Api.post('/worker/login/', { workerid: $q('#login-panel input').value });
        requestNextTask();
    });

    document.body.addEventListener('click', (e) => {
        if (!e.target.closest('.popover') && !e.target.classList.contains('help')) {
            hideAllPopovers();
        }
    });

    requestNextTask();
}

document.addEventListener('DOMContentLoaded', onLoad);
