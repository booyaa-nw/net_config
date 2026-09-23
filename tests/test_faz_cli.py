"""FazCliのコマンド実行系メソッドの単体テスト。scrapliのGenericDriverは
実機接続が必要なため、`conn`(GenericDriver相当)をモックに差し替えてテストする
(`test_fgt_cli.py`と同じ方針のFakeConnを使う)。
"""
from __future__ import annotations

import pytest

from net_config.ftnt.faz.cli import FAZ_PROMPT_PATTERN, FazCli
from net_config.ftnt.faz.cli.execute.backup_all_settings import DEFAULT_TIMEOUT as BACKUP_DEFAULT_TIMEOUT
from net_config.ftnt.faz.model.faz_info import FazInfo


class FakeResponse:
    def __init__(self, result):
        self.result = result


class FakeConn:
    """scrapli GenericDriverの必要最小限を模したフェイク。"""

    def __init__(self):
        self.sent_commands = []
        self.next_results = []  # send_command()を呼ぶたびに1つずつpopされる
        self.default_result = 'OK'
        self.comms_prompt_pattern = FAZ_PROMPT_PATTERN
        self.comms_prompt_pattern_history = []
        self.strip_prompt_history = []

    def send_command(self, cmd, timeout_ops=None, strip_prompt=True):
        self.sent_commands.append(cmd)
        self.comms_prompt_pattern_history.append(self.comms_prompt_pattern)
        self.strip_prompt_history.append(strip_prompt)
        if self.next_results:
            result = self.next_results.pop(0)
        else:
            result = self.default_result
        return FakeResponse(result)

    def close(self):
        pass


@pytest.fixture
def cli_with_fake_conn():
    cli = FazCli(FazInfo(hostname='FAZ_VM'))
    cli.conn = FakeConn()
    return cli


def test_execute_command_not_logged_in_returns_error():
    cli = FazCli()
    let = cli.execute_command('get system status')
    assert let['code'] == 1
    assert 'Not logged in' in let['msg']


def test_execute_command_sends_raw_cmd(cli_with_fake_conn):
    cli = cli_with_fake_conn
    let = cli.execute_command('show')
    assert let['code'] == 0
    assert cli.conn.sent_commands == ['show']


def test_execute_command_defaults_to_strip_prompt_true(cli_with_fake_conn):
    cli = cli_with_fake_conn
    cli.execute_command('show')
    assert cli.conn.strip_prompt_history == [True]


def test_execute_command_forwards_strip_prompt_false(cli_with_fake_conn):
    cli = cli_with_fake_conn
    cli.execute_command('show', strip_prompt=False)
    assert cli.conn.strip_prompt_history == [False]


def test_no_execute_command_no_page_method():
    """FAZのCLIはパイプ構文(`| grep .*`)を受け付けない(実機で発見、2026-09-23)ため、
    FGT/MSWと異なり`execute_command_no_page()`は実装しない(回帰防止)。"""
    cli = FazCli()
    assert not hasattr(cli, 'execute_command_no_page')


def test_execute_command_detects_error_word(cli_with_fake_conn):
    cli = cli_with_fake_conn
    cli.conn.default_result = 'Command fail. Return code -1'
    let = cli.execute_command('get bogus command')
    assert let['code'] == 1
    assert 'command fail' in let['msg'].lower()


def test_execute_command_detects_pipe_parse_error(cli_with_fake_conn):
    """実機で発見(2026-09-23): FAZはパイプ構文に`command parse error`を返す。
    今後誤って`| grep .*`等を送ってしまった場合に検出できることの回帰テスト。"""
    cli = cli_with_fake_conn
    cli.conn.default_result = "\n\ncommand parse error before '|'\n\nFAZ_VM # "
    let = cli.execute_command('get system status | grep .*')
    assert let['code'] == 1
    assert 'command parse error' in let['msg'].lower()


class TestShowGet:
    """`show.get()`が`| grep .*`を付与しないこと(ユーザー指定)の回帰テスト。"""

    def test_show_default_sends_plain_show(self, cli_with_fake_conn):
        cli = cli_with_fake_conn
        cli.show.get()
        assert cli.conn.sent_commands == ['show']
        assert 'grep' not in cli.conn.sent_commands[0]

    def test_show_full_sends_plain_show_full_configuration(self, cli_with_fake_conn):
        cli = cli_with_fake_conn
        cli.show.get(full=True)
        assert cli.conn.sent_commands == ['show full-configuration']

    def test_show_strips_echoed_command(self, cli_with_fake_conn):
        cli = cli_with_fake_conn
        cli.conn.default_result = 'show\nconfig system global\nend'
        let = cli.show.get()
        assert let['output'] == 'config system global\nend'


# ユーザー提供の実機出力そのもの(`FAZ_VM`、2026-09-23)。項目名がパディングされ
# `<項目名>                   : <値>`という書式になっている(FGT/MSWのコンパクトな
# `Version: ...`書式とは異なる。詳細は`system_status.py`のモジュールdocstring参照)。
REAL_SYSTEM_STATUS_OUTPUT = (
    'Platform Type                   : FAZVM64-HV\n'
    'Platform Full Name              : FortiAnalyzer-VM64-HV\n'
    'Version                         : v7.4.11-build2804 260506 (GA.M)\n'
    'Serial Number                   : FAZ-VMTM00000001\n'
    'BIOS version                    : 04000002\n'
    'Hostname                        : FAZ_VM\n'
    'Max Number of Admin Domains     : 2\n'
    'Admin Domain Configuration      : Enabled\n'
    'FIPS Mode                       : Disabled\n'
    'HA Mode                         : Standalone\n'
    'Branch Point                    : 2804\n'
    'Release Version Information     : GA.M\n'
    'Current Time                    : Tue Sep 22 10:13:33 PDT 2026\n'
    'Daylight Time Saving            : Yes\n'
    'Time Zone                       : (GMT-8:00) Pacific Time (US & Canada).\n'
    'x86-64 Applications             : Yes\n'
    'Disk Usage                      : Free 117.55GB, Total 124.44GB\n'
    'File System                     : Ext4\n'
    'License Status                  : Valid\n'
    'Image Signature                 : Image is GA Certified\n'
)


class TestGetSystemStatus:
    def test_get_system_status_sends_plain_command_without_grep(self, cli_with_fake_conn):
        """実機で発見(2026-09-23): `get system status | grep .*`は
        `command parse error before '|'`になるため、パイプを付与しない
        (`net_config.ftnt.faz.cli.get.system_status`参照)。"""
        cli = cli_with_fake_conn
        cli.conn.default_result = REAL_SYSTEM_STATUS_OUTPUT
        let = cli.get.system_status.get()
        assert let['code'] == 0
        assert cli.conn.sent_commands == ['get system status']
        status = cli.get.system_status
        assert status.hostname == 'FAZ_VM'
        assert status.model == 'FortiAnalyzer-VM64-HV'
        assert status.serial == 'FAZ-VMTM00000001'
        assert status.version == '7.4.11'
        assert status.build == '2804'

    def test_get_node_info_populates_faz_info(self, cli_with_fake_conn):
        cli = cli_with_fake_conn
        cli.faz_info.node_info_flg = False
        cli.conn.default_result = REAL_SYSTEM_STATUS_OUTPUT
        let = cli.get_node_info()
        assert let['code'] == 0
        assert cli.faz_info.hostname == 'FAZ_VM'
        assert cli.faz_info.serial == 'FAZ-VMTM00000001'
        assert cli.faz_info.version == '7.4.11'


class TestTacReport:
    """`execute tac report`はFGT側の完了判定パターン生成関数を再利用していることの確認。"""

    def test_sends_raw_command_without_pipe(self, cli_with_fake_conn):
        cli = cli_with_fake_conn
        cli.conn.default_result = 'FAZ_VM # '
        cli.execute.tac_report.get(expected_hostname='FAZ_VM')
        assert cli.conn.sent_commands == ['execute tac report']
        assert 'grep' not in cli.conn.sent_commands[0]

    def test_uses_default_timeout_when_unspecified(self, cli_with_fake_conn):
        cli = cli_with_fake_conn
        cli.conn.default_result = 'FAZ_VM # '

        original_send_command = cli.conn.send_command
        captured = {}

        def _capture(cmd, timeout_ops=None, strip_prompt=True):
            captured['timeout_ops'] = timeout_ops
            return original_send_command(cmd, timeout_ops=timeout_ops, strip_prompt=strip_prompt)

        cli.conn.send_command = _capture
        cli.execute.tac_report.get(expected_hostname='FAZ_VM')
        assert captured['timeout_ops'] == 600.0

    def test_restores_prompt_pattern_after_completion(self, cli_with_fake_conn):
        cli = cli_with_fake_conn
        original = cli.conn.comms_prompt_pattern
        cli.conn.default_result = 'FAZ_VM # '
        cli.execute.tac_report.get(expected_hostname='FAZ_VM')
        assert cli.conn.comms_prompt_pattern == original

    def test_detect_errors_disabled_ignores_command_fail_in_report(self, cli_with_fake_conn):
        cli = cli_with_fake_conn
        cli.conn.default_result = (
            '### get hardware nic npu0_vlink1\n\nCommand fail. Return code -1\nFAZ_VM # '
        )
        let = cli.execute.tac_report.get(expected_hostname='FAZ_VM')
        assert let['code'] == 0

    def test_not_logged_in_returns_error(self):
        cli = FazCli(FazInfo(hostname='FAZ_VM'))
        let = cli.execute.tac_report.get(expected_hostname='FAZ_VM')
        assert let['code'] == 1
        assert 'Not logged in' in let['msg']
