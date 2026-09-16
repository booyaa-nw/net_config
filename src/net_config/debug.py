"""実機トラブルシュート用のデバッグロギングヘルパー(ベンダー非依存)。

`net_config.ftnt.fgt.cli`は、paramiko transportが接続クローズ時に出す
無害な"Socket exception"ログのノイズを抑えるため、`paramiko`ロガーを
既定でCRITICALに固定している(該当モジュールのdocstring参照)。

一方で、実機のみで再現しコード上の推測だけでは原因特定が難しい問題
(例: Secondary(HA)ログインが手動では成功するのに自動化コードでは
`send_interactive()`がタイムアウトする、等)の調査には、scrapliの
channel/driver/transportが実際に何を送受信し、どのプロンプト正規表現に
マッチ(または不一致)したかを記録したログが必要になる。

`enable_debug_logging()`は、scrapli組み込みの`scrapli.logging.enable_basic_logging()`
を使ってこれを有効化するだけの薄いラッパー。加えて、デバッグ時は
paramiko自体のログ抑制(CRITICAL固定)もこの関数内で緩め、SSHレベルの
やり取りも合わせてログに残るようにする。

## `--debug-log`使用時に"Socket exception"が画面に出てしまう不具合と対策(2026-09-16)

実機での`--debug-log`指定時のテストで、`config_backup`実行中(Primary処理完了〜
Secondary処理開始の間)に

    Socket exception: ソケット以外のものに対して操作を実行しようとしました。(10038)

が標準エラーへ出力され、Richの進捗テーブル(Live表示)が再描画されて画面が
乱れる不具合が発生した。結果自体(Login/Backup/TAC)はすべて`OK`で実害は
無かったが、原因を調査した。

`scrapli.logging.enable_basic_logging()`は、**`scrapli`ロガーにのみ**
`FileHandler`を追加し`propagate = False`にする(scrapli本体の実装)。一方
本関数は、デバッグ時にSSHレベルのやり取りも見えるようにするため
`paramiko`ロガーのレベルを引き上げるだけで、`paramiko`ロガー自体には
専用のハンドラを何も設定していなかった。そのため、レベルを引き上げた
結果として出力されるようになった`paramiko`側のログ(接続クローズ処理中の
無害な"Socket exception"を含む)は、`paramiko`ロガーにハンドラが無いために
ルートロガーまで伝播し、Pythonの`logging.lastResort`ハンドラ(WARNING以上を
標準エラーへ出力する既定動作)によって画面に出てしまっていた
(`--debug-log`未指定時は`net_config.ftnt.fgt.cli`が`paramiko`ロガーを
CRITICALに固定しているため、この経路自体が発生せず問題にならない)。

**対策**: 本関数内で、`paramiko`ロガーにも同じデバッグログファイルへの
`FileHandler`を明示的に追加し、`propagate = False`にする。これにより
paramikoのSSHレベルのログ(接続クローズ時の"Socket exception"を含む)も
scrapliのログと同じファイルに記録されるようになり、標準エラー(画面)には
一切出力されなくなる。`--debug-log`で見たかった「SSHレベルのやり取り」が
むしろファイルに残るようになった分、副次的な改善でもある。

## 実機確認で判明した副次的な文字化け問題の修正(2026-09-16)

上記対策を実機(Windows/日本語ロケール)で確認いただいたところ、標準エラーへの
漏えいは解消され、画面は正常な表示のままだったが、デバッグログファイルに
書き込まれた"Socket exception"のメッセージ本文(Windowsのソケットエラー文言、
日本語ローカライズされたOS由来の文字列)が文字化けしていることが判明した。

原因は、`logging.FileHandler(path, mode='a')`が`encoding`引数省略時に
**OSのデフォルトエンコーディングを使う**ため、日本語Windows環境では
`cp932`(Shift-JIS系)でファイルへ書き込まれていたこと。ログファイル自体は
UTF-8として読まれる前提(本ツールの他の出力・scrapli組み込みの
`ScrapliFileHandler`も含め、通常はASCII範囲に収まるため気付きにくいが)
だったため、非ASCII文字を含むメッセージ(今回のケースでは日本語の
ソケットエラー文言)だけが文字化けして見えていた。

**対策**: `FileHandler`生成時に`encoding='utf-8'`を明示指定する。
"""
from __future__ import annotations

import logging


def enable_debug_logging(path: str, level: str = 'debug') -> None:
    """scrapliのchannel/driver/transportログをファイルへ出力する(調査用)。

    Args:
        path: ログの出力先ファイルパス。
        level: ログレベル(既定'debug')。`scrapli.logging.enable_basic_logging()`の
            `level`引数にそのまま渡す。

    通常運用では呼び出し不要。`config_backup fortigate ... --debug-log <path>`から
    利用する想定。

    `paramiko`ロガーのログも同じ`path`へ書き出し、標準エラーへ漏れないようにする
    (モジュールdocstring「`--debug-log`使用時に"Socket exception"が画面に出てしまう
    不具合と対策」参照)。
    """
    from scrapli.logging import enable_basic_logging

    enable_basic_logging(file=path, level=level, caller_info=True)

    # 通常は"Socket exception"ノイズ抑制のためparamikoロガーをCRITICALに固定して
    # いるが(`net_config.ftnt.fgt.cli`参照)、デバッグ時はSSHレベルのやり取りも
    # 見たいため、指定レベルまで引き上げる。
    numeric_level = getattr(logging, level.upper(), logging.DEBUG)
    paramiko_logger = logging.getLogger('paramiko')
    paramiko_logger.setLevel(numeric_level)

    # scrapliの`enable_basic_logging()`は`scrapli`ロガーにしかハンドラを
    # 付与しないため、`paramiko`ロガーは自前でファイルへ振り向ける。
    # 何もしないと、レベルを引き上げた分のログ(接続クローズ時の無害な
    # "Socket exception"含む)がルートロガーまで伝播し、
    # `logging.lastResort`経由で標準エラー(画面)に出てRich表示が乱れる。
    for handler in list(paramiko_logger.handlers):
        if getattr(handler, '_net_config_debug_handler', False):
            paramiko_logger.removeHandler(handler)

    file_handler = logging.FileHandler(path, mode='a', encoding='utf-8')
    file_handler.setFormatter(
        logging.Formatter('%(asctime)s | paramiko | %(levelname)-8s | %(name)s | %(message)s')
    )
    file_handler._net_config_debug_handler = True  # 上の重複除去用の目印
    paramiko_logger.addHandler(file_handler)
    paramiko_logger.propagate = False
