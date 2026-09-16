"""`net_config.debug.enable_debug_logging()`の単体テスト。

2026-09-16追加: 実機で`--debug-log`指定時にparamikoの"Socket exception"
(接続クローズ時の無害なログ)が標準エラーへ漏れ、Richのテーブル表示が
乱れる不具合が発生した。原因は、デバッグ時に`paramiko`ロガーのレベルを
引き上げているにもかかわらず、`paramiko`ロガー自体には出力先のハンドラを
設定していなかったため、ログがルートロガー(`logging.lastResort`)経由で
標準エラーに出てしまっていたこと。対策として、`paramiko`ロガーにも
scrapliログと同じファイルへの`FileHandler`を付与し`propagate = False`と
した。このテストは、その対策(ファイルへ書かれる・標準エラーへ伝播しない)
を検証する。

2026-09-16追加(その2): 上記対策を実機(日本語Windows)で確認したところ、
標準エラーへの漏えいは解消されたが、デバッグログファイルに書き込まれた
"Socket exception"の日本語メッセージ本文が文字化けしていた。原因は
`FileHandler`が`encoding`省略時にOS既定のエンコーディング(日本語Windowsでは
`cp932`)を使うため。`encoding='utf-8'`を明示指定して修正した。
"""
from __future__ import annotations

import logging

import pytest

from net_config.debug import enable_debug_logging


@pytest.fixture(autouse=True)
def _reset_paramiko_logger():
    """テスト間でロガーのハンドラ/レベル/propagateが汚染されないようにする。"""
    logger = logging.getLogger('paramiko')
    original_level = logger.level
    original_handlers = list(logger.handlers)
    original_propagate = logger.propagate
    try:
        yield
    finally:
        logger.setLevel(original_level)
        logger.propagate = original_propagate
        for h in list(logger.handlers):
            if h not in original_handlers:
                logger.removeHandler(h)
                h.close()


def test_enable_debug_logging_sets_paramiko_level(tmp_path):
    log_path = tmp_path / 'scrapli_debug.log'

    enable_debug_logging(str(log_path), level='debug')

    assert logging.getLogger('paramiko').level == logging.DEBUG


def test_enable_debug_logging_does_not_propagate_paramiko_logs_to_root(tmp_path, capsys):
    """`paramiko`ロガーへ出したログが、標準エラー(root経由)へ漏れないこと。

    ルートロガーへ伝播していれば`logging.lastResort`によって標準エラーへ
    出力されてしまう(不具合の再現条件)。
    """
    log_path = tmp_path / 'scrapli_debug.log'
    enable_debug_logging(str(log_path), level='debug')

    paramiko_logger = logging.getLogger('paramiko')
    paramiko_logger.error(
        "Socket exception: ソケット以外のものに対"
        "して操作を実行しようとしまし"
        "た。 (10038)"
    )

    captured = capsys.readouterr()
    assert 'Socket exception' not in captured.err
    assert 'Socket exception' not in captured.out


def test_enable_debug_logging_writes_paramiko_logs_to_file(tmp_path):
    log_path = tmp_path / 'scrapli_debug.log'
    enable_debug_logging(str(log_path), level='debug')

    paramiko_logger = logging.getLogger('paramiko')
    paramiko_logger.error('Socket exception: test message (10038)')
    # FileHandlerはbuffer_log等の指定をしていないため即time flushされる
    for handler in paramiko_logger.handlers:
        handler.flush()

    content = log_path.read_text(encoding='utf-8')
    assert 'Socket exception: test message (10038)' in content


def test_enable_debug_logging_paramiko_handler_uses_utf8_encoding(tmp_path):
    """`paramiko`ロガー用`FileHandler`がOS既定エンコーディングに頼らず、
    明示的に`utf-8`で開かれていることを検証する。

    実機(日本語Windows)では、`encoding`引数を省略すると`cp932`で開かれ、
    Windowsのソケットエラーメッセージ(日本語ローカライズされた文言)が
    デバッグログファイル上で文字化けする不具合が確認された(2026-09-16)。
    """
    log_path = tmp_path / 'scrapli_debug.log'
    enable_debug_logging(str(log_path), level='debug')

    paramiko_logger = logging.getLogger('paramiko')
    our_handlers = [
        h for h in paramiko_logger.handlers if getattr(h, '_net_config_debug_handler', False)
    ]
    assert len(our_handlers) == 1
    assert our_handlers[0].stream.encoding.lower().replace('-', '') == 'utf8'


def test_enable_debug_logging_writes_non_ascii_paramiko_message_correctly(tmp_path):
    """日本語を含むメッセージが文字化けせずファイルへ書かれることを検証する
    (実機で確認された、Windowsソケットエラー文言の文字化け不具合の回帰防止)。
    """
    log_path = tmp_path / 'scrapli_debug.log'
    enable_debug_logging(str(log_path), level='debug')

    paramiko_logger = logging.getLogger('paramiko')
    message = 'Socket exception: ソケット以外のものに対して操作を実行しようとしました。 (10038)'
    paramiko_logger.error(message)
    for handler in paramiko_logger.handlers:
        handler.flush()

    content = log_path.read_text(encoding='utf-8')
    assert message in content


def test_enable_debug_logging_is_idempotent_for_paramiko_handlers(tmp_path):
    """複数回呼んでも`paramiko`ロガーに重複してハンドラが積み上がらないこと。"""
    log_path = tmp_path / 'scrapli_debug.log'

    enable_debug_logging(str(log_path), level='debug')
    enable_debug_logging(str(log_path), level='debug')

    paramiko_logger = logging.getLogger('paramiko')
    our_handlers = [
        h for h in paramiko_logger.handlers if getattr(h, '_net_config_debug_handler', False)
    ]
    assert len(our_handlers) == 1
