"""FazCli.execute.backup_all_settings(`execute backup all-settings ftp ...`)の単体テスト。

ユーザーの指定した非同期実行の特性(バックグラウンド実行、"Backup all settings..."で
始まる行でしか完了が分からない、完了後にプロンプトが表示されないため空コマンドで
復帰させる必要がある、"Ok"で始まらなければ失敗とみなす)を、FakeConnで模して検証する。
"""
from __future__ import annotations

import re

import pytest

from net_config.ftnt.faz.cli import FAZ_PROMPT_PATTERN, FazCli
from net_config.ftnt.faz.cli.execute.backup_all_settings import DEFAULT_TIMEOUT
from net_config.ftnt.faz.model.faz_info import FazInfo

SUCCESS_OUTPUT = (
    "MD5: bd5be0cc198eeff968a8d2f3311061de\n"
    "Starting transfer the backup file to FTP server...\n"
    "Transferred 214.381M of 214.381M in 0:00:18s (11.709M/s)\n"
    "Backup all settings...Ok.\n"
)

FAILED_OUTPUT = (
    "MD5: f1c6d6d8ff918feebbce05a9e4bf67ec\n"
    "Starting transfer the backup file to FTP server...\n\n"
    "FTP failed: Login denied\n"
    "Failed to backup all-settings due to FTP transaction!\n"
    "Backup all settings...Failed.\n"
)


class FakeResponse:
    def __init__(self, result):
        self.result = result


class FakeConn:
    """`strip_prompt`の実機挙動(scrapli`_process_output()`)を簡易シミュレートする。

    2026-09-23、実機で「システムバックアップが常にNG(completion messageが
    見つからない)」という不具合が発覚した。原因はscrapliの`send_command()`が
    既定で`strip_prompt=True`であり、内部で現在の`comms_prompt_pattern`に
    マッチする行を`re.sub(..., flags=re.M)`で出力から丸ごと削除すること
    (`net_config.ftnt.faz.cli.execute.backup_all_settings`のモジュールdocstring
    「`strip_prompt=False`が必須な理由」参照)。本モジュールは"Backup all
    settings...Ok."という出力内容そのものを一時的な`comms_prompt_pattern`として
    使うため、`strip_prompt=True`のままだと完了判定に使うその行自体が消えてしまう。

    以前のFakeConnはこの実機挙動を模していなかった(常に`next_results`の内容を
    そのまま返していた)ため、この不具合をテストで検出できていなかった。
    本FakeConnは`strip_prompt=True`の場合のみ、実機と同じ`re.sub`処理を適用する
    ことで、`execute_command(..., strip_prompt=False)`の指定が万一外れた場合に
    テストが失敗するようにしている。
    """

    def __init__(self):
        self.sent_commands: list[str] = []
        self.sent_timeouts: list[float] = []
        self.sent_strip_prompt: list[bool] = []
        self.next_results: list[str] = []
        self.comms_prompt_pattern = FAZ_PROMPT_PATTERN
        self.comms_prompt_pattern_history: list[str] = []

    def send_command(self, cmd, timeout_ops=None, strip_prompt=True):
        self.sent_commands.append(cmd)
        self.sent_timeouts.append(timeout_ops)
        self.sent_strip_prompt.append(strip_prompt)
        self.comms_prompt_pattern_history.append(self.comms_prompt_pattern)
        result = self.next_results.pop(0) if self.next_results else 'FAZ_VM # '
        if strip_prompt:
            result = re.sub(self.comms_prompt_pattern, '', result, flags=re.M)
        return FakeResponse(result)

    def close(self):
        pass


@pytest.fixture
def cli():
    c = FazCli(FazInfo(hostname='FAZ_VM'))
    c.conn = FakeConn()
    return c


def test_not_logged_in_returns_error():
    cli = FazCli(FazInfo(hostname='FAZ_VM'))
    let = cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='faz_vm_system_backup.dat',
        ftp_user='nwadmin', ftp_password='P@ssw0rd', config_password='P@ssw0rd',
    )
    assert let['code'] == 1
    assert 'Not logged in' in let['msg']


def test_success_builds_expected_command(cli):
    cli.conn.next_results = [SUCCESS_OUTPUT, 'FAZ_VM # ']
    let = cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='faz_vm_system_backup.dat',
        ftp_user='nwadmin', ftp_password='P@ssw0rd', config_password='P@ssw0rd',
    )
    assert let['code'] == 0
    assert cli.conn.sent_commands[0] == (
        'execute backup all-settings ftp 172.31.100.173 faz_vm_system_backup.dat '
        'nwadmin P@ssw0rd P@ssw0rd'
    )


def test_main_command_uses_strip_prompt_false(cli):
    """2026-09-23の実機不具合の回帰テスト本体。`strip_prompt=False`が外れると、
    FakeConnのシミュレートする`re.sub`削除により完了行が消え、他のテスト
    (test_success_builds_expected_command等)もcode!=0で失敗するはずだが、
    ここでは原因(呼び出し引数)を直接確認する。"""
    cli.conn.next_results = [SUCCESS_OUTPUT, 'FAZ_VM # ']
    cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp',
    )
    assert cli.conn.sent_strip_prompt[0] is False


def test_success_sends_enter_to_recover_prompt(cli):
    cli.conn.next_results = [SUCCESS_OUTPUT, 'FAZ_VM # ']
    cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp',
    )
    assert len(cli.conn.sent_commands) == 2
    assert cli.conn.sent_commands[1] == ''


def test_failure_after_completion_still_sends_enter(cli):
    """'Failed.'の場合も(成功時と同様に)プロンプトが出ないため、Enterを送る必要がある。"""
    cli.conn.next_results = [FAILED_OUTPUT, 'FAZ_VM # ']
    let = cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp',
    )
    assert let['code'] == 1
    assert 'Failed' in let['msg']
    assert len(cli.conn.sent_commands) == 2
    assert cli.conn.sent_commands[1] == ''


@pytest.mark.parametrize('completion_word', ['ok.', 'OK.', 'Ok.', 'oK.'])
def test_completion_word_ok_is_case_insensitive(cli, completion_word):
    output = f'Transferred 1.0M of 1.0M in 0:00:01s\nBackup all settings...{completion_word}\n'
    cli.conn.next_results = [output, 'FAZ_VM # ']
    let = cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp',
    )
    assert let['code'] == 0


def test_completion_word_not_ok_is_treated_as_failure(cli):
    output = 'Backup all settings...Aborted.\n'
    cli.conn.next_results = [output, 'FAZ_VM # ']
    let = cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp',
    )
    assert let['code'] == 1
    assert 'Aborted' in let['msg']


def test_completion_message_missing_is_treated_as_error(cli):
    """"Backup all settings..."という文字列自体が出力に無い(想定外の切断等)場合。"""
    cli.conn.next_results = ['some unexpected output', 'FAZ_VM # ']
    let = cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp',
    )
    assert let['code'] == 1
    assert 'completion message' in let['msg']


@pytest.mark.parametrize('ftp_port,expected_addr', [
    (None, '172.31.100.173'),
    (21, '172.31.100.173'),
    (2121, '172.31.100.173:2121'),
    (2222, '172.31.100.173:2222'),
])
def test_ftp_port_is_appended_only_when_non_default(cli, ftp_port, expected_addr):
    cli.conn.next_results = [SUCCESS_OUTPUT, 'FAZ_VM # ']
    cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp', ftp_port=ftp_port,
    )
    sent = cli.conn.sent_commands[0]
    assert sent.split()[4] == expected_addr  # 'execute backup all-settings ftp <addr> ...'


def test_uses_default_timeout_when_unspecified(cli):
    cli.conn.next_results = [SUCCESS_OUTPUT, 'FAZ_VM # ']
    cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp',
    )
    assert cli.conn.sent_timeouts[0] == DEFAULT_TIMEOUT == 1800.0


def test_custom_timeout_is_forwarded(cli):
    cli.conn.next_results = [SUCCESS_OUTPUT, 'FAZ_VM # ']
    cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp', timeout=120.0,
    )
    assert cli.conn.sent_timeouts[0] == 120.0


def test_prompt_pattern_is_temporarily_swapped_then_restored(cli):
    cli.conn.next_results = [SUCCESS_OUTPUT, 'FAZ_VM # ']
    original = cli.conn.comms_prompt_pattern
    cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp',
    )
    # 1回目の送信(本体コマンド)時には、完了判定用のパターンに差し替わっていたはず。
    assert cli.conn.comms_prompt_pattern_history[0] != original
    assert 'Backup all settings' in cli.conn.comms_prompt_pattern_history[0]
    # 実行後は元に戻っている。
    assert cli.conn.comms_prompt_pattern == original


def test_command_send_exception_skips_enter_recovery():
    """コマンド送信自体が例外(接続断等)の場合は、Enter送信(2回目のsend_command)を試みない。"""
    cli = FazCli(FazInfo(hostname='FAZ_VM'))

    class RaisingConn:
        comms_prompt_pattern = FAZ_PROMPT_PATTERN

        def send_command(self, cmd, timeout_ops=None, strip_prompt=True):
            raise ConnectionError('boom')

    cli.conn = RaisingConn()
    let = cli.execute.backup_all_settings.run(
        ftp_addr='172.31.100.173', filename='backup.dat',
        ftp_user='u', ftp_password='p', config_password='cp',
    )
    assert let['code'] == 1
    assert 'boom' in let['msg']
