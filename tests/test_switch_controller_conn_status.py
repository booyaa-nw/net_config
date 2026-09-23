"""`execute switch-controller get-conn-status`のパースの単体テスト。"""
from net_config.ftnt.fgt.cli.execute.switch_controller_conn_status import (
    SwitchControllerConnStatus,
    MswConnStatus,
)


class FakeCli:
    def __init__(self, output: str, code: int = 0):
        self.output = output
        self.code = code
        self.sent_commands = []

    def execute_command(self, cmd, timeout=None, detect_errors=True):
        self.sent_commands.append(cmd)
        return {'code': self.code, 'msg': '', 'output': self.output}


# 実機出力サンプル(2026-09-22、FortiGate-60F v7.6.7、実機172.31.100.207にて採取。
# `switch_controller_conn_status.py`モジュールdocstring参照)。未接続(Authorized/Down)時。
DOWN_OUTPUT = (
    "Managed-devices in current vdom root:\n"
    "\n"
    "FortiLink interface : fortilink\n"
    "SWITCH-ID                             VERSION           STATUS         FLAG   ADDRESS              JOIN-TIME            SERIAL          \n"
    "S224EPTF00000001                      N/A               Authorized/Down 2                    N/A                         S224EPTF00000001\n"
    "S224EPTF00000002                      N/A               Authorized/Down 2                    N/A                         S224EPTF00000002\n"
    "\n"
    "\t Flags: C=config sync, U=upgrading, S=staged, D=delayed reboot pending, E=config sync error, 2=L2, 3=L3, V=VXLAN, T=tunnel, X=External\n"
    "\t Managed-Switches: 2 (UP: 0 DOWN: 2 MAX: 24)\n"
)

# 同じく実機出力サンプル(2026-09-22、ユーザーより提供)。接続(Authorized/Up)時。
# VERSION列が"v8.0.0 (047)"という空白を含む2トークンになる点、FLAG列が"2C"になる点、
# JOIN-TIMEが空白を含む日時形式で埋まる点が未接続時との差分。
UP_OUTPUT = (
    "Managed-devices in current vdom root:\n"
    "\n"
    "FortiLink interface : fortilink\n"
    "SWITCH-ID                             VERSION           STATUS         FLAG   ADDRESS              JOIN-TIME            SERIAL\n"
    "S224EPTF00000001                      v8.0.0 (047)      Authorized/Up   2C   10.255.1.1      Tue Sep 22 17:02:27 2026    S224EPTF00000001\n"
    "S224EPTF00000002                      v8.0.0 (047)      Authorized/Up   2C   10.255.1.2      Tue Sep 22 17:02:31 2026    S224EPTF00000002\n"
    "\n"
    "\t Flags: C=config sync, U=upgrading, S=staged, D=delayed reboot pending, E=config sync error, 2=L2, 3=L3, V=VXLAN, T=tunnel, X=External\n"
    "\t Managed-Switches: 2 (UP: 2 DOWN: 0 MAX: 24)\n"
)


def test_sends_expected_command():
    cli = FakeCli(DOWN_OUTPUT)
    status = SwitchControllerConnStatus(cli)
    status.get()
    assert cli.sent_commands == ['execute switch-controller get-conn-status']


def test_does_not_append_pipe_grep_suffix():
    """`execute`系コマンドはパイプ非対応のため、`| grep .*`を付与してはならない
    (2026-09-22、実機で`| grep .*`付与時に'command fail'誤検出が発生し判明・修正
    した回帰テスト)。`execute_command_no_page()`(ページャ回避サフィックス付与)
    ではなく`execute_command()`(生コマンド)を使うことを検証する。"""
    cli = FakeCli(DOWN_OUTPUT)
    status = SwitchControllerConnStatus(cli)
    status.get()
    assert cli.sent_commands == ['execute switch-controller get-conn-status']
    assert not any('|' in cmd for cmd in cli.sent_commands)


def test_parses_real_authorized_down_switches():
    """実機出力(VERSION/ADDRESSがN/A、JOIN-TIMEが空欄)を正しくパースできることの
    回帰テスト(2026-09-22、旧実装は列構成の思い込みが実機と異なり0件になっていた)。"""
    cli = FakeCli(DOWN_OUTPUT)
    status = SwitchControllerConnStatus(cli)
    status.get()

    assert len(status.msw_list) == 2

    sw = status.msw_list[0]
    assert isinstance(sw, MswConnStatus)
    assert sw.hostname == 'S224EPTF00000001'  # SWITCH-ID列(ユーザー指定によりhostname扱い)
    assert sw.serial == 'S224EPTF00000001'    # SERIAL列(ユーザー指定によりserial扱い)
    assert sw.version == 'N/A'
    assert sw.auth_state == 'Authorized'
    assert sw.status == 'Down'
    assert sw.flag == '2'
    assert sw.addr == 'N/A'
    assert sw.join_time == ''
    assert sw.eligible is False
    assert sw.display_status == 'Authorized/Down'

    sw2 = status.msw_list[1]
    assert sw2.serial == 'S224EPTF00000002'
    assert sw2.eligible is False


def test_parses_real_authorized_up_switches_with_version_build_and_join_time():
    """実機出力(接続時: VERSIONが"vX.Y.Z (build)"という空白を含む2トークン、FLAGが
    "2C"、JOIN-TIMEが空白を含む日時形式)を正しくパースできることの回帰テスト
    (2026-09-22、ユーザーより接続時の実機出力を提供いただき判明・修正した2件目の
    思い込みミス: VERSIONを1トークンとしていたため、接続時は再び0件検出になって
    いた)。"""
    cli = FakeCli(UP_OUTPUT)
    status = SwitchControllerConnStatus(cli)
    status.get()

    assert len(status.msw_list) == 2

    sw = status.msw_list[0]
    assert sw.hostname == 'S224EPTF00000001'
    assert sw.serial == 'S224EPTF00000001'
    assert sw.version == 'v8.0.0 (047)'
    assert sw.auth_state == 'Authorized'
    assert sw.status == 'Up'
    assert sw.flag == '2C'
    assert sw.addr == '10.255.1.1'
    assert sw.join_time == 'Tue Sep 22 17:02:27 2026'
    assert sw.eligible is True
    assert sw.display_status == 'Authorized/Up'

    sw2 = status.msw_list[1]
    assert sw2.hostname == 'S224EPTF00000002'
    assert sw2.addr == '10.255.1.2'
    assert sw2.join_time == 'Tue Sep 22 17:02:31 2026'
    assert sw2.eligible is True


def test_eligible_is_case_insensitive():
    cli = FakeCli(
        "S1                                     v7.4.3            authorized/UP   -      10.0.0.5             N/A                          S1\n"
    )
    status = SwitchControllerConnStatus(cli)
    status.get()
    assert status.msw_list[0].eligible is True


def test_command_error_returns_error_and_empty_list():
    cli = FakeCli('', code=1)
    status = SwitchControllerConnStatus(cli)
    let = status.get()
    assert let['code'] == 1
    assert status.msw_list == []


def test_unparseable_lines_are_ignored():
    """ヘッダ行・案内文・プロンプト行など、データ行以外は無視されることの検証。"""
    cli = FakeCli(DOWN_OUTPUT)
    status = SwitchControllerConnStatus(cli)
    status.get()
    # DOWN_OUTPUTには見出し・空行・Flags説明・Managed-Switches集計行など
    # データ行以外の行が複数含まれるが、パース結果はデータ行の2件のみ。
    assert len(status.msw_list) == 2
