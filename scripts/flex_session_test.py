"""Test whether a Flex sign-in made on a phone also works from another machine.

Run on the server, paste the code copied from the Ragra Flex Test app, and
leave it running. It only reads the marks page, and keeps nothing on disk.

    python3 flex_session_test.py                 # check every 15 minutes
    python3 flex_session_test.py --minutes 60    # test an idle session
"""

import argparse
import getpass
import time
import urllib.error
import urllib.request

MARKS = "https://flexstudent.nu.edu.pk/Student/StudentMarks"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def check(cookie: str) -> str:
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(MARKS, headers={"Cookie": cookie, "User-Agent": "Ragra-session-test"})
    try:
        with opener.open(request, timeout=30) as response:
            page = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        if 300 <= exc.code < 400 and "/login" in exc.headers.get("Location", "").lower():
            return "signed out"
        return f"could not check (HTTP {exc.code})"
    except OSError as exc:
        return f"could not check ({type(exc).__name__})"
    return "signed out" if 'id="frmlogin"' in page else "signed in"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--minutes", type=int, default=15, help="time between checks")
    args = parser.parse_args()
    cookie = getpass.getpass("Paste the code from the app (it stays hidden): ").strip()
    started = time.monotonic()
    while True:
        result = check(cookie)
        lasted = int((time.monotonic() - started) / 60)
        print(f"{time.strftime('%d %b %H:%M')}  after {lasted} min: {result}", flush=True)
        if result == "signed out":
            return
        time.sleep(max(1, args.minutes) * 60)


if __name__ == "__main__":
    main()
