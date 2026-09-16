"""`execute tac report`(TACサポート向け診断レポート)の取得。

ユーザーへのヒアリング(2026-09-16)により、`execute tac report`は次の特性を
持つことが判明した:

- moreページャの対象外の例外コマンドであり、`--More--`は出ない。
  (`config system console` / `set output standard`等によるページャ回避は不要)
- 末尾へ`|`(`grep`等)を付与するとエラーになる。`get`/`show`系コマンドとは
  異なり、パイプに対応していない。
- 出力が数千行に及ぶことがあり、生成自体に数分かかることがある。

そのため、`FgtCli.execute_command_no_page()`(`| grep .*`を付与する、get/show用)
ではなく、生コマンドをそのまま送信する`FgtCli.execute_command()`を使う。また、
生成に数分かかる場合があるため、他コマンド(既定30〜60秒)よりも長いデフォルト
タイムアウトを設定する。

## 実機で判明した「早すぎる完了判定」バグと対策(2026-09-16)

実機での初回テストで、`execute tac report`のコマンド送信からわずか約300ms後に
次のコマンド(Secondaryログイン)が送信されてしまい、Secondaryログインが
タイムアウトする不具合が発生した。`--debug-log`で取得したログを解析した結果、
以下が判明した:

- scrapliの`send_command()`は、内部で`comms_prompt_pattern`
  (`net_config.ftnt.fgt.cli.FGT_PROMPT_PATTERN`、`r"[\\r\\n]?[\\w\\-\\.]+\\s*(?:\\([\\w\\-\\.]+\\))?\\s*#\\s*$"`)
  を`re.M`(複数行モード)でコンパイルし、読み取ったバッファ全体に対して
  `re.search()`する(scrapliの`Channel._read_until_prompt()`)。つまり、
  バッファ中の**どの行の末尾であってもこのパターンにマッチしたら「コマンド完了」と
  みなしてしまう**。
- 実機ログを解析したところ、`execute tac report`の出力(ファイル記述子/
  セマフォ一覧のダンプ)中に、たまたま`sem.MDBr97w1\\`}}S2#`のような、
  **ランダムなセマフォファイル名が`#`で終わる行**が含まれていた。このファイル名は
  `FGT_PROMPT_PATTERN`の`[\\w\\-\\.]+\\s*#\\s*$`部分に(ホスト名部分の制約が緩いため)
  偶然マッチしてしまい、レポート生成がまだ全体の1%も終わっていない時点で
  「コマンド完了」と誤判定された。
- この結果、`execute_command()`は生成途中のレポートの冒頭部分だけを返して
  しまい、その直後に送信したSecondaryログインコマンドが、まだ大量の出力を
  し続けている実機側のセッションに割り込む形になり、パスワードプロンプトを
  検出できずタイムアウトした(実際にログインは実機では成功する、という
  症状と一致)。

**対策**: `execute tac report`実行中だけ、`comms_prompt_pattern`を、
呼び出し時点で判明している**実際のホスト名(Primary/Secondaryそれぞれ)に
限定した、行頭アンカー付き**のパターンに一時的に差し替える
(`^<hostname>\\s*(?:\\(...\\))?\\s*#\\s*$`、`re.M`下で行頭からの一致を要求)。
任意の英数字ではなく既知のホスト名文字列そのものを要求し、かつ行頭(`^`)を
必須にすることで、診断レポート中のランダムな文字列が偶然一致する可能性を
実質的に排除する。コマンド完了後(成功・失敗・例外いずれの場合も)は
`finally`で元のパターンに戻す。scrapliの`GenericDriver.comms_prompt_pattern`は
公開のproperty(getter/setter)であり、`self._base_channel_args`という私用属性を
直接いじる必要はない(2026.2.20のソースで確認済み)。

このロジックはscrapliの実際の挙動を再現した上で、実機ログに実際に含まれていた
セマフォファイル名のバイト列に対して、旧パターンは誤マッチし新パターンは
マッチしないことをテストで検証している(`test_fgt_cli.py`の
`test_tac_report_prompt_pattern_ignores_coincidental_hash_in_output`参照)。

## 実機で判明した「レポート内の正常な"Command fail"文言」の誤検出バグと対策(2026-09-16)

上記の対策後、実機でSecondaryログイン自体は成功するようになったが、
Primary/Secondaryともに`execute tac report`自体が失敗扱いになる不具合が
発生した(`[Error] execute tac report: matched '(?i)command fail' in output`)。

`FgtCli.execute_command()`は、出力全文に対して`ERROR_PATTERNS`
(`command fail`/`return code`/`unknown action`等)を正規表現で走査し、
1つでもマッチしたら失敗扱いにするという汎用のエラー検出ロジックを持つ
(`execute ssh`の接続エラー検出等を主目的として実装したもの)。

`execute tac report`は内部で多数の診断用サブコマンド(`get hardware nic ...`・
`show full-configuration log disk setting`等)をバッチ実行するレポートであり、
**対象ハードウェア/バージョンに存在しない項目については、サブコマンドが
`Command fail. Return code -1`のようなFortiOS標準のエラー文言を出力すること
自体が正常なレポート内容の一部**であることが実機ログで確認できた(例:
`### get hardware nic npu0_vlink1\\n\\n\\nCommand fail. Return code -1`)。
これは`execute tac report`コマンド自体の失敗ではなく、レポートが律儀に
「このサブコマンドは失敗しました」という結果まで記録しているだけであり、
汎用のエラーキーワード検出をレポート全文に適用すると、ほぼ必ず(バッチ
実行されるサブコマンドの数だけ)誤検出する。

**対策**: `FgtCli.execute_command()`に`detect_errors: bool = True`引数を
追加し、`TacReport.get()`からは`detect_errors=False`を指定して、この
汎用エラーキーワード検出を無効化する。`execute tac report`コマンド自体が
本当に受け付けられなかった場合(接続断・タイムアウト等)は、`send_command()`
自体の例外や、後述のプロンプトパターン差し替えによる完了待ちが機能しない
ことで別途検知される想定。他の`execute_command()`呼び出し元
(`execute_ssh`・`login_secondary`・`config_global`等、いずれも
`_detect_error()`を直接使うか`execute_command()`を既定の`detect_errors=True`で
呼ぶもの)には影響しない。
"""
from __future__ import annotations

import re
from typing import Optional

# 生成に数分かかることがあるため、他コマンドより長いデフォルトタイムアウトを設定する。
# 実機での実測時間が判明したら`--tac-timeout`で調整可能。
DEFAULT_TIMEOUT = 600.0


class TacReport:
    def __init__(self, cli):
        self.cli = cli

    def get(self, expected_hostname: str, timeout: Optional[float] = None) -> dict:
        """`execute tac report`を実行し、出力全文を取得する。

        Args:
            expected_hostname: 現在のCLIセッションが実際に表示するはずのホスト名
                (Primaryセッションなら`fgt_info.hostname`、Secondaryへの多段SSH中
                なら`fgt_info.secondary_hostname`)。完了判定用の一時的な
                `comms_prompt_pattern`を組み立てるために必須(モジュールdocstring
                「実機で判明した『早すぎる完了判定』バグと対策」参照)。
            timeout: コマンドタイムアウト(秒)。未指定時は`DEFAULT_TIMEOUT`(600秒)を使う
                (`FgtCli`の通常コマンド用タイムアウトとは独立に指定できるようにするため、
                `self.cli.timeout`にはフォールバックしない)。

        内部で`FgtCli.execute_command(..., detect_errors=False)`を使う。レポート内に
        含まれる個々の診断サブコマンドの"Command fail"等の文言を、レポート全体の
        失敗として誤検出しないための措置(モジュールdocstring「実機で判明した
        『レポート内の正常な"Command fail"文言』の誤検出バグと対策」参照)。
        """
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


def _tac_report_prompt_pattern(hostname: str) -> str:
    """`execute tac report`実行中だけ使う、行頭アンカー付きの厳格なプロンプトパターン。

    通常の`FGT_PROMPT_PATTERN`(`net_config.ftnt.fgt.cli`)と異なり、
    (1) 任意の単語文字ではなく既知のホスト名そのものを要求し、
    (2) 行頭(`^`、`re.M`下で行の先頭)から始まることを要求する。
    診断レポート中の偶然の文字列一致を避けるための意図的な厳格化(モジュール
    docstring参照)。
    """
    return rf"^{re.escape(hostname)}\s*(?:\([\w\-\.]+\))?\s*#\s*$"
