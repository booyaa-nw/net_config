"""FgtCliのコマンド実行系メソッドの単体テスト。scrapliのGenericDriverは
実機接続が必要なため、`conn`(GenericDriver相当)をモックに差し替えてテストする。
"""
from types import SimpleNamespace

import pytest

from net_config.ftnt.fgt.cli import (
    FGT_PROMPT_PATTERN,
    FGT_PROMPT_PATTERN_INTERACT,
    SSH_PASSWORD_PROMPT_PATTERN_INTERACT,
    FgtCli,
)
from net_config.ftnt.fgt.cli.execute.tac_report import DEFAULT_TIMEOUT as TAC_REPORT_DEFAULT_TIMEOUT
from net_config.ftnt.fgt.cli.execute.tac_report import _tac_report_prompt_pattern
from net_config.ftnt.fgt.model.fgt_info import FgtInfo


class FakeResponse:
    def __init__(self, result):
        self.result = result


class FakeConn:
    """scrapli GenericDriverの必要最小限を模したフェイク。"""

    def __init__(self):
        self.sent_commands = []
        self.interact_events = []
        self.next_result = 'OK'
        # 実機のGenericDriverと同様、comms_prompt_patternは可変の公開属性
        # (property)として扱う(net_config.ftnt.fgt.cli.execute.tac_report.TacReport.get()
        # が実行中だけ一時的に差し替える、2026-09-16対応)。
        self.comms_prompt_pattern = FGT_PROMPT_PATTERN
        self.comms_prompt_pattern_history = []

    def send_command(self, cmd, timeout_ops=None):
        self.sent_commands.append(cmd)
        self.comms_prompt_pattern_history.append(self.comms_prompt_pattern)
        return FakeResponse(self.next_result)

    def send_interactive(self, interact_events, timeout_ops=None, **kwargs):
        self.interact_events.append(interact_events)
        return FakeResponse(self.next_result)

    def close(self):
        pass


@pytest.fixture
def cli_with_fake_conn():
    cli = FgtCli(FgtInfo(hostname='FGT01'))
    cli.conn = FakeConn()
    return cli


def test_execute_command_not_logged_in_returns_error():
    cli = FgtCli()
    let = cli.execute_command('get system status')
    assert let['code'] == 1
    assert 'Not logged in' in let['msg']


def test_execute_command_sends_raw_cmd(cli_with_fake_conn):
    cli = cli_with_fake_conn
    let = cli.execute_command('execute ssh admin@10.0.0.1')
    assert let['code'] == 0
    assert cli.conn.sent_commands == ['execute ssh admin@10.0.0.1']


def test_execute_command_no_page_appends_grep(cli_with_fake_conn):
    cli = cli_with_fake_conn
    cli.execute_command_no_page('get system status')
    assert cli.conn.sent_commands == ['get system status | grep .*']


def test_execute_command_no_page_does_not_leak_into_raw(cli_with_fake_conn):
    """execute_command()自体はgrepサフィックスを付与しないことの確認
    (execute ssh等、末尾へのパイプ付与が意味を変えるコマンド向けの回帰防止)。"""
    cli = cli_with_fake_conn
    cli.execute_command('execute ssh admin@10.0.0.1 2222')
    assert cli.conn.sent_commands == ['execute ssh admin@10.0.0.1 2222']
    assert 'grep' not in cli.conn.sent_commands[0]


def test_execute_command_detects_error_word(cli_with_fake_conn):
    cli = cli_with_fake_conn
    cli.conn.next_result = 'Command fail. Return code -1'
    let = cli.execute_command('get bogus command')
    assert let['code'] == 1
    assert 'command fail' in let['msg'].lower()


def test_execute_command_detect_errors_false_skips_error_word_scan(cli_with_fake_conn):
    """2026-09-16追加: `execute tac report`のように、正常な出力自体に
    "Command fail. Return code -1"等のFortiOS標準エラー文言が(内部でバッチ
    実行される個々の診断サブコマンドの結果として)含まれるコマンドについては、
    `detect_errors=False`でこのエラーキーワード検出を無効化できること。"""
    cli = cli_with_fake_conn
    cli.conn.next_result = (
        '### get hardware nic npu0_vlink1\n\nCommand fail. Return code -1\n\n'
        '### get hardware nic npu0_vlink0\n\nCommand fail. Return code -1\n'
    )
    let = cli.execute_command('execute tac report', detect_errors=False)
    assert let['code'] == 0
    assert let['msg'] == ''


def test_execute_ssh_uses_send_interactive(cli_with_fake_conn):
    cli = cli_with_fake_conn
    cli.conn.next_result = 'MSW01 # '
    let = cli.execute_ssh(addr='10.255.1.1', user='admin', password='P@ssw0rd')

    assert let['code'] == 0
    assert len(cli.conn.interact_events) == 1
    events = cli.conn.interact_events[0]
    assert events[0][0] == 'execute ssh admin@10.255.1.1'
    assert events[1][0] == 'P@ssw0rd'
    assert events[1][2] is True  # パスワードは非表示(hidden)扱い
    # 2026-09-16回帰防止: interact_eventsの"expected response"は
    # `^`で始まり`$`で終わる、scrapliが実際に正規表現として扱う形式の
    # 定数(*_INTERACT)を使っていること(下記test_interact_patterns_are_anchored_*参照)。
    assert events[0][1] == SSH_PASSWORD_PROMPT_PATTERN_INTERACT
    assert events[1][1] == FGT_PROMPT_PATTERN_INTERACT


def test_execute_ssh_nondefault_port(cli_with_fake_conn):
    cli = cli_with_fake_conn
    cli.conn.next_result = 'MSW01 # '
    cli.execute_ssh(addr='10.255.1.1', user='admin', password='P@ssw0rd', port=2222)
    events = cli.conn.interact_events[0]
    assert events[0][0] == 'execute ssh admin@10.255.1.1 2222'


def test_execute_ssh_rejects_own_prompt(cli_with_fake_conn):
    """接続先のプロンプトが自分自身(FGT)のホスト名のままなら失敗扱いにする。"""
    cli = cli_with_fake_conn
    cli.conn.next_result = 'FGT01 # '  # 自分自身のプロンプトのまま
    let = cli.execute_ssh(addr='10.255.1.1', user='admin', password='P@ssw0rd')
    assert let['code'] == 1


def test_tac_report_uses_raw_command_no_pipe(cli_with_fake_conn):
    """2026-09-16追加: `execute tac report`は末尾に`|`(grep等)を付与すると
    エラーになる(ユーザー確認済み)ため、`execute_command_no_page()`ではなく
    生コマンドをそのまま送る`execute_command()`を使うこと。"""
    cli = cli_with_fake_conn
    cli.conn.next_result = 'tac report output...'
    let = cli.execute.tac_report.get(expected_hostname='FGT01')
    assert let['code'] == 0
    assert cli.conn.sent_commands == ['execute tac report']


def test_tac_report_ignores_command_fail_text_embedded_in_report(cli_with_fake_conn):
    """2026-09-16追加(実機不具合対策その2): `execute tac report`は内部で多数の
    診断サブコマンドをバッチ実行するため、対象ハードウェア/バージョンに存在しない
    項目については、レポート内に正常な内容として"Command fail. Return code -1"
    のようなFortiOS標準のエラー文言が含まれる(実機ログで確認済み)。これを
    `FgtCli`の汎用エラーキーワード検出で誤って失敗扱いにしないこと
    (`get(..., detect_errors=False)`で呼んでいることの回帰防止)。"""
    cli = cli_with_fake_conn
    cli.conn.next_result = (
        '### get hardware nic npu0_vlink1\n\n\nCommand fail. Return code -1\n\n'
        '### get hardware nic npu0_vlink0\n\n\nCommand fail. Return code -1\n\n'
        '### get hardware nic b\n\n\nDescription         :FortiASIC NP6XLITE Adapter\n'
    )
    let = cli.execute.tac_report.get(expected_hostname='FGT01')
    assert let['code'] == 0
    assert let['msg'] == ''


def test_tac_report_default_timeout_is_long(cli_with_fake_conn):
    """生成に数分かかることがあるため、他コマンド(既定30〜60秒)より長い
    デフォルトタイムアウト(`DEFAULT_TIMEOUT`=600秒)を使うこと。"""
    cli = cli_with_fake_conn
    captured = {}
    orig_send_command = cli.conn.send_command

    def spy_send_command(cmd, timeout_ops=None):
        captured['timeout_ops'] = timeout_ops
        return orig_send_command(cmd, timeout_ops=timeout_ops)

    cli.conn.send_command = spy_send_command
    cli.execute.tac_report.get(expected_hostname='FGT01')
    assert captured['timeout_ops'] == TAC_REPORT_DEFAULT_TIMEOUT == 600.0


def test_tac_report_explicit_timeout_overrides_default(cli_with_fake_conn):
    cli = cli_with_fake_conn
    captured = {}
    orig_send_command = cli.conn.send_command

    def spy_send_command(cmd, timeout_ops=None):
        captured['timeout_ops'] = timeout_ops
        return orig_send_command(cmd, timeout_ops=timeout_ops)

    cli.conn.send_command = spy_send_command
    cli.execute.tac_report.get(expected_hostname='FGT01', timeout=45.0)
    assert captured['timeout_ops'] == 45.0


def test_tac_report_overrides_and_restores_comms_prompt_pattern(cli_with_fake_conn):
    """2026-09-16追加(実機不具合対策): `execute tac report`実行中だけ、
    `comms_prompt_pattern`をホスト名限定・行頭アンカー付きの厳格なパターンに
    差し替え、実行後は元のパターンに戻すこと。"""
    cli = cli_with_fake_conn
    original_pattern = cli.conn.comms_prompt_pattern

    cli.execute.tac_report.get(expected_hostname='FGT01')

    # send_command()呼び出し時点(コマンド実行中)は差し替え後のパターンだったこと。
    assert len(cli.conn.comms_prompt_pattern_history) == 1
    used_pattern = cli.conn.comms_prompt_pattern_history[0]
    assert used_pattern != original_pattern
    assert used_pattern == _tac_report_prompt_pattern('FGT01')

    # 実行後は元のパターンに戻っていること。
    assert cli.conn.comms_prompt_pattern == original_pattern


def test_tac_report_restores_comms_prompt_pattern_even_on_error(cli_with_fake_conn):
    """send_command()が例外を投げても(execute_command()がそれを捕捉して
    エラー扱いの辞書へ変換するだけでも)、`finally`でパターンを元に戻すこと。"""
    cli = cli_with_fake_conn
    original_pattern = cli.conn.comms_prompt_pattern

    def boom(cmd, timeout_ops=None):
        raise RuntimeError('boom')

    cli.conn.send_command = boom

    let = cli.execute.tac_report.get(expected_hostname='FGT01')
    assert let['code'] == 1

    assert cli.conn.comms_prompt_pattern == original_pattern


def test_tac_report_prompt_pattern_ignores_coincidental_hash_in_output():
    """2026-09-16の実機不具合(Secondaryログインのタイムアウト)の根本原因の
    回帰防止テスト。

    実機で`--debug-log`により取得したログを解析した結果、`execute tac report`の
    出力(ファイル記述子/セマフォ一覧のダンプ)中に、たまたま`#`で終わる行
    (`sem.MDBr97w1\\`}}S2#`)が含まれており、これが旧`FGT_PROMPT_PATTERN`
    (ホスト名部分が任意の単語文字列で、行頭アンカーなし)に偶然マッチして
    しまい、レポート生成の完了より遥かに前の時点で「コマンド完了」と
    誤判定されていたことが判明した。

    このテストは、scrapliの`Channel._read_until_prompt()`/`_get_prompt_pattern()`
    が`comms_prompt_pattern`を`pattern`引数なし(=常に正規表現として`re.M`で
    コンパイルされる)で使う際の実際のロジックを再現した上で、
    (a) 旧`FGT_PROMPT_PATTERN`は実機ログ由来のこのバイト列に誤マッチするが、
    (b) 新しいホスト名限定・行頭アンカー付きパターンは誤マッチせず、
    (c) 新しいパターンは本物の最終プロンプト行には正しくマッチすることを
    検証する。
    """
    import re

    def scrapli_read_until_prompt_match(comms_prompt_pattern: str, buf: bytes):
        # scrapli.channel.base_channel.BaseChannel._get_prompt_pattern()の
        # `pattern`引数を渡さない場合の分岐(`_read_until_prompt()`からの
        # 呼び出し経路)を再現(2026.2.20で確認)。`pattern`未指定時は常に
        # 正規表現として`re.M | re.I`でコンパイルされる(アンカーの有無を問わない)。
        compiled = re.compile(comms_prompt_pattern.encode(), flags=re.M | re.I)
        return compiled.search(buf)

    # 実機ログ(d4bc79a0-scrapli_debug.log)から実際に確認された、
    # `execute tac report`出力中のセマフォファイル名を含む1行(生成のごく
    # 初期、全体の1%にも満たない時点の出力)。
    coincidental_output = b"total 0\r\n-rw------- 1 root root 32 Sep 16 14:51 sem.MDBr97w1`}}S2#\r\n"

    old_pattern = r"[\r\n]?[\w\-\.]+\s*(?:\([\w\-\.]+\))?\s*#\s*$"
    assert scrapli_read_until_prompt_match(old_pattern, coincidental_output), (
        '旧FGT_PROMPT_PATTERNは、このテストが再現しようとしている実機不具合の'
        '前提として、このセマフォファイル名に誤マッチするはずである'
    )

    new_pattern = _tac_report_prompt_pattern('FGT-Primary')
    assert not scrapli_read_until_prompt_match(new_pattern, coincidental_output)

    real_final_prompt = b'\r\nFGT-Primary # '
    assert scrapli_read_until_prompt_match(new_pattern, real_final_prompt)


def test_logout_closes_and_clears_conn(cli_with_fake_conn):
    cli = cli_with_fake_conn
    let = cli.logout()
    assert let['code'] == 0
    assert cli.conn is None


def test_interact_patterns_are_anchored_for_scrapli():
    """2026-09-16の実機不具合(Secondaryログインのタイムアウト)の回帰防止テスト。

    `--debug-log`で取得した実機ログにより、`send_interactive()`が実際には
    "admin@169.254.0.2's password: "というパスワードプロンプトを受信していた
    にもかかわらず、それを検出できずタイムアウトしていたことが判明した。

    原因はscrapli自身の`Channel._get_prompt_pattern()`の仕様: `send_interactive()`/
    `send_inputs_interact()`へ渡す"expected response"文字列は、**`^`で始まり`$`で
    終わる場合のみ正規表現として扱われ、それ以外はリテラル文字列として
    `re.escape()`されてしまう**。旧`SSH_PASSWORD_PROMPT_PATTERN`/`FGT_PROMPT_PATTERN`
    はどちらも`^`から始まっていなかったため、`interact_events`に渡すと
    実機の出力とは絶対に一致しないリテラル文字列として扱われていた。

    このテストは、scrapliの`_get_prompt_pattern()`と同じロジックを再現した
    上で、`*_INTERACT`定数が実機のプロンプト文字列に対して正しくマッチする
    ことを検証する(scrapli自体をモックせず、ロジックのみ複製して検証)。
    """
    import re

    def scrapli_get_prompt_pattern(pattern: str):
        # scrapli.channel.base_channel.BaseChannel._get_prompt_pattern()の
        # 該当ロジックを再現(2026.2.20で確認)。
        bytes_pattern = pattern.encode()
        if bytes_pattern.startswith(b'^') and bytes_pattern.endswith(b'$'):
            return re.compile(bytes_pattern, flags=re.M | re.I)
        return re.compile(re.escape(bytes_pattern))

    password_prompt = b"\nadmin@169.254.0.2's password: "
    fgt_prompt = b'\nFG60F_Secondary(Secondary) # '

    # *_INTERACT定数は"^"/"$"で囲まれているため、scrapli側で正規表現として
    # コンパイルされ、実機のプロンプトに正しくマッチする。
    assert scrapli_get_prompt_pattern(SSH_PASSWORD_PROMPT_PATTERN_INTERACT).search(password_prompt)
    assert scrapli_get_prompt_pattern(FGT_PROMPT_PATTERN_INTERACT).search(fgt_prompt)

    # 参考: "^"/"$"で囲まれていない旧定数だと、scrapli側ではリテラル一致に
    # 落ちてしまい、実機のプロンプトには絶対にマッチしない(退行防止の記録)。
    old_ssh_password_pattern = r'(?i)password:\s*$'
    assert not scrapli_get_prompt_pattern(old_ssh_password_pattern).search(password_prompt)
