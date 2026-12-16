"use strict";

// Minimal fetch wrapper: form-encoded POSTs with Tornado's XSRF token, JSON responses parsed.
const Api = (() => {
    function getCookie(name) {
        const match = document.cookie.match('(?:^|;)\\s*' + name + '=([^;]*)');
        return match ? decodeURIComponent(match[1]) : undefined;
    }

    async function request(method, url, data) {
        const options = { method: method, credentials: 'same-origin', headers: {} };
        if (method !== 'GET') {
            const token = getCookie('_xsrf');
            if (token) {
                options.headers['X-XSRFToken'] = token;
            }
            if (data instanceof FormData) {
                options.body = data;
            } else {
                options.body = new URLSearchParams(data || {});
            }
        }
        const response = await fetch(url, options);
        const text = await response.text();
        let body = text;
        if (text && (response.headers.get('Content-Type') || '').includes('json')) {
            body = JSON.parse(text);
        }
        if (!response.ok) {
            const error = new Error('HTTP ' + response.status + ' for ' + url);
            error.status = response.status;
            error.body = body;
            throw error;
        }
        return body;
    }

    return {
        get: (url) => request('GET', url),
        post: (url, data) => request('POST', url, data),
        nocache: () => '?nocache=' + Date.now()
    };
})();

// Escapes text for use inside HTML text or attribute values.
function escapeHtml(value) {
    return String(value === undefined || value === null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}
