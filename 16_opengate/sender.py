"""
How a site sends its queue to the service over HTTP.

outbox.py asks for a `send(site_id, events, oldest)` that returns the last event number the cloud holds or
raises ConnectionError. This is that function for a real network. Anything that means "not now" is turned
into ConnectionError, so the events stay in the queue: no answer, a timeout, a 5xx reply such as the 503 a
region gives while its database is still a replica, or one of the few 4xx replies that mean "wait".
"""

import httpx

TRY_AGAIN = (408, 425, 429)  # request timed out, too early, too many requests: Front Door's rate limit answers 429


def over_http(client, base_url, token, timeout=2.0):
    """A `send` for Outbox.flush. `client` is an httpx.Client, `base_url` may be a string or a function
    returning one, so a site can be pointed at another region while it runs."""
    def send(site_id, events, oldest):
        base = base_url() if callable(base_url) else base_url
        try:
            reply = client.post(f"{base}/sites/{site_id}/events", json={"events": events, "oldest": oldest},
                                headers={"Authorization": f"Bearer {token}"}, timeout=timeout)
        except httpx.HTTPError as problem:
            raise ConnectionError(str(problem)) from problem
        if reply.status_code >= 500 or reply.status_code in TRY_AGAIN:
            raise ConnectionError(f"the service answered {reply.status_code}")
        reply.raise_for_status()  # any other 4xx is a mistake in the request, and waiting will not fix it
        return reply.json()["held"]
    return send
