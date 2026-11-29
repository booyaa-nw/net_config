"""FortiOS(FortiGate) REST API 操作.

製品非依存の HTTP 部分は `net_config.ftnt.rest.FortiRestClient` に任せ、
ここには FortiOS 固有のエンドポイントだけを置く。

実機確認状況(FortiOS 7.6.8):
- 確認済み: system_status / interface_names / zone_names / policies / route_lookup / policy_lookup
- 確認済み(2026-11-28): interfaces / set_allowaccess / sdwan / admin_sport / backup_config /
  system_time / log_settings / log_device_status / traffic_logs(memory)
  (backup は 7.6.8 では GET が HTTP 405 になり、POST で取得できる)
- 未確認: restore_config (FOSバージョンによってパラメータが異なる可能性があるため、実機で要確認)
"""

from __future__ import annotations

import base64
import logging
import time
from typing import Any

from net_config.ftnt.rest import ApiAuthError, ApiConnectionError, ApiError, FortiRestClient

__all__ = [
    "ApiAuthError",
    "ApiConnectionError",
    "ApiError",
    "FortiGateApi",
    "FortiRestClient",
]

logger = logging.getLogger(__name__)

INTERFACE_FIELDS = "name|ip|vlanid|role|allowaccess|vdom|type|interface|status"


class FortiGateApi:
    """FortiOS(FortiGate)固有のAPI呼び出し."""

    def __init__(self, client: FortiRestClient, *, vdom: str | None = None) -> None:
        self.client = client
        self.vdom = vdom

    def _params(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        p = dict(params or {})
        if self.vdom:
            p["vdom"] = self.vdom
        return p

    # ------------------------------------------------------------------
    # 参照系
    # ------------------------------------------------------------------
    def system_status(self) -> dict[str, Any]:
        """`/monitor/system/status`. 戻り値はトップレベル(version/serial等を含む)."""
        return self.client.get("/api/v2/monitor/system/status", self._params())

    def interface_names(self) -> set[str]:
        data = self.client.get("/api/v2/cmdb/system/interface", self._params({"format": "name"}))
        return {i["name"] for i in data.get("results", []) if "name" in i}

    def interfaces(self) -> dict[str, dict[str, Any]]:
        """IF名 -> {ip, vlanid, role, allowaccess, vdom, type, interface, status}."""
        data = self.client.get("/api/v2/cmdb/system/interface", self._params({"format": INTERFACE_FIELDS}))
        return {i["name"]: i for i in data.get("results", []) if "name" in i}

    def zone_names(self) -> set[str]:
        try:
            data = self.client.get("/api/v2/cmdb/system/zone", self._params({"format": "name"}))
        except ApiError as exc:
            logger.debug("zone一覧の取得に失敗(無視): %s", exc)
            return set()
        return {i["name"] for i in data.get("results", []) if "name" in i}

    def sdwan(self) -> dict[str, Any]:
        """`/cmdb/system/sdwan` の results(status / zone / members ...)."""
        data = self.client.get("/api/v2/cmdb/system/sdwan", self._params())
        res = data.get("results", {})
        return res if isinstance(res, dict) else {}

    def sdwan_members(self) -> dict[str, str]:
        """SD-WANメンバーIF名 -> 所属ゾーン名."""
        res = self.sdwan()
        return {
            str(m.get("interface")): str(m.get("zone", ""))
            for m in res.get("members", []) or []
            if m.get("interface")
        }

    def sdwan_zones(self) -> set[str]:
        return {str(z.get("name")) for z in self.sdwan().get("zone", []) or [] if z.get("name")}

    def admin_sport(self) -> int:
        """管理画面のHTTPSポート(`config system global` の admin-sport)."""
        data = self.client.get("/api/v2/cmdb/system/global", {"format": "admin-sport"})
        res = data.get("results", {}) or {}
        return int(res.get("admin-sport", 443) or 443)

    def system_time(self) -> int:
        """FortiGateの現在時刻(UNIX秒)."""
        data = self.client.get("/api/v2/monitor/system/time")
        return int((data.get("results") or {})["time"])

    def log_settings(self) -> dict[str, Any]:
        """`config log setting`(暗黙のdenyや local-in のログ有無など)."""
        return self.client.get("/api/v2/cmdb/log/setting", self._params()).get("results", {}) or {}

    def log_device_status(self, device: str = "memory") -> str:
        """ログ保存先(memory / disk / fortianalyzer)の status(enable / disable)."""
        data = self.client.get(f"/api/v2/cmdb/log.{device}/setting", self._params())
        return str((data.get("results") or {}).get("status", ""))

    def sessions(self, filters: list[str], *, count: int = 1000) -> list[dict[str, Any]]:
        """現在のファイアウォールセッションの明細(`/monitor/firewall/sessions`).

        filters は `srcaddr==192.0.2.1` の形式で、条件ごとに `filter` パラメータを並べる(AND)。
        カンマで1本につないだ形式は HTTP 400 になる(7.6.8)。項目名は `?action=schema` の定義に従う
        (srcaddr / dstaddr / srcport / dstport / protocol / policyid など)。count は必須(20〜1000)。

        注意: 7.6.8 で書式が受け付けられることは確認したが、通過中の通信が無い状態だったため、
        明細の項目は未確認。
        """
        params = self._params({"ip_version": "ipv4", "count": count, "summary": "true", "filter": list(filters)})
        data = self.client.get("/api/v2/monitor/firewall/sessions", params)
        results = data.get("results") or {}
        details = results.get("details") if isinstance(results, dict) else results
        return list(details or [])

    def traffic_logs(
        self,
        filters: list[str],
        *,
        device: str = "memory",
        page_size: int = 500,
        max_rows: int = 5000,
        poll_interval: float = 0.5,
        max_polls: int = 40,
    ) -> list[dict[str, Any]]:
        """トラフィックログを取得する(新しい順). filters は `srcip==192.0.2.1` の形式で、複数はAND.

        ログAPIは非同期で、最初の応答は一部の結果しか含まないことがある。
        応答の `session_id` を指定して、`completed` が100になるか、1ページが埋まるまで問い合わせ直す
        (1ページが埋まって続きがある場合、`completed` は100にならない)。
        7.6.8 の memory ログでは、`traffic/forward` のパスでも forward / local の両方が返るため、
        種別は各ログの `subtype` / `policytype` で判定する。
        """
        path = f"/api/v2/log/{device}/traffic/forward"
        out: list[dict[str, Any]] = []
        start = 0
        while start < max_rows:
            params: dict[str, Any] = self._params({"rows": page_size, "start": start, "filter": list(filters)})
            data = self.client.get(path, params)
            polls = 0
            while int(data.get("completed", 100) or 0) < 100 and len(data.get("results") or []) < page_size:
                polls += 1
                if polls > max_polls:
                    logger.warning("ログの検索が完了しないため、途中の結果を使います(completed=%s)", data.get("completed"))
                    break
                time.sleep(poll_interval)
                if data.get("session_id") is not None:
                    params["session_id"] = data["session_id"]
                data = self.client.get(path, params)
            rows = data.get("results") or []
            out.extend(rows)
            if len(rows) < page_size:
                break
            start += len(rows)
        return out

    def policies(self) -> dict[int, dict[str, Any]]:
        """policyid -> {name, action, status, ...}."""
        data = self.client.get(
            "/api/v2/cmdb/firewall/policy",
            self._params({"format": "policyid|name|action|status|service|logtraffic"}),
        )
        return {int(p["policyid"]): p for p in data.get("results", []) if "policyid" in p}

    def route_lookup(self, destination: str) -> dict[str, Any]:
        """`/monitor/router/lookup`. 戻り値は results 部."""
        data = self.client.get("/api/v2/monitor/router/lookup", self._params({"destination": destination}))
        return data.get("results", {}) or {}

    def policy_lookup(
        self,
        *,
        srcintf: str,
        sourceip: str,
        dest: str,
        protocol: str,
        destport: int | None = None,
        icmptype: int | None = None,
        icmpcode: int | None = None,
    ) -> dict[str, Any]:
        """`/monitor/firewall/policy-lookup`. 戻り値は results 部.

        成功例: {"match": true, "policy_id": 199, "success": true}
        経路なし: {"error_code": "error_unknown_source_route", "success": false}
        """
        params: dict[str, Any] = {
            "srcintf": srcintf,
            "sourceip": sourceip,
            "dest": dest,
            "protocol": protocol,
        }
        if destport is not None:
            params["destport"] = destport
        if icmptype is not None:
            params["icmptype"] = icmptype
        if icmpcode is not None:
            params["icmpcode"] = icmpcode
        data = self.client.get("/api/v2/monitor/firewall/policy-lookup", self._params(params))
        return data.get("results", {}) or {}

    # ------------------------------------------------------------------
    # 変更系(read-write権限のAPI管理者が必要)
    # ------------------------------------------------------------------
    def set_allowaccess(self, name: str, allowaccess: str) -> None:
        """IFの allowaccess を置き換える(空白区切りの文字列。例: "ping https ssh")."""
        self.client.put(
            f"/api/v2/cmdb/system/interface/{name}",
            {"allowaccess": allowaccess},
            self._params(),
        )

    def set_log_settings(self, values: dict[str, str]) -> None:
        """`config log setting` の指定した項目だけを変更する(例: {"fwpolicy-implicit-log": "enable"})."""
        self.client.put("/api/v2/cmdb/log/setting", dict(values), self._params())

    def set_policy_logtraffic(self, policy_id: int, logtraffic: str) -> None:
        """ファイアウォールポリシーの logtraffic(all / utm / disable)を変更する."""
        self.client.put(f"/api/v2/cmdb/firewall/policy/{int(policy_id)}", {"logtraffic": logtraffic},
                        self._params())

    def backup_config(self, scope: str = "global") -> bytes:
        """コンフィグ全体を取得する.

        FOS 7.4以前は GET、7.6以降は POST が必要な場合があるため、GETが拒否されたらPOSTで再試行する。
        """
        path = "/api/v2/monitor/system/config/backup"
        try:
            data = self.client.get_raw(path, {"scope": scope})
        except ApiAuthError:
            raise
        except ApiError as exc:
            logger.debug("GETでのバックアップに失敗したためPOSTで再試行します: %s", exc)
            data = self.client.get_raw(path, method="POST", json={"destination": "file", "scope": scope})
        if not data.lstrip().startswith(b"#config-version="):
            head = data[:200].decode("utf-8", "replace")
            raise ApiError(f"コンフィグとして認識できない応答を受信しました: {head!r}", path=path)
        return data

    def restore_config(self, config: bytes, scope: str = "global") -> dict[str, Any]:
        """コンフィグをリストアする. **FortiGateは再起動する.**"""
        return self.client.post(
            "/api/v2/monitor/system/config/restore",
            {
                "source": "upload",
                "scope": scope,
                "file_content": base64.b64encode(config).decode("ascii"),
            },
        )
