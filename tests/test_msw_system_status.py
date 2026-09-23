"""MSW版`get system status`のパースの単体テスト。"""
from net_config.ftnt.msw.cli.get.system_status import SystemStatus

# 実機での確認例(旧実装`msw/cli/get/system_status.py`のdocstringコメント由来)。
SAMPLE_OUTPUT = """Version: FortiSwitch-224E v7.4.3,build0830,240422 (GA)
Serial-Number: S224ENTF00000003
Firmware Signature: valid
Boot: Warmboot
BIOS version: 04000004
System Part-Number: P21932-03
Burn in MAC: 00:00:5e:00:53:01
Hostname: FSW01
Security mode: none
Distribution: International
Branch point: 830
System time: Wed Jul 30 09:02:13 2025
"""


class FakeCli:
    def __init__(self, output: str, code: int = 0):
        self.output = output
        self.code = code
        self.sent_commands = []

    def execute_command_no_page(self, cmd, timeout=None):
        self.sent_commands.append(cmd)
        return {'code': self.code, 'msg': '', 'output': self.output}


def test_sends_expected_command():
    cli = FakeCli(SAMPLE_OUTPUT)
    status = SystemStatus(cli)
    status.get()
    assert cli.sent_commands == ['get system status']


def test_parses_all_fields():
    cli = FakeCli(SAMPLE_OUTPUT)
    status = SystemStatus(cli)
    status.get()

    assert status.model == 'FortiSwitch-224E'
    assert status.major == '7'
    assert status.minor == '4'
    assert status.patch == '3'
    assert status.build == '0830'
    assert status.version == '7.4.3'
    assert status.serial == 'S224ENTF00000003'
    assert status.hostname == 'FSW01'


def test_command_error_is_propagated():
    cli = FakeCli('', code=1)
    status = SystemStatus(cli)
    let = status.get()
    assert let['code'] == 1
    assert status.hostname == ''
