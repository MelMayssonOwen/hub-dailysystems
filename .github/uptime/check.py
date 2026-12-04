#!/usr/bin/env python3
"""Outside uptime check. An open GitHub issue is the alert state:
one issue when something fails twice in a row, closed once on recovery."""
import json, os, socket, ssl, subprocess, sys, time, urllib.request

URLS = os.environ.get("CHECK_URLS", "https://timetopost.co/ https://timetopost.co/pricing/ "
                      "https://timetopost.co/login/ https://api.timetopost.co/health").split()
CERT_HOSTS = os.environ.get("CERT_HOSTS", "timetopost.co api.timetopost.co").split()
MIN_CERT_DAYS = 14
RETRY_SECONDS = int(os.environ.get("RETRY_SECONDS", "60"))
DRY_RUN = os.environ.get("DRY_RUN")  # path: render alerts to this file, touch no GitHub issue
OWNER = os.environ.get("ALERT_ASSIGNEE", "")
DOWN, CERT = "Uptime alert: site check failing", "Uptime alert: certificate"


def check_url(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "uptime-check"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return None if r.status == 200 else f"{url} returned HTTP {r.status}"
    except Exception as e:
        return f"{url} failed: {getattr(e, 'code', None) or getattr(e, 'reason', None) or type(e).__name__}"


def check_cert(host):
    try:
        with socket.create_connection((host, 443), timeout=20) as s:
            with ssl.create_default_context().wrap_socket(s, server_hostname=host) as t:
                end = ssl.cert_time_to_seconds(t.getpeercert()["notAfter"])
        days = int((end - time.time()) // 86400)
        print(f"cert {host}: {days} days left")
        return f"{host} certificate expires in {days} days" if days < MIN_CERT_DAYS else None
    except Exception as e:
        return f"{host} certificate check failed: {type(e).__name__}"


def twice(check, targets):
    """Only what fails on both attempts counts."""
    failed = []
    for t in targets:
        err = check(t)
        print(f"{t}: {err or 'ok'}")
        if err:
            failed.append(t)
    if not failed:
        return []
    time.sleep(RETRY_SECONDS)
    errors = []
    for t in failed:
        err = check(t)
        print(f"retry {t}: {err or 'ok'}")
        if err:
            errors.append(err)
    return errors


def gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def open_issue(title):
    if DRY_RUN:
        state = DRY_RUN + ".state"
        return title if os.path.exists(state) and title in open(state).read().splitlines() else None
    issues = json.loads(gh("issue", "list", "--state", "open", "--limit", "100", "--json", "number,title"))
    return next((str(i["number"]) for i in issues if i["title"] == title), None)


def alert(title, body):
    if DRY_RUN:
        with open(DRY_RUN, "a") as f:
            f.write(f"ALERT | {title}\n{body}\n\n")
        with open(DRY_RUN + ".state", "a") as f:
            f.write(title + "\n")
    else:
        extra = ["--assignee", OWNER] if OWNER else []
        gh("issue", "create", "--title", title, "--body", body, *extra)
    print(f"alert sent: {title}")


def recover(title, ref):
    if DRY_RUN:
        with open(DRY_RUN, "a") as f:
            f.write(f"RECOVERED | {title}\n\n")
        state = DRY_RUN + ".state"
        keep = [x for x in open(state).read().splitlines() if x != title]
        with open(state, "w") as f:
            f.write("".join(x + "\n" for x in keep))
    else:
        gh("issue", "close", ref, "--comment", "Recovered. All checks for this alert pass again.")
    print(f"recovery sent: {title}")


def main():
    for title, errors in ((DOWN, twice(check_url, URLS)), (CERT, twice(check_cert, CERT_HOSTS))):
        ref = open_issue(title)
        if errors and not ref:
            alert(title, "Failed twice in a row:\n" + "\n".join(f"- {e}" for e in errors))
        elif not errors and ref:
            recover(title, ref)
        else:
            print(f"{title}: {'still failing, no new alert' if errors else 'fine'}")


if __name__ == "__main__":
    sys.exit(main())
