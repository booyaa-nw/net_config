"""`diagnose debug report`(Managed Switch側のTAC report相当)の取得。

MSWへはFortiGate CLIセッション内からの多段SSH(`FgtCli.execute_ssh()`)経由で
アクセスしているため、実体としては同じscrapli接続(`MswCli.conn`、
`FgtCli.conn`のエイリアス)上でコマンドを送っており、FGT側で発生した
「早すぎる完了判定」問題(`net_config.ftnt.fgt.cli.execute.tac_report`の
docstring参照)がMSW側でも同様に起こり得ると考え、同じ対策
(`comms_prompt_pattern`をホスト名限定・行頭アンカー付きパターンに一時的に
差し替える)を最初から講じてある。

## FortiSwitchOSでは`execute tac report`ではなく`diagnose debug report`(2026-09-22、実機で判明・修正)

初回実装は、FGT側の`execute tac report`をMSW向けにもそのまま流用していたが、
ユーザーの実機テストにより、**FortiSwitchOSには`execute tac report`という
コマンド自体が存在せず、TAC report相当は`diagnose debug report`コマンドである**
ことが判明した。`execute tac report`はエラーとして検出されないまま何らかの
出力を返し(`detect_errors=False`の設定と相まって)"success"として保存されて
しまっていたが、その内容は本来のTAC reportとしては無効だった。

## 実機出力サンプルの確認結果(2026-09-22、ユーザー提供、実機`S224EPTF00000002`)

ユーザーに採取いただいた実機出力(`diagnose debug report`、8,321行・約450KB、
`### <サブコマンド名>`という見出しで多数の診断用サブコマンドの出力をバッチ実行
するレポート形式。実行開始17:35:33〜終了17:36:00の約27秒で完了)を解析し、
以下を確認した:

- 出力の最後の1行(`<hostname> # `)以外に、行末が`#`で終わる行は存在しなかった
  (FGT側の`execute tac report`で実際に発生した「レポート内のランダム文字列が
  偶然`#`で終わり、完了判定を早合点する」不具合の再現条件はこのサンプルには
  無かったが、念のためFGT側と同じホスト名限定・行頭アンカー付きの
  `comms_prompt_pattern`を引き続き使う)。
- `--More--`等のページャ表示は出現しなかった。
- `Command fail. Return code -61`/`Command fail. Return code 5`(×2)という、
  FGT側の`execute tac report`と同種の「バッチ実行される個々のサブコマンドが
  対象ハードウェア/バージョンに存在しない項目でエラー文言を返すこと自体が
  正常なレポート内容の一部」というケースが3件含まれていた。FGT側と同じ理由で
  `detect_errors=False`を維持する。
- `(y/n)`等の確認プロンプトは無く、コマンド送信から完了まで一括で出力される
  (対話的な追加入力は不要)。
- `| grep .*`によるページャ回避が必要か・使えるかは今回のサンプルからは判断
  できなかった(そもそもページャが発生していないサンプルのため)ため、
  `execute switch-controller get-conn-status`で過去に実機を壊した推測ミス
  (`architecture/config-backup-design.md`「`| grep .*`誤付与バグ」参照)を
  繰り返さないよう、既定は安全側(パイプ無しの生コマンド)とする。
"""
from __future__ import annotations

from typing import Optional

from net_config.ftnt.fgt.cli.execute.tac_report import _tac_report_prompt_pattern

# 実機での実測(約27秒)よりかなり余裕を見た既定タイムアウト。FGT側の
# `execute tac report`(数分かかることがある)と同じ600秒を踏襲しておく
# (スイッチ台数・構成規模によって実測より長くかかるケースへの備え)。
DEFAULT_TIMEOUT = 600.0


class TacReport:
    def __init__(self, cli):
        self.cli = cli

    def get(self, expected_hostname: str, timeout: Optional[float] = None) -> dict:
        """`diagnose debug report`を実行し、出力全文を取得する(MSWセッション上)。

        Args:
            expected_hostname: 現在のMSWセッションが実際に表示するはずのホスト名
                (通常は`msw_info.hostname`)。完了判定用の一時的な
                `comms_prompt_pattern`を組み立てるために必須。
            timeout: コマンドタイムアウト(秒)。未指定時は`DEFAULT_TIMEOUT`(600秒)。

        `FGT`側の`execute tac report`と同様、`detect_errors=False`でレポート内の
        "Command fail"等の正常な文言を誤検出しないようにしている(実機出力サンプルで
        確認済み、モジュールdocstring参照)。`| grep .*`によるページャ回避は付与しない
        (安全側、モジュールdocstring参照)。
        """
        if self.cli.conn is None:
            return {'code': 1, 'msg': '[Error] Not logged in to MSW', 'output': ''}

        original_pattern = self.cli.conn.comms_prompt_pattern
        self.cli.conn.comms_prompt_pattern = _tac_report_prompt_pattern(expected_hostname)
        try:
            return self.cli.execute_command(
                'diagnose debug report', timeout=timeout or DEFAULT_TIMEOUT, detect_errors=False,
            )
        finally:
            self.cli.conn.comms_prompt_pattern = original_pattern
