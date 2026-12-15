"""Run interactively. Only a fixed test prompt goes to Cloudflare."""
import getpass
import re
import sys
import warnings

import httpx


def check(account, token, post=httpx.post):
    if not re.fullmatch(r"[a-fA-F0-9]{32}", account):
        return "Invalid account ID. Copy only the 32 characters."
    if not token or not token.isascii() or any(c.isspace() for c in token):
        return "Enter only the API token, without a Bearer prefix."
    try:
        response = post(
            f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
                "messages": [{"role": "user", "content": "Reply only with OK."}],
                "max_tokens": 8,
            },
            timeout=20,
            follow_redirects=False,
        )
    except httpx.HTTPError:
        return "Network error contacting Cloudflare."
    status = response.status_code
    try:
        data = response.json()
        if status == 200:
            answer = data["choices"][0]["message"]["content"]
            if isinstance(answer, str) and answer.strip():
                return "PASS - Cloudflare returned a model reply."
        code = data["errors"][0]["code"]
        if type(code) is int:
            return f"HTTP {status} - Cloudflare code {code}"
    except (ValueError, TypeError, KeyError, IndexError):
        pass
    return f"HTTP {status} - no usable model reply."


if __name__ == "__main__":
    if not sys.stdin.isatty():
        sys.exit("Run in an interactive terminal.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    try:
        account = input("Cloudflare account ID: ").strip()
        result = check(account, getpass.getpass("Workers AI API token (hidden): ").strip())
    except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
        sys.exit("Cancelled.")
    print(result)
    sys.exit(0 if result.startswith("PASS") else 1)
