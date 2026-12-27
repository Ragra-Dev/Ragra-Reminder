"""Cache rules for Ragra's bundled public assets."""

from pathlib import Path

from fastapi.staticfiles import StaticFiles


class PublicStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 206, 304):
            asset = Path(path)
            if asset.parts[:1] == ("icons",):
                response.headers["Cache-Control"] = "public, max-age=3600"
            elif asset == Path("chat-poll.js"):
                response.headers["Cache-Control"] = "public, max-age=300"
            elif asset == Path("sw.js"):
                response.headers["Cache-Control"] = "no-cache"
            elif asset.suffix == ".apk":
                # Without this Android saves the download as text and will not install it.
                response.headers["Content-Type"] = "application/vnd.android.package-archive"
                response.headers["Cache-Control"] = "no-cache"
        return response
