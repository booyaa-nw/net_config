"""`execute`カテゴリのコマンド群をまとめる名前空間オブジェクト。

FortiOS CLIの`execute ...`系コマンドに対応する。現時点では
`execute tac report`(TACサポート向け診断レポート取得)のみ実装
(2026-09-16追加)。旧実装にあった`Execute`クラス(`switch_controller_get_conn_status`等)
は今回のバックアップ用途では未使用のため移植していない
(architecture/config-backup-design.mdの「移植時の変更点」参照)。
"""
from net_config.ftnt.fgt.cli.execute.tac_report import TacReport


class Execute:
    def __init__(self, cli):
        self.cli = cli
        self.tac_report = TacReport(cli)
