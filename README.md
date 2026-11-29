# net_config

NW機器操作ライブラリ（CLI/API）。`config_backup`・`config_parser`等、複数のツールから利用される
「機種ごとの専門的な操作ロジック」を集約する、`common`よりも一段専門的な共有ライブラリ。

`common`が「特定ベンダー・特定ツールに依存しない汎用ユーティリティ」であるのに対し、
`net_config`は「特定ベンダー・特定機種のCLI/API操作」を集約する場所として位置づける
（`architecture/plugin-architecture-consideration.md`が言及していた、
`common`と個別ツールの間の「ベンダー/ファミリー単位の中間的な共有ライブラリ」の実例）。

## 名前空間の考え方

```
net_config.<vendor>.<device_family>.<interface_type>.<module>
```

例:
```
net_config.ftnt.fgt.cli      # FortiGateへのCLI操作(scrapliベース)
net_config.ftnt.fgt.api      # FortiGateへのAPI操作(将来実装)
net_config.ftnt.msw.cli      # FortiLink管理スイッチへのCLI操作(将来実装、FGT CLI経由の多段SSH)
net_config.alaxala.ax3k.cli  # Alaxala AX3660S等へのCLI操作(2026-09-23実装)
```

現時点(2026-09-15開始のconfig_backupチャット)では `net_config.ftnt.fgt.cli` のみ実装。
`fgt.api` / `msw.*` / 他ベンダーは将来のチャットで着手する。

## 設計方針

* 旧実装（`D:\opt\work\phy\booyaa\src\booyaa\ftnt\fg\cli` / `fgt\cli`）の設計思想を踏襲:
  * 全メソッドが `{'code': int, 'msg': str, 'output': str}` 形式(`let`)を返す。
  * コマンドを`get`/`show`/`execute`という名前空間オブジェクトに分類し、
    FortiOS CLIの動詞に対応させる(例: `cli.get.system_status.get()`)。
* SSHライブラリは`scrapli`（`GenericDriver`）を使用。理由・比較検討は
  Claude Projectの`architecture/config-backup-design.md`を参照。
  * `scrapli_community`のFortinetドライバは、`more`ページャ回避のためにコンフィグ変更
    (`set output standard`)を内部で行う実装のため、あえて使用していない。
  * 代わりに、`get`/`show`系コマンドの末尾に `| grep .*` を自動付与する方式で
    ページャを回避する(コンフィグは一切変更しない)。
  * transportは既定で`paramiko`を使用する。scrapliの`system`transport(既定)は
    内部でUnixのpty(ptyprocess)を使うため**Windowsでは使用不可**
    (`ScrapliUnsupportedPlatform`)。開発機がWindows(dev-pc)であるため、
    クロスプラットフォームな`paramiko`を明示的に指定している。
* 多段SSH(Secondary/FortiLink管理スイッチへのアクセス)は、scrapliのトランスポート層の
  プロキシ機能(ProxyJump相当)ではなく、**FortiGate CLIセッション内から`execute ssh`/
  `execute ha manage`コマンドを送り、同一チャネル上でネストしたログインプロンプトを
  `send_interactive()`で待ち受ける**、というアプリケーションレベルの多段化。
  旧実装(`paramiko_expect`の`interact.expect()`)と考え方は同じ。

## モジュール構成

```
src/net_config/ftnt/fgt/
├── model/
│   └── fgt_info.py       # FgtInfo dataclass(旧実装から移植)
└── cli/
    ├── __init__.py        # FgtCli: login/logout/execute_command/execute_ssh等
    ├── get/
    │   ├── __init__.py    # Getネームスペース
    │   ├── system_status.py       # `get system status`のパース
    │   └── system_ha_status.py    # `get system ha status`のパース
    └── show/
        └── __init__.py    # Showネームスペース: フルコンフィグ取得(`| grep .*`)
```

### REST API(`net_config.ftnt.rest` / `net_config.ftnt.fgt.api`、2026-11-27追加)

`tools/policy_check` で実装・実機確認(FortiOS 7.6.8)した API クライアントを移設したもの。
HTTP は `niquests`(requests は使わない方針)。

```
src/net_config/ftnt/
├── rest.py                # FortiRestClient(Bearerトークン+JSON、製品非依存) / ApiError系の例外
└── fgt/api/__init__.py    # FortiGateApi(FortiOS固有のエンドポイント)
```

```python
from net_config.ftnt.fgt.api import FortiGateApi, FortiRestClient

with FortiRestClient("192.0.2.1", api_key, timeout=10) as client:
    api = FortiGateApi(client, vdom="root")
    print(api.system_status()["version"])
```

| メソッド | API | 実機確認 |
|---|---|---|
| `system_status` / `interface_names` / `zone_names` / `policies` / `route_lookup` / `policy_lookup` | monitor/cmdb GET | 済(7.6.8) |
| `interfaces` / `sdwan` / `sdwan_members` / `sdwan_zones` / `admin_sport` | cmdb GET | 済(7.6.8) |
| `set_allowaccess`(read-write権限) | cmdb/system/interface PUT | 済(7.6.8) |
| `set_log_settings` / `set_policy_logtraffic`(read-write権限) | cmdb/log/setting、cmdb/firewall/policy PUT | 未確認(値の選択肢はスキーマで確認) |
| `sessions` | monitor/firewall/sessions GET。絞り込みは `filter=srcaddr==…` を条件ごとに並べる | 済(7.6.8) |
| `system_time` / `log_settings` / `log_device_status` | monitor/system/time、cmdb/log GET | 済(7.6.8) |
| `traffic_logs` | log/{memory}/traffic/forward GET。非同期のため `session_id` で `completed=100` かページが埋まるまで再取得 | 済(7.6.8 memory) |
| `backup_config` | monitor/system/config/backup(GET、拒否されたらPOST) | 済(7.6.8ではGETが405、POSTで取得) |
| `restore_config`(**FGが再起動する**) | monitor/system/config/restore POST | 未 |

* `--debug-log` 等で `net_config` ロガーを DEBUG にすると、リクエスト(メソッド・パス・パラメータ)と
  応答(ステータス・処理時間・本文の先頭2000文字)が記録される。APIキーはログに出さない。

### Alaxala AX3000(`net_config.alaxala.ax3k`、2026-09-23追加)

```
src/net_config/alaxala/ax3k/
├── model/ax_info.py      # AxInfo dataclass
└── cli/
    ├── __init__.py        # AxCli: login(pager無効化+enable)/logout/execute_command/send_interactive
    ├── show/
    │   ├── version.py         # `show version`のパース(model/version)
    │   ├── configuration.py   # `show configuration`(hostname抽出)
    │   └── tech_support.py    # `show tech-support`(管理者モードパスワード再入力・3回失敗でn)
    └── backup/
        └── ftp.py             # `backup ftp <addr> <file> [no-software]`
```

* ページャはFortiOS系の`| grep .*`ではなく、ログイン直後の`set terminal pager disable`で無効化する。
* ログイン後は装置名限定・行頭アンカー付きのプロンプトパターンに差し替え、
  `show tech-support`(数MB)内の`#`で終わる行等による早すぎる完了判定を防ぐ。

## 未実装・今後の課題

* `net_config.ftnt.fgt.api` の未確認メソッドの実機確認、FAZ（JSON-RPC）/ FSW の API 対応
* `net_config.ftnt.msw.*`（FortiLink管理スイッチ操作。FGT CLI経由の多段SSHで
  `MswCli(FgtCli)`相当を実装予定、旧実装`booyaa.ftnt.msw.cli`を参照）
* 他ベンダー(`cisco`等)の`cli`/`api`、Alaxala AX2000等の他ファミリー
* ヘッドレスブラウザ経由でのバックアップ取得（API代替、将来構想）
