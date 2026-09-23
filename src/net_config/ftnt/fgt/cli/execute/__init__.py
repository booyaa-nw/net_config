"""`execute`カテゴリのコマンド群をまとめる名前空間オブジェクト。

FortiOS CLIの`execute ...`系コマンドに対応する。`execute tac report`
(TACサポート向け診断レポート取得、2026-09-16追加)に加え、MSW(FortiLink管理
スイッチ)バックアップ機能向けに`execute switch-controller get-conn-status`
(2026-09-22追加)を実装している。旧実装にあった`Execute`クラスの
`switch_controller_get_conn_status`は今回このモジュールで再実装した形に
あたる(architecture/config-backup-design.mdの「移植時の変更点」参照)。
"""
from net_config.ftnt.fgt.cli.execute.tac_report import TacReport
from net_config.ftnt.fgt.cli.execute.switch_controller_conn_status import SwitchControllerConnStatus


class Execute:
    def __init__(self, cli):
        self.cli = cli
        self.tac_report = TacReport(cli)
        self.switch_controller_conn_status = SwitchControllerConnStatus(cli)
