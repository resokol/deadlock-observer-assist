function broadcastUrl(input) {
    const url = new URL(input);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
        throw new Error('Ожидается HTTP(S) URL трансляции SourceTV.');
    }
    url.pathname = url.pathname.replace(/\/(?:sync)?$/, '').replace(/\/+$/, '');
    url.hash = '';
    return url;
}

export async function resolveBroadcast(input, fetchUrl = fetch) {
    if (!/^\d{1,20}$/.test(input)) return broadcastUrl(input);
    const api = 'https://api.deadlock-api.com/v1/matches';
    try {
        const response = await fetchUrl(`${api}/live/urls`, { signal: AbortSignal.timeout(2500) });
        if (response.ok) {
            const entries = await response.json();
            const stored = entries.find(entry => String(entry.match_id) === input)?.broadcast_url;
            if (stored) return broadcastUrl(stored);
        }
    } catch {
        // The cached list can be unavailable even when match lookup succeeds.
    }
    const response = await fetchUrl(`${api}/${input}/live/url`, { signal: AbortSignal.timeout(9000) });
    if (response.status === 400) {
        const body = await response.text().catch(() => '');
        let detail = body;
        try {
            const parsed = JSON.parse(body);
            detail = parsed?.message ?? parsed?.error ?? parsed?.detail ?? parsed;
        } catch {
            // The API can return a plain-text reason.
        }
        const reason = typeof detail === 'string' && !detail.trimStart().startsWith('<')
            ? detail.trim().replace(/\s+/g, ' ').slice(0, 300) : '';
        throw new Error(`Deadlock API отклонил запрос трансляции матча ${input} (HTTP 400).` +
            (reason ? ` Ответ API: ${reason}.` : '') + ' Если у вас есть URL SourceTV, вставьте его вместо ID.');
    }
    if (response.status === 429) {
        throw new Error('Deadlock API ограничил частоту запросов. Можно вставить готовый URL трансляции.');
    }
    if (response.status === 404) {
        throw new Error(`Для матча ${input} пока нет трансляции SourceTV.`);
    }
    if (!response.ok) throw new Error(`Deadlock API: HTTP ${response.status}.`);
    const { broadcast_url: url } = await response.json();
    if (!url) throw new Error(`Deadlock API не вернул адрес трансляции матча ${input}.`);
    return broadcastUrl(url);
}
