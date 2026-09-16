from net_config.ftnt.fgt.cli.get.system_status import SystemStatus


SAMPLE_STANDALONE = """
Version: FortiGate-100F v7.4.5,build2662,231213 (GA.M)
Virus-DB: 1.00000(2018-04-09 18:07)
Extended DB: 1.00000(2018-04-09 18:07)
Extreme DB: 1.00000(2018-04-09 18:07)
IPS-DB: 6.00741(2016-06-29 17:58)
IPS-ETDB: 0.00000(2001-01-01 00:00)
APP-DB: 6.00741(2016-06-29 17:58)
APP-ETDB: 0.00000(2001-01-01 00:00)
Serial-Number: FGT100FT0000000001
BIOS version: 05000006
System Part-Number: P00000-00
Log hard disk: Available
Hostname: FGT01
Current HA mode: standalone
Branch point: 2662
Release Version Information: GA
FortiOS x86-64: Yes
System time: Mon Sep 14 10:00:00 2026
Current virtual domain: root
Max number of virtual domains: 10
Virtual domain configuration: disable
"""

SAMPLE_HA_MULTIVDOM = """
Version: FortiGate-200F v7.2.10,build1706,231122 (GA)
Serial-Number: FGT200FT0000000002
Hostname: FGT02
Current HA mode: a-p, master
Current virtual domain: root
Max number of virtual domains: 10
Virtual domain configuration: multiple
"""


class FakeCli:
    def __init__(self, output):
        self.output = output
        self.calls = []

    def execute_command_no_page(self, cmd, timeout=None):
        self.calls.append(cmd)
        return {'code': 0, 'msg': '', 'output': self.output}


def test_parse_standalone_no_vdom():
    cli = FakeCli(SAMPLE_STANDALONE)
    status = SystemStatus(cli)
    let = status.get()

    assert let['code'] == 0
    assert cli.calls == ['get system status']
    assert status.hostname == 'FGT01'
    assert status.serial == 'FGT100FT0000000001'
    assert status.model == 'FortiGate-100F'
    assert status.version == '7.4.5'
    assert status.build == '2662'
    assert status.vdom_mode == 'no-vdom'
    assert status.manage_vdom == 'root'
    assert status.ha_mode == 'standalone'
    assert status.ha_role == ''


def test_parse_ha_multivdom():
    cli = FakeCli(SAMPLE_HA_MULTIVDOM)
    status = SystemStatus(cli)
    let = status.get()

    assert let['code'] == 0
    assert status.hostname == 'FGT02'
    assert status.model == 'FortiGate-200F'
    assert status.version == '7.2.10'
    assert status.vdom_mode == 'multi-vdom'
    assert status.ha_mode == 'active-passive'
    assert status.ha_role == 'master'


def test_get_propagates_error():
    class ErrCli:
        def execute_command_no_page(self, cmd, timeout=None):
            return {'code': 1, 'msg': '[Error] boom', 'output': ''}

    status = SystemStatus(ErrCli())
    let = status.get()
    assert let['code'] == 1
    assert status.hostname == ''
