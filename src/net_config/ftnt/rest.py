"""Fortinet製品 REST API の薄いクライアント(niquestsベース、製品非依存部分).

既存のPyPI製FortiGate APIライブラリは製品ごとに作りが異なり FAZ/FSW 等へ流用できないため、
「ベースURL + APIトークン + JSON」という共通部分だけを `FortiRestClient` にまとめ、
製品固有のエンドポイントは各製品のモジュール(例: `net_config.ftnt.fgt.api.FortiGateApi`)に置く。
FortiSwitch(スタンドアロン)など同じ `/api/v2/...` 形式の製品は `FortiRestClient` をそのまま流用できる。

`tools/policy_check` の `policy_check/fortios.py` で実装・実機確認(FortiOS 7.6.8)した上で、
2026-11-27に本モジュールへ移設した。移設時に追加した PUT / POST / 生データ取得も、
2026-11-28に実機(FortiOS 7.6.8)で動作を確認した(allowaccess の変更とコンフィグのバックアップ)。
"""

from __future__ import annotations

import logging
import time
from typing import Any

import niquests

logger = logging.getLogger(__name__)

# レスポンス本文をdebugログに残す最大文字数
_BODY_LOG_LIMIT = 2000


class ApiError(Exception):
    """API呼び出しの失敗(HTTPエラー/応答不正)."""

    def __init__(self, message: str, *, status: int | None = None, path: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.path = path


class ApiConnectionError(ApiError):
    """接続できない(タイムアウト・名前解決・TLS等)."""


class ApiAuthError(ApiError):
    """認証・認可エラー(401/403)."""


class FortiRestClient:
    """Bearerトークン認証のREST APIクライアント(製品非依存)."""

    def __init__(
        self,
        host: str,
        api_key: str,
        *,
        port: int = 443,
        verify: bool = False,
        timeout: float = 10.0,
        retries: int = 2,
    ) -> None:
        self.host = host
        self.base_url = f"https://{host}" if port == 443 else f"https://{host}:{port}"
        self.timeout = timeout
        self.retries = retries
        self._session = niquests.Session()
        self._session.headers.update({"Authorization": f"Bearer {api_key}", "Accept": "application/json"})
        self._session.verify = verify
        if not verify:
            # 自己署名証明書の機器が大半のため、警告を毎リクエスト表示しない
            import urllib3

            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def bind_source(self, ip: str) -> None:
        """送信元IPを固定する(複数のNICがあるPCで、使うNICを指定する)."""
        self._session.mount("https://", niquests.adapters.HTTPAdapter(source_address=(ip, 0)))

    def close(self) -> None:
        self._session.close()

    def __enter__(self) -> FortiRestClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # 公開API
    # ------------------------------------------------------------------
    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """GETしてJSONを返す. 接続エラーは retries 回まで再試行する."""
        return self._json(self.request("GET", path, params=params, retry=True), path)

    def put(self, path: str, body: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
        """PUT(JSON)してJSONを返す. 設定変更のため再試行はしない."""
        return self._json(self.request("PUT", path, params=params, json=body), path)

    def post(self, path: str, body: dict[str, Any] | None = None,
             params: dict[str, Any] | None = None) -> dict[str, Any]:
        """POST(JSON)してJSONを返す. 再試行はしない."""
        return self._json(self.request("POST", path, params=params, json=body), path)

    def get_raw(self, path: str, params: dict[str, Any] | None = None, *, method: str = "GET",
                json: dict[str, Any] | None = None) -> bytes:
        """JSON以外(コンフィグファイル等)を取得する."""
        resp = self.request(method, path, params=params, json=json, retry=method == "GET", log_body=False)
        return resp.content or b""

    # ------------------------------------------------------------------
    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        retry: bool = False,
        log_body: bool = True,
    ) -> niquests.Response:
        """HTTPリクエストを送り、HTTPエラー(4xx/5xx)を例外に変換して応答を返す."""
        url = f"{self.base_url}{path}"
        attempts = self.retries + 1 if retry else 1
        for attempt in range(1, attempts + 1):
            started = time.perf_counter()
            logger.debug("%s %s params=%s body=%s (attempt %d)", method, path, params, json, attempt)
            try:
                resp = self._session.request(method, url, params=params, json=json, timeout=self.timeout)
            except niquests.exceptions.RequestException as exc:
                logger.debug("%s %s 接続失敗: %r", method, path, exc)
                if attempt < attempts:
                    time.sleep(min(2.0, 0.5 * attempt))
                    continue
                raise ApiConnectionError(f"{self.base_url} に接続できません: {exc}", path=path) from exc

            elapsed = (time.perf_counter() - started) * 1000
            if log_body:
                body = resp.text or ""
                shown = body if len(body) <= _BODY_LOG_LIMIT else body[:_BODY_LOG_LIMIT] + "...(truncated)"
            else:
                shown = f"({len(resp.content or b'')} bytes)"
            logger.debug("%s %s -> HTTP %s (%.0fms) body=%s", method, path, resp.status_code, elapsed, shown)
            self._raise_for_status(resp, path)
            return resp
        raise AssertionError("unreachable")

    @staticmethod
    def _raise_for_status(resp: niquests.Response, path: str) -> None:
        status = resp.status_code or 0
        if status in (401, 403):
            raise ApiAuthError(
                f"認証/権限エラー(HTTP {status}): APIキー、trusthost、またはAPI管理者の権限を確認してください",
                status=status, path=path,
            )
        if status >= 400:
            detail = ""
            try:
                data = resp.json()
            except ValueError:
                data = None
            if isinstance(data, dict):
                detail = " ".join(f"{k}={data[k]}" for k in ("error", "cli_error", "status") if k in data)
            raise ApiError(f"HTTP {status} {path} {detail}".rstrip(), status=status, path=path)

    @staticmethod
    def _json(resp: niquests.Response, path: str) -> dict[str, Any]:
        try:
            data = resp.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ApiError(f"JSON以外の応答を受信しました: {path}", status=resp.status_code, path=path)
        return data
