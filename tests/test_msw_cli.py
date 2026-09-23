"""MswCli(Managed Switch向けCLI操作)の単体テスト。

FGT側と同じくscrapliの`GenericDriver`を実機接続無しでテストするため、
`FgtCli.conn`をフェイクに差し替える(`test_fgt_cli.py`のFakeConnと同型)。
MswCliはFgtCliの多段SSH(`execute_ssh`)を経由してMSWにアクセスする設計
なので、フェイクの`send_interactive`/`send_command`を仕込んだ`FgtCli`を
そのまま使い回せる。
"""
import pytest

from net_config.ftnt.fgt.cli import FGT_PROMPT_PATTERN, FgtCli
from net_config.ftnt.fgt.model.fgt_info import FgtInfo
from net_config.ftnt.msw.cli import MswCli
from net_config.ftnt.msw.cli.execute.tac_report import DEFAULT_TIMEOUT as MSW_TAC_DEFAULT_TIMEOUT
from net_config.ftnt.msw.model.msw_info import MswInfo


class FakeResponse:
    def __init__(self, result):
        self.result = result


class FakeConn:
    """test_fgt_cli.pyのFakeConnと同型(MSW経由のテストでも同じ振る舞いが必要)。"""

    def __init__(self):
        self.sent_commands = []
        self.interact_events = []
        self.next_result = 'OK'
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
def fgt_cli_logged_in():
    """FGTへログイン済み(=connがセット済み)状態のFgtCliフェイク。"""
    cli = FgtCli(FgtInfo(hostname='FGT01'))
    cli.conn = FakeConn()
    return cli


@pytest.fixture
def msw_cli(fgt_cli_logged_in):
    return MswCli(fgt_cli_logged_in, MswInfo(addr='10.255.1.1', user='admin', password='P@ssw0rd'))


def test_conn_delegates_to_fgt_cli(msw_cli, fgt_cli_logged_in):
    assert msw_cli.conn is fgt_cli_logged_in.conn


def test_login_requires_fgt_already_logged_in():
    cli = FgtCli(FgtInfo(hostname='FGT01'))  # conn未設定(未ログイン)
    msw = MswCli(cli, MswInfo(addr='10.255.1.1', user='admin', password='P@ssw0rd'))
    let = msw.login()
    assert let['code'] == 1
    assert 'not logged in' in let['msg'].lower()


def test_login_uses_execute_ssh_multihop(msw_cli, fgt_cli_logged_in):
    fgt_cli_logged_in.conn.next_result = 'MSW01 # '
    let = msw_cli.login(node_info=False)

    assert let['code'] == 0
    assert len(fgt_cli_logged_in.conn.interact_events) == 1
    events = fgt_cli_logged_in.conn.interact_events[0]
    assert events[0][0] == 'execute ssh admin@10.255.1.1'
    assert events[1][0] == 'P@ssw0rd'


def test_login_fetches_node_info_by_default(msw_cli, fgt_cli_logged_in):
    conn = fgt_cli_logged_in.conn

    call_count = {'n': 0}
    orig_send_interactive = conn.send_interactive
    orig_send_command = conn.send_command

    def send_interactive(*args, **kwargs):
        call_count['n'] += 1
        conn.next_result = 'MSW01 # '
        return orig_send_interactive(*args, **kwargs)

    def send_command(cmd, timeout_ops=None):
        conn.next_result = (
            'Version: FortiSwitch-224E v7.4.3,build0830,240422 (GA)\n'
            'Serial-Number: S224ENTF00000003\n'
            'Hostname: MSW01\n'
        )
        return orig_send_command(cmd, timeout_ops=timeout_ops)

    conn.send_interactive = send_interactive
    conn.send_command = send_command

    let = msw_cli.login()
    assert let['code'] == 0
    assert msw_cli.msw_info.hostname == 'MSW01'
    assert msw_cli.msw_info.serial == 'S224ENTF00000003'
    assert msw_cli.msw_info.node_info_flg is True
    assert conn.sent_commands == ['get system status | grep .*']


def test_login_expected_serial_matches_succeeds(msw_cli, fgt_cli_logged_in):
    """`expected_serial`が実際のシリアルと一致する場合はログイン成功のまま
    (ユーザー指定の照合機能、2026-09-22追加)。"""
    conn = fgt_cli_logged_in.conn
    orig_send_interactive = conn.send_interactive
    orig_send_command = conn.send_command

    def send_interactive(*args, **kwargs):
        conn.next_result = 'MSW01 # '
        return orig_send_interactive(*args, **kwargs)

    def send_command(cmd, timeout_ops=None):
        conn.next_result = (
            'Version: FortiSwitch-224E v7.4.3,build0830,240422 (GA)\n'
            'Serial-Number: S224ENTF00000003\n'
            'Hostname: MSW01\n'
        )
        return orig_send_command(cmd, timeout_ops=timeout_ops)

    conn.send_interactive = send_interactive
    conn.send_command = send_command

    let = msw_cli.login(expected_serial='S224ENTF00000003')
    assert let['code'] == 0


def test_login_expected_serial_mismatch_fails(msw_cli, fgt_cli_logged_in):
    """`expected_serial`が実際のシリアルと一致しない場合、多段SSH自体は成功していても
    ログイン失敗として扱う(意図しないスイッチへ接続してしまうケースの検出、
    ユーザー指定、2026-09-22追加)。"""
    conn = fgt_cli_logged_in.conn
    orig_send_interactive = conn.send_interactive
    orig_send_command = conn.send_command

    def send_interactive(*args, **kwargs):
        conn.next_result = 'MSW01 # '
        return orig_send_interactive(*args, **kwargs)

    def send_command(cmd, timeout_ops=None):
        conn.next_result = (
            'Version: FortiSwitch-224E v7.4.3,build0830,240422 (GA)\n'
            'Serial-Number: S224ENTF00000003\n'
            'Hostname: MSW01\n'
        )
        return orig_send_command(cmd, timeout_ops=timeout_ops)

    conn.send_interactive = send_interactive
    conn.send_command = send_command

    let = msw_cli.login(expected_serial='SOME-OTHER-SERIAL')
    assert let['code'] == 1
    assert 'S224ENTF00000003' in let['msg']
    assert 'SOME-OTHER-SERIAL' in let['msg']


def test_login_expected_serial_ignored_when_node_info_disabled(msw_cli, fgt_cli_logged_in):
    """`node_info=False`の場合はシリアル番号自体を取得しないため、
    `expected_serial`を指定していても照合されず、ログインは成功のまま。"""
    fgt_cli_logged_in.conn.next_result = 'MSW01 # '
    let = msw_cli.login(node_info=False, expected_serial='SOME-SERIAL')
    assert let['code'] == 0


def test_login_node_info_not_refetched_when_flag_set(msw_cli, fgt_cli_logged_in):
    fgt_cli_logged_in.conn.next_result = 'MSW01 # '
    msw_cli.msw_info.node_info_flg = True
    msw_cli.login()
    assert fgt_cli_logged_in.conn.sent_commands == []  # get system statusは呼ばれない


def test_logout_sends_exit(msw_cli, fgt_cli_logged_in):
    let = msw_cli.logout()
    assert let['code'] == 0
    assert fgt_cli_logged_in.conn.sent_commands == ['exit']


def test_show_get_uses_grep_pager_bypass(msw_cli, fgt_cli_logged_in):
    fgt_cli_logged_in.conn.next_result = 'config ...'
    msw_cli.show.get()
    assert fgt_cli_logged_in.conn.sent_commands == ['show | grep .*']


def test_show_get_full(msw_cli, fgt_cli_logged_in):
    fgt_cli_logged_in.conn.next_result = 'config ...'
    msw_cli.show.get(full=True)
    assert fgt_cli_logged_in.conn.sent_commands == ['show full-configuration | grep .*']


def test_tac_report_uses_diagnose_debug_report_raw_command_no_pipe(msw_cli, fgt_cli_logged_in):
    """FortiSwitchOSでは`execute tac report`ではなく`diagnose debug report`が
    正しいコマンドであることの回帰テスト(2026-09-22、ユーザー提供の実機出力で
    判明・修正)。パイプ(`| grep .*`)は付与しない。"""
    fgt_cli_logged_in.conn.next_result = 'diagnose debug report output...'
    let = msw_cli.execute.tac_report.get(expected_hostname='MSW01')
    assert let['code'] == 0
    assert fgt_cli_logged_in.conn.sent_commands == ['diagnose debug report']


def test_tac_report_default_timeout_is_long(msw_cli, fgt_cli_logged_in):
    captured = {}
    orig_send_command = fgt_cli_logged_in.conn.send_command

    def spy(cmd, timeout_ops=None):
        captured['timeout_ops'] = timeout_ops
        return orig_send_command(cmd, timeout_ops=timeout_ops)

    fgt_cli_logged_in.conn.send_command = spy
    msw_cli.execute.tac_report.get(expected_hostname='MSW01')
    assert captured['timeout_ops'] == MSW_TAC_DEFAULT_TIMEOUT == 600.0


def test_tac_report_overrides_and_restores_comms_prompt_pattern(msw_cli, fgt_cli_logged_in):
    original_pattern = fgt_cli_logged_in.conn.comms_prompt_pattern

    msw_cli.execute.tac_report.get(expected_hostname='MSW01')

    used_pattern = fgt_cli_logged_in.conn.comms_prompt_pattern_history[0]
    assert used_pattern != original_pattern
    assert 'MSW01' in used_pattern
    assert fgt_cli_logged_in.conn.comms_prompt_pattern == original_pattern


def test_tac_report_ignores_command_fail_text_embedded_in_report(msw_cli, fgt_cli_logged_in):
    """実機の`diagnose debug report`サンプル(2026-09-22、ユーザー提供)に実際に
    含まれていた"Command fail. Return code -61"等の正常な文言を誤検出しないこと
    の回帰テスト。"""
    fgt_cli_logged_in.conn.next_result = (
        '### diag switch physical-ports io-stats list\n\nCommand fail. Return code -61\n'
        '### diagnose sys ntp status\n\nCommand fail. Return code 5\n'
    )
    let = msw_cli.execute.tac_report.get(expected_hostname='MSW01')
    assert let['code'] == 0


def test_tac_report_not_logged_in_returns_error():
    cli = FgtCli(FgtInfo(hostname='FGT01'))  # conn未設定
    msw = MswCli(cli, MswInfo())
    let = msw.execute.tac_report.get(expected_hostname='MSW01')
    assert let['code'] == 1
