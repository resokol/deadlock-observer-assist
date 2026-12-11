// Retry only temporary transport failures, never discard a missing delta.
export function transientRelayError(error) {
    return error?.retryable === true || ['TimeoutError', 'AbortError'].includes(error?.name)
        || (error?.name === 'TypeError' && /fetch|network|socket/i.test(error.message || ''))
        || error?.status === 408 || error?.status === 429
        || (Number.isInteger(error?.status) && error.status >= 500 && error.status < 600);
}

export function retryableFragment(error) {
    return transientRelayError(error) || error?.status === 404 || error?.status === 405;
}

export async function readFragmentWithRetry(read, wait, retries=3) {
    for (let attempt = 0; ; attempt++) {
        try { return await read(); }
        catch (error) {
            if (!retryableFragment(error) || attempt >= retries) throw error;
            await wait(Math.min(4000, 700 * 2 ** attempt));
        }
    }
}
