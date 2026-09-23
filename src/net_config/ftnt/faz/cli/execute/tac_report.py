"""`execute tac report`(FortiAnalyzer側のTACサポート向け診断レポート)の取得。

ユーザーの指示(「tac reportは`execute tac report`です」)により、コマンド自体は
FortiGate側と同じ。実行時の特性(moreページャ対象外・パイプ非対応・完了判定が
"#"で終わる行に対する誤検出を起こしやすい・レポート内の正常な"Command fail"文言を
誤検出しやすい、等)も同じFortiOSファミリーの`execute`系コマンドである以上
共通と考えられるため、`net_config.ftnt.fgt.cli.execute.tac_report`の完了判定パターン
生成関数(`_tac_report_prompt_pattern()`)をそのままimportして再利用する
(`net_config.ftnt.msw.cli.execute.tac_report`が同じコマンドをFortiSwitch側で
再利用しているのと同じDRY構成)。
"""
from __future__ import annotations

from typing import Optional

from net_config.ftnt.fgt.cli.execute.tac_report import _tac_report_prompt_pattern

DEFAULT_TIMEOUT = 600.0


class TacReport:
    def __init__(self, cli):
        self.cli = cli

    def get(self, expected_hostname: str, timeout: Optional[float] = None) -> dict:
        if self.cli.conn is None:
            return {'code': 1, 'msg': '[Error] Not logged in', 'output': ''}
        original_pattern = self.cli.conn.comms_prompt_pattern
        self.cli.conn.comms_prompt_pattern = _tac_report_prompt_pattern(expected_hostname)
        try:
            return self.cli.execute_command(
                'execute tac report', timeout=timeout or DEFAULT_TIMEOUT, detect_errors=False,
            )
        finally:
            self.cli.conn.comms_prompt_pattern = original_pattern
