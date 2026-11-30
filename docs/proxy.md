# Proxy settings

We'll automatically use the `x-forwarded-for` header to determine the client's IP address when behind a proxy.

If you're publicly exposing your server without a load balancer in front of it, you should set the `AIKIDO_TRUST_PROXY` env var to `false` to ensure that the correct IP address is used. Otherwise, someone could potentially spoof their IP address by adding the above header and thus bypassing the rate limiting.

If you need to use a different header to determine the client's IP address, you can set the `AIKIDO_CLIENT_IP_HEADER` environment variable to the name of that header. This will override the default `x-forwarded-for` header.

```bash
# For DigitalOcean App Platform
AIKIDO_CLIENT_IP_HEADER=do-connecting-ip flask --app app run 
```

## Advanced proxy trust configuration

The `AIKIDO_TRUST_PROXY` environment variable controls whether Zen reads the IP header at all, and how it selects the client IP from it.

| Value                              | Behavior                                                                                                                                                                                 |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| _(not set)_ or `true`              | **Default.** Trust the header and use the first non-private IP found, scanning from right to left. Suitable for most deployments behind a reverse proxy.                                 |
| `false`                            | Ignore the header entirely and always use the remote address set by the server or middleware. Use this when your server is directly exposed to the internet without a proxy in front of it. |
| `1`, `2`, … _(positive integer n)_ | Trust the header and use the _n_-th IP from the right (1 = rightmost). Use this when a fixed number of trusted proxies are in front of your server. Private IPs are not skipped.         |

`1` selects the rightmost entry; use `true` to select the rightmost public IP instead.

> [!WARNING]
> The default mode works when the client is the rightmost **non-private** address in the header. If a public proxy appears to its right, such as a CDN in front of your load balancer, or your clients use private addresses, set `AIKIDO_TRUST_PROXY` to the number of proxies. If your server is directly exposed to the internet, set `AIKIDO_TRUST_PROXY=false`.

## Flask and Werkzeug's `ProxyFix`

If you use [Werkzeug's `ProxyFix`](https://werkzeug.palletsprojects.com/en/stable/middleware/proxy_fix/), set `AIKIDO_TRUST_PROXY` to the same number as its `x_for` (`1` by default), so that Zen picks the same client IP:

```python
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=2)  # with AIKIDO_TRUST_PROXY=2
```

Zen picks the IP from the header itself, so this works whether `ProxyFix` wraps `app.wsgi_app` or the whole app.
