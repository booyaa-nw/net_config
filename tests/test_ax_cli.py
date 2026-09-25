"""Alaxala AX3000(`net_config.alaxala.ax3k.cli.AxCli`)の単体テスト。

scrapliの`GenericDriver`は実機接続が必要なため、`conn`をフェイクに差し替えて
テストする(`test_faz_cli.py`と同じ方針)。対話応答はユーザー提供の実機サンプル
(`tmp/alaxala_sample_*.txt`、2026-09-23)の文言をそのまま使う。
"""
from __future__ import annotations

import pytest
from scrapli.channel.base_channel import BaseChannel

import net_config.alaxala.ax3k.cli as ax_cli_mod
from net_config.alaxala.ax3k.cli import (
    AX_PROMPT_PATTERN,
    AxCli,
    interact_pattern,
    prompt_body,
    strict_prompt_pattern,
)
from net_config.alaxala.ax3k.cli.backup.ftp import build_command
from net_config.alaxala.ax3k.cli.show.configuration import strip_echoed_command
from net_config.alaxala.ax3k.cli.show.tech_support import (
    DEFAULT_TIMEOUT as TECH_DEFAULT_TIMEOUT,
    PASSWORD_PROMPT as TECH_PASSWORD_PROMPT,
    RETYPE_PROMPT,
)
from net_config.alaxala.ax3k.model.ax_info import AxInfo

HOST = 'ax3660s-01'

SHOW_VERSION = """Date 2026/09/23 14:18:55 JST
Model: AX3660S-48T4XW
S/W: OS-L3M Ver. 12.1.W
H/W: Main board
       AX-3660-48T4XW [TC03GA48TSS0S408AJBW004:0:730F01:0:612:11B567]
"""

SHOW_CONFIG = """#Last modified by nwadmin at Tue Sep  8 14:03:37 2026 with version 12.1.W
!
hostname "ax3660s-01"
clock timezone JST +9
!
line vty 0 15
  transport input ssh
!
"""


class FakeResponse:
    def __init__(self, result):
        self.result = result


class FakeConn:
    """scrapli GenericDriverの必要最小限を模したフェイク。

    `interactive_results`/`command_results`は呼び出しごとに先頭からpopされる。
    """

    def __init__(self, prompt=f'{HOST}>'):
        self.prompt = prompt
        self.comms_prompt_pattern = AX_PROMPT_PATTERN
        self.sent_commands = []
        self.command_results = []
        self.default_command_result = ''
        self.interactions = []  # 送られたinteract_eventsのリスト
        self.interactive_results = []
        self.interactive_timeouts = []
        self.opened = False
        self.closed = False
        self.command_timeouts = []

    def open(self):
        self.opened = True

    def get_prompt(self):
        return self.prompt

    def close(self):
        self.closed = True

    def send_command(self, cmd, timeout_ops=None):
        self.sent_commands.append(cmd)
        self.command_timeouts.append(timeout_ops)
        if self.command_results:
            return FakeResponse(self.command_results.pop(0))
        return FakeResponse(self.default_command_result)

    def send_interactive(self, interact_events, timeout_ops=None):
        self.interactions.append(list(interact_events))
        self.interactive_timeouts.append(timeout_ops)
        result = self.interactive_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return FakeResponse(result)


def _logged_in_cli(enabled=True, enable_password=''):
    cli = AxCli(AxInfo(prompt_name=HOST, password='P@ssw0rd', enable_password=enable_password,
                       enabled=enabled))
    cli.conn = FakeConn(prompt=f'{HOST}#')
    cli.conn.comms_prompt_pattern = strict_prompt_pattern(HOST)
    return cli


def _compiled(pattern):
    """scrapliが`send_interactive`/`comms_prompt_pattern`で使うのと同じ方法でコンパイルする。"""
    return BaseChannel._get_prompt_pattern(class_pattern='unused', pattern=pattern)


# ----------------------------------------------------------------------
# プロンプトパターン
# ----------------------------------------------------------------------
@pytest.mark.parametrize('line', [
    'ax3660s-01>', 'ax3660s-01> ', 'ax3660s-01#', 'ax3660s-01# ',
    '!ax3660s-01#', 'ax3660s-01(config)#', '!ax3660s-01(config-if)# ',
])
def test_strict_prompt_matches_real_prompts(line):
    assert _compiled(strict_prompt_pattern(HOST)).search(line.encode())


@pytest.mark.parametrize('line', [
    # tech-supportの実機サンプルに含まれる、偶然プロンプトに似た行
    'KEY 09/23 14:18:36 nwadmin(ttyp0):ax3660s-01# show tech-support',
    '[2026-09-23 05:08:47 <41> <DEBUG>] main###START###',
    '########## End of show version ##########',
    'ax3660s-02#',
    'ax3660s-01# show configuration',
])
def test_strict_prompt_does_not_match_lookalikes(line):
    assert not _compiled(strict_prompt_pattern(HOST)).search(line.encode())


def test_interact_pattern_is_treated_as_regex_by_scrapli():
    """`^`...`$`で囲まれていないとscrapliはリテラル扱いする(FGT側で踏んだ不具合の回帰防止)。"""
    pattern = interact_pattern(r'Password:\s*', prompt_body(HOST))
    assert pattern.startswith('^') and pattern.endswith('$')
    compiled = _compiled(pattern)
    assert compiled.search(b'Password:')
    assert compiled.search(b'ax3660s-01#')


def test_tech_support_completion_ignores_hash_lines_in_report():
    """実機のtech-support本文の断片に対して、完了判定が早合点しないこと。"""
    pattern = interact_pattern(TECH_PASSWORD_PROMPT, RETYPE_PROMPT, prompt_body(HOST, '#'))
    body = (
        b'########## cat /var/log/genctl.log ##########\n'
        b'[2026-09-23 05:08:47 <41> <DEBUG>] main###START###\n'
        b'KEY 09/23 14:18:36 nwadmin(ttyp0):ax3660s-01# show tech-support\n'
        b'KEY 09/23 14:17:40 nwadmin(ttyp0):ax3660s-01> ena\n'
    )
    assert not _compiled(pattern).search(body)
    assert _compiled(pattern).search(body + b'\nax3660s-01# ')


# ----------------------------------------------------------------------
# ログイン / enable
# ----------------------------------------------------------------------
@pytest.fixture
def fake_driver(monkeypatch):
    holder = {}

    def factory(**kwargs):
        conn = FakeConn()
        conn.kwargs = kwargs
        holder['conn'] = conn
        holder['setup'](conn)
        return conn

    monkeypatch.setattr(ax_cli_mod, 'GenericDriver', factory)
    return holder


def _new_cli(enable_password=''):
    cli = AxCli(timeout=10)
    cli.set_target(addr='172.31.100.205', user='nwadmin', password='P@ssw0rd',
                   enable_password=enable_password)
    return cli


def test_login_without_enable_password(fake_driver):
    def setup(conn):
        conn.command_results = ['', SHOW_VERSION]
        conn.interactive_results = [f'enable\n{HOST}#']
    fake_driver['setup'] = setup

    cli = _new_cli()
    let = cli.login()
    conn = fake_driver['conn']

    assert let['code'] == 0, let
    assert conn.kwargs['transport'] == 'paramiko'
    assert conn.sent_commands == ['set terminal pager disable', 'show version']
    assert len(conn.interactions) == 1
    assert conn.interactions[0][0][0] == 'enable'
    assert cli.ax_info.prompt_name == HOST
    assert cli.ax_info.enabled is True
    assert cli.ax_info.model == 'AX3660S-48T4XW'
    assert cli.ax_info.software == 'OS-L3M'
    assert cli.ax_info.version == '12.1.W'
    # ログイン後は装置名限定のパターンに差し替わっている
    assert conn.comms_prompt_pattern == strict_prompt_pattern(HOST)


def test_login_with_enable_password(fake_driver):
    def setup(conn):
        conn.command_results = ['', SHOW_VERSION]
        conn.interactive_results = ['enable\nPassword:', f'\n{HOST}#']
    fake_driver['setup'] = setup

    cli = _new_cli(enable_password='EnPass')
    let = cli.login()
    conn = fake_driver['conn']

    assert let['code'] == 0, let
    assert len(conn.interactions) == 2
    pw_event = conn.interactions[1][0]
    assert pw_event[0] == 'EnPass'
    assert pw_event[2] is True  # 非表示入力


def test_enable_password_falls_back_to_login_password(fake_driver):
    def setup(conn):
        conn.command_results = ['', SHOW_VERSION]
        conn.interactive_results = ['enable\nPassword:', f'\n{HOST}#']
    fake_driver['setup'] = setup

    cli = _new_cli(enable_password='')
    assert cli.login()['code'] == 0
    assert fake_driver['conn'].interactions[1][0][0] == 'P@ssw0rd'


def test_login_fails_on_wrong_enable_password(fake_driver):
    def setup(conn):
        conn.command_results = ['']
        conn.interactive_results = ['enable\nPassword:', f'\nSorry\n{HOST}>']
    fake_driver['setup'] = setup

    cli = _new_cli(enable_password='wrong')
    let = cli.login()

    assert let['code'] == 1
    assert 'Sorry' in let['msg']
    assert fake_driver['conn'].closed is True
    assert cli.conn is None


def test_login_skips_enable_when_already_admin(fake_driver):
    def setup(conn):
        conn.prompt = f'{HOST}#'
        conn.command_results = ['', SHOW_VERSION]
    fake_driver['setup'] = setup

    cli = _new_cli()
    assert cli.login()['code'] == 0
    assert fake_driver['conn'].interactions == []


def test_login_open_failure(monkeypatch):
    from scrapli.exceptions import ScrapliConnectionNotOpened

    class Failing(FakeConn):
        def open(self):
            raise ScrapliConnectionNotOpened('boom')

    monkeypatch.setattr(ax_cli_mod, 'GenericDriver', lambda **kw: Failing())
    cli = _new_cli()
    let = cli.login()
    assert let['code'] == 1
    assert 'Failed to login' in let['msg']
    assert cli.conn is None


def test_execute_command_detects_ax_error():
    cli = _logged_in_cli()
    cli.conn.command_results = ['% Command not authorized.\n']
    let = cli.execute_command('show configuration')
    assert let['code'] == 1
    assert 'Command not authorized' in let['msg']


# ----------------------------------------------------------------------
# show configuration
# ----------------------------------------------------------------------
def test_show_configuration_parses_hostname():
    cli = _logged_in_cli()
    cli.conn.command_results = [SHOW_CONFIG]
    let = cli.show.configuration.get()
    assert let['code'] == 0
    assert cli.conn.sent_commands == ['show configuration']
    assert let['output'].startswith('#Last modified')
    assert cli.ax_info.hostname == 'ax3660s-01'


def test_strip_echoed_command():
    out = f'{HOST}# show configuration\n{SHOW_CONFIG}'
    assert strip_echoed_command(out, 'show configuration') == SHOW_CONFIG
    assert strip_echoed_command(SHOW_CONFIG, 'show configuration') == SHOW_CONFIG


# ----------------------------------------------------------------------
# show tech-support
# ----------------------------------------------------------------------
REPORT = (
    '\n########## Tech-Support Log ##########\n'
    'Wed Sep 23 14:18:55 JST 2026\n'
    '[2026-09-23 05:08:47 <41> <DEBUG>] main###START###\n'
    '########## End of Tech-Support Log ##########\n'
)


def test_tech_support_with_password():
    cli = _logged_in_cli(enable_password='EnPass')
    cli.conn.interactive_results = [
        'show tech-support\nSpecify Password for Administrator Mode.:',
        f'{REPORT}\n{HOST}# ',
    ]
    let = cli.show.tech_support.get()

    assert let['code'] == 0, let
    events = cli.conn.interactions
    assert events[0][0][0] == 'show tech-support'
    assert events[1][0][0] == 'EnPass' and events[1][0][2] is True
    assert let['output'].startswith('########## Tech-Support Log')
    assert HOST + '#' not in let['output']
    assert 'Specify Password' not in let['output']
    assert cli.conn.interactive_timeouts == [TECH_DEFAULT_TIMEOUT, TECH_DEFAULT_TIMEOUT]


def test_tech_support_without_password():
    cli = _logged_in_cli()
    cli.conn.interactive_results = [f'show tech-support{REPORT}\n{HOST}#']
    let = cli.show.tech_support.get(timeout=123)
    assert let['code'] == 0
    assert len(cli.conn.interactions) == 1
    assert cli.conn.interactive_timeouts == [123]
    assert let['output'].startswith('########## Tech-Support Log')


def test_tech_support_gives_up_after_three_wrong_passwords():
    cli = _logged_in_cli(enable_password='wrong')
    invalid = 'Password for Administrator Mode Invalid.\nIs the Password retyped?(y/n)'
    cli.conn.interactive_results = [
        'show tech-support\nSpecify Password for Administrator Mode.:',
        invalid,                                  # 1回目失敗
        'Specify Password for Administrator Mode.:',
        invalid,                                  # 2回目失敗
        'Specify Password for Administrator Mode.:',
        invalid,                                  # 3回目失敗
        f'\n{HOST}#',                             # 'n'送信後
    ]
    let = cli.show.tech_support.get()

    assert let['code'] == 1
    assert 'invalid' in let['msg'] and '3 times' in let['msg']
    sent = [ev[0][0] for ev in cli.conn.interactions]
    assert sent == ['show tech-support', 'wrong', 'y', 'wrong', 'y', 'wrong', 'n']
    assert cli.conn.interactive_results == []


def test_tech_support_recovers_after_one_wrong_password():
    cli = _logged_in_cli(enable_password='EnPass')
    cli.conn.interactive_results = [
        'show tech-support\nSpecify Password for Administrator Mode.:',
        'Password for Administrator Mode Invalid.\nIs the Password retyped?(y/n)',
        'Specify Password for Administrator Mode.:',
        f'{REPORT}\n{HOST}#',
    ]
    let = cli.show.tech_support.get()
    assert let['code'] == 0
    assert [ev[0][0] for ev in cli.conn.interactions] == ['show tech-support', 'EnPass', 'y', 'EnPass']


def test_tech_support_report_with_command_fail_text_is_not_error():
    cli = _logged_in_cli()
    cli.conn.interactive_results = [f'show tech-support\n% Command not found\nfoo\n{HOST}#']
    assert cli.show.tech_support.get()['code'] == 0


# ----------------------------------------------------------------------
# backup ftp
# ----------------------------------------------------------------------
def test_build_command():
    assert build_command('172.31.100.173', 'a.dat') == 'backup ftp 172.31.100.173 a.dat'
    assert build_command('172.31.100.173', 'a.dat', no_software=True) == \
        'backup ftp 172.31.100.173 a.dat no-software'


def test_backup_ftp_success():
    cli = _logged_in_cli()
    cli.conn.interactive_results = [
        'backup ftp 172.31.100.173 a.dat\n'
        'Backup information to a.dat in FTP(172.31.100.173) .\nInput username:',
        ' ftpuser\nInput password:',
        '\nftp transfer start.\n\nExecuting.\n...\nOperation normal end.\n'
        f'ftp transfer succeeded.\nBackup information success!\n{HOST}#',
    ]
    let = cli.backup.ftp.run('172.31.100.173', 'a.dat', 'ftpuser', 'ftppass', timeout=999)

    assert let['code'] == 0, let
    events = [ev[0] for ev in cli.conn.interactions]
    assert events[0][0] == 'backup ftp 172.31.100.173 a.dat'
    assert events[1][0] == 'ftpuser'
    assert events[2][0] == 'ftppass' and events[2][2] is True
    # 転送完了を待つパスワード入力の段だけ長いタイムアウト
    assert cli.conn.interactive_timeouts[2] == 999


def test_backup_ftp_no_software_command():
    cli = _logged_in_cli()
    cli.conn.interactive_results = [f'% Illegal parameter\n{HOST}#']
    let = cli.backup.ftp.run('172.31.100.173', 'a.dat', 'u', 'p', no_software=True)
    assert cli.conn.interactions[0][0][0] == 'backup ftp 172.31.100.173 a.dat no-software'
    assert let['code'] == 1
    assert 'Illegal parameter' in let['msg']


@pytest.mark.parametrize('tail, expected', [
    ('ftp transfer start.\n\nLogin failed.\nftp transfer failed.', 'Login failed.'),
    ('ftp transfer start.\n\n172.31.100.172: Unknown host\nftp transfer failed.', 'Unknown host'),
])
def test_backup_ftp_failures(tail, expected):
    cli = _logged_in_cli()
    cli.conn.interactive_results = [
        'backup ftp 172.31.100.172 a.dat\nInput username:',
        ' admin\nInput password:',
        f'\n{tail}\n{HOST}#',
    ]
    let = cli.backup.ftp.run('172.31.100.172', 'a.dat', 'admin', 'x')
    assert let['code'] == 1
    assert expected in let['msg']
    assert 'ftp transfer failed.' in let['msg']


def test_backup_ftp_timeout_exception_is_returned_as_error():
    cli = _logged_in_cli()
    cli.conn.interactive_results = [
        'backup ftp 1.1.1.1 a.dat\nInput username:',
        ' u\nInput password:',
        TimeoutError('timed out'),
    ]
    let = cli.backup.ftp.run('1.1.1.1', 'a.dat', 'u', 'secret')
    assert let['code'] == 1
    assert 'secret' not in let['msg']  # パスワードをメッセージに出さない
