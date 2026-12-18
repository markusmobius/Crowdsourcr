"use strict";

const $id = (id) => document.getElementById(id);
const seenEvents = {};

function setVisible(el, visible) {
    el.hidden = !visible;
}

function modal(id) {
    return bootstrap.Modal.getOrCreateInstance($id(id));
}

function link(href, text) {
    const a = document.createElement('a');
    a.href = href;
    a.target = '_blank';
    a.rel = 'noopener';
    a.textContent = text;
    return a;
}

const MTURK_FIELDS = [
    // [form field suffix, turkinfo key, default when empty]
    ['HitPayment', 'hitpayment'],
    ['BonusPayment', 'bonus'],
    ['HitTitle', 'title'],
    ['HitDescription', 'description'],
    ['HitKeywords', 'keywords'],
    ['HitLifetime', 'lifetime', 12 * 3600],
    ['HitLocales', 'locales', 'US'],
    ['HitPCapproved', 'pcapproved', 95],
    ['HitMinCompleted', 'mincompleted', 100],
    ['CustomQualification', 'customQualification'],
    ['CustomQualificationMinScore', 'customQualificationMinScore', 100],
    ['InvalidReplacementIntervalSeconds', 'invalidReplacementIntervalSeconds', 600]
];

async function refreshStatus(updateTurkInfo) {
    const data = await Api.get('/admin/info/' + Api.nocache());
    updateStatus(data, updateTurkInfo);
    return data;
}

async function runAction(url, buttonId, afterwards) {
    setVisible($id(buttonId), false);
    setVisible($id(buttonId + '-submitting'), true);
    try {
        await Api.post(url, {});
    } catch (e) {
        console.error(e);
    }
    try {
        await refreshStatus(false);
    } finally {
        setVisible($id(buttonId), true);
        setVisible($id(buttonId + '-submitting'), false);
        afterwards();
    }
}

function beginRun() {
    runAction('/admin/recruit/begin', 'admin-begin-run', () => {
        setVisible($id('admin-begin-run-original'), false);
        setVisible($id('admin-end-run-original'), true);
        modal('beginRunModal').hide();
    });
}

function endRun() {
    runAction('/admin/recruit/end/', 'admin-end-run', () => {
        setVisible($id('admin-end-run-original'), false);
        setVisible($id('admin-begin-run-original'), true);
        modal('endRunModal').hide();
    });
}

function openEditModal() {
    setVisible($id('editHITparameters'), true);
    setVisible($id('editHITparameters-submitting'), false);
    MTURK_FIELDS.forEach(([suffix, , fallback]) => {
        const value = $id('static' + suffix).value;
        $id('edit' + suffix).value = (value === '' && fallback !== undefined) ? fallback : value;
    });
    setVisible($id('editHitWarning'), false);
    setVisible($id('editHitServerWarning'), false);
    modal('beginEditHitModal').show();
}

async function submitHitParameters() {
    const mturkInfo = {};
    MTURK_FIELDS.forEach(([suffix, key]) => { mturkInfo[key] = $id('edit' + suffix).value; });
    mturkInfo.hitpayment = parseFloat(mturkInfo.hitpayment);
    mturkInfo.bonus = parseFloat(mturkInfo.bonus);
    for (const key in mturkInfo) {
        if (key !== 'customQualification' && !mturkInfo[key]) {
            setVisible($id('editHitWarning'), true);
            return;
        }
    }
    setVisible($id('editHitWarning'), false);
    setVisible($id('editHitServerWarning'), false);
    setVisible($id('editHITparameters'), false);
    setVisible($id('editHITparameters-submitting'), true);
    let data;
    try {
        data = await Api.post('/admin/recruit/', { data: JSON.stringify(mturkInfo) });
    } catch (e) {
        data = { errors: ['Could not save the cHIT parameters (' + e.message + ').'] };
    }
    if (data && data.errors) {
        const warning = $id('editHitServerWarning');
        warning.replaceChildren(...data.errors.map((err) => {
            const p = document.createElement('p');
            p.textContent = err;
            return p;
        }));
        setVisible($id('editHITparameters-submitting'), false);
        setVisible($id('editHITparameters'), true);
        setVisible(warning, true);
        return;
    }
    try {
        await refreshStatus(true);
    } finally {
        setVisible($id('editHITparameters'), true);
        setVisible($id('editHITparameters-submitting'), false);
        modal('beginEditHitModal').hide();
    }
}

async function getStatus(updateTurkInfo) {
    try {
        await refreshStatus(updateTurkInfo);
    } catch (e) {
        const info = $id('admin-server-info');
        info.replaceChildren();
        const span = document.createElement('span');
        span.className = 'text-danger';
        span.textContent = 'Error updating server information';
        info.append(span);
        setVisible(info, true);
    }
    setTimeout(getStatus, 5000);
}

function setUploadEnabled(enabled, title) {
    $id('upload-btn').disabled = !enabled;
    $id('upload-btn').title = title || '';
}

function updateStatus(data, updateTurkInfo) {
    if (!data.authed) {
        if (data.reason === 'not_admin') {
            $id('admin-login-info').textContent = 'You are not an admin.  Talk to a superadmin to add you to the admins.';
        } else if (data.reason === 'no_login') {
            // Not authenticated. Just redirect to the login page.
            window.location = "/admin/login";
        } else {
            $id('admin-login-info').textContent = 'You cannot see this for some unknown reason.';
        }
        return;
    }
    const hitinfo = data.hitinfo;
    const turkinfo = data.turkinfo;
    $id('admin-login-info').textContent = 'Logged in as ' + (data.full_name || data.email) + ' (' + data.email + ').';
    $id('admin-server-info').textContent = 'Server is running in ' + data.environment + ' mode.';
    setVisible($id('admin-superadmin'), Boolean(data.superadmin));
    $id('admin-task-info').textContent = hitinfo.num_hits + ' HITs (' + hitinfo.num_tasks + ' tasks) loaded. ' +
        hitinfo.num_completed_hits + ' HITs (' + hitinfo.num_completed_tasks + ' tasks) complete. ' +
        hitinfo.num_completed_hits_validation_notpassed + ' invalid HITs ' +
        '(' + hitinfo.num_extra_assignments + ' extra assignments created, ' + hitinfo.num_pending_extra_assignments + ' pending assignments).';

    const turkInfoEl = $id('admin-turk-info');
    if (!turkinfo || !data.turkbalance || hitinfo.num_hits == 0) {
        $id('openEditModalButton').disabled = false;
        if (!turkinfo) {
            turkInfoEl.textContent = 'MTurk HIT parameters need to be defined.';
        } else if (!data.turkbalance) {
            turkInfoEl.textContent = 'Could not authenticate with MTurk.';
        } else {
            turkInfoEl.textContent = 'Survey needs to be uploaded.';
        }
        setVisible($id('admin-begin-run-original'), false);
        setUploadEnabled(true);
    } else {
        turkInfoEl.textContent = 'MTurk authenticated. Current balance: ' + data.turkbalance;
        if (updateTurkInfo) {
            MTURK_FIELDS.forEach(([suffix, key]) => {
                const value = turkinfo[key];
                $id('static' + suffix).value = value === undefined || value === null ? '' : value;
            });
        }
        const bonusButton = $id('download-bonusinfo-btn');
        if (turkinfo.running) {
            const amazonLink = turkinfo.admin_host + "/mturk/manageHIT?HITId=" + encodeURIComponent(turkinfo.hitid);
            turkInfoEl.replaceChildren('HIT id:  ', link(amazonLink, turkinfo.hitid), '.');
            setVisible($id('admin-hit-info'), true);
            $id('admin-hit-info').replaceChildren(link(turkinfo.preview, 'View HIT'), '.');
            setVisible($id('admin-begin-run-original'), false);
            setVisible($id('admin-end-run-original'), true);
            setUploadEnabled(false, "An experiment is running.");
            bonusButton.disabled = true;
            bonusButton.title = "Stop the experiment to ensure MTurk workers are paid their bonuses.";
            $id('openEditModalButton').disabled = true;
        } else {
            const p = document.createElement('p');
            p.append(' Not currently running. ', link(turkinfo.admin_host + "/mturk/manageHITs", 'Manage HITs'));
            turkInfoEl.append(p);
            setVisible($id('admin-hit-info'), false);
            setVisible($id('admin-end-run-original'), false);
            setVisible($id('admin-begin-run-original'), true);
            setUploadEnabled(true);
            bonusButton.disabled = false;
            bonusButton.title = "";
            $id('openEditModalButton').disabled = false;
            const strong = (text) => {
                const s = document.createElement('strong');
                s.textContent = text;
                return s;
            };
            $id('submit-task-info').replaceChildren(
                strong("Projected Costs: $" + (1.2 * hitinfo.num_hits * (turkinfo.hitpayment + 0.01)).toFixed(2) + " - $" + (1.2 * hitinfo.num_hits * (turkinfo.hitpayment + turkinfo.bonus)).toFixed(2)),
                " (incl. MTurk fees) ", document.createElement('br'),
                "(" + hitinfo.num_hits + " HITs with " + turkinfo.hitpayment + " reward and up to " + turkinfo.bonus + " bonus per HIT) ", document.createElement('br'),
                strong("Available funds in " + data.environment + " mode: $" + data.turkbalance));
        }
    }

    const resolvedStatuses = {};
    (data.hitstatus.outstanding || []).forEach((hid) => { resolvedStatuses[hid] = 'outstanding'; });
    (data.hitstatus.completed || []).forEach((hid) => { resolvedStatuses[hid] = 'completed'; });
    document.querySelectorAll('[data-hit-id]').forEach((el) => {
        const status = Object.prototype.hasOwnProperty.call(resolvedStatuses, el.dataset.hitId) ? resolvedStatuses[el.dataset.hitId] : 'unseen';
        el.style.fontWeight = status === 'outstanding' ? 'bold' : 'normal';
        el.style.fontStyle = status === 'completed' ? 'italic' : 'normal';
        el.style.color = status === 'outstanding' ? 'red' : (status === 'completed' ? 'green' : 'orange');
    });

    const eventsEl = $id('admin-events-dest');
    let newEvents = false;
    (data.events || []).forEach((event) => {
        if (!Object.prototype.hasOwnProperty.call(seenEvents, event.date)) {
            seenEvents[event.date] = true;
            newEvents = true;
            const row = document.createElement('div');
            row.className = 'event';
            const date = document.createElement('div');
            date.className = 'event-date';
            date.textContent = String(new Date(event.date));
            const text = document.createElement('div');
            text.className = 'event-text';
            text.textContent = event.event;
            row.append(date, text);
            eventsEl.append(row);
        }
    });
    if (newEvents) {
        eventsEl.scrollTop = eventsEl.scrollHeight;
    }
}

function joinLinks(container, items, makeLink) {
    items.forEach((item, i) => {
        if (i > 0) container.append(', ');
        container.append(makeLink(item));
    });
}

async function getHITs() {
    const data = await Api.get('/admin/hits' + Api.nocache());
    setVisible($id('admin-hits'), false);
    setVisible($id('admin-hit-tasks'), false);
    if (data.ids !== undefined) {
        const dest = $id('admin-hits-dest');
        dest.replaceChildren();
        joinLinks(dest, data.ids.slice().sort(), (hid) => {
            const a = document.createElement('a');
            a.href = '#';
            a.textContent = hid;
            a.dataset.hitId = hid;
            a.addEventListener('click', (e) => {
                e.preventDefault();
                showTasks(hid);
            });
            return a;
        });
        setVisible($id('admin-hits'), true);
    }
}

async function showTasks(hid) {
    const holder = $id('admin-hit-tasks');
    setVisible(holder, false);
    holder.replaceChildren();
    const data = await Api.get('/admin/hits/' + encodeURIComponent(hid) + Api.nocache());
    const title = document.createElement('p');
    title.textContent = "Tasks for " + hid;
    const tasks = document.createElement('p');
    joinLinks(tasks, data.tasks, (tid) => link('/HIT/#task=' + encodeURIComponent(tid), tid));
    const showHit = document.createElement('p');
    showHit.append(link('/HIT/#id=' + encodeURIComponent(hid), 'Show HIT'));
    holder.append(title, tasks, showHit);
    setVisible(holder, true);
}

async function uploadXML() {
    setVisible($id('upload-btn'), false);
    setVisible($id('upload-btn-loading'), true);
    setVisible($id('xml-upload-error'), false);
    setVisible($id('xml-upload-success'), false);
    const file = $id('xml-upload-file').files[0];
    const data = new FormData();
    if (file) {
        data.append('file', file);
    }
    let result;
    try {
        result = await Api.post('/admin/xmlupload/', data);
    } catch (e) {
        result = { error: 'Upload failed (' + e.message + ').' };
    }
    setVisible($id('upload-btn'), true);
    setVisible($id('upload-btn-loading'), false);
    if (result && result.success !== undefined) {
        const message = $id('xml-upload-success');
        message.textContent = "Successfully uploaded.";
        for (const warning of result.warnings || []) {
            const line = document.createElement('div');
            line.textContent = 'Note: ' + warning;
            message.append(line);
        }
        setVisible(message, true);
    } else {
        $id('xml-upload-error').textContent = result ? result.error : 'Upload failed.';
        setVisible($id('xml-upload-error'), true);
    }
    getHITs();
}

async function reloadAdminList() {
    let admins;
    try {
        admins = await Api.get('/admin/all');
    } catch (e) {
        return; // only superadmins may list admins
    }
    const list = $id('administrator-all-list');
    list.replaceChildren(...admins.map((email) => {
        const li = document.createElement('li');
        li.className = 'list-group-item d-flex justify-content-between align-items-center';
        const name = document.createElement('span');
        name.textContent = email;
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'btn-close';
        remove.setAttribute('aria-label', 'Remove ' + email);
        remove.addEventListener('click', async () => {
            await Api.post('/admin/remove', { data: JSON.stringify({ email: email }) });
            reloadAdminList();
        });
        li.append(name, remove);
        return li;
    }));
}

function onReady() {
    $id('upload-btn').addEventListener('click', (e) => { e.preventDefault(); uploadXML(); });
    $id('admin-begin-run').addEventListener('click', (e) => { e.preventDefault(); beginRun(); });
    $id('admin-end-run').addEventListener('click', (e) => { e.preventDefault(); endRun(); });
    $id('download-data-btn').addEventListener('click', () => { window.location.href = '/admin/download/'; });
    $id('download-bonusinfo-btn').addEventListener('click', () => { window.location.href = '/admin/bonusinfo/'; });
    $id('openEditModalButton').addEventListener('click', openEditModal);
    $id('editHITparameters').addEventListener('click', (e) => { e.preventDefault(); submitHitParameters(); });
    $id('addAdminForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const email = $id('newAdmin').value.trim();
        $id('newAdmin').value = '';
        if (email) {
            await Api.post('/admin/new', { data: JSON.stringify({ email: email }) });
            reloadAdminList();
        }
    });

    getStatus(true);
    getHITs().catch(() => {});
    reloadAdminList();
}

document.addEventListener('DOMContentLoaded', onReady);
