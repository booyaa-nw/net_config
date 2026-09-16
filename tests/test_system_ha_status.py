from net_config.ftnt.fgt.cli.get.system_ha_status import SystemHaStatus


SAMPLE_HA_STATUS = """
HA Health Status: OK
Model: FortiGate-200F
Mode: HA A-P
Group: 0
Master :FGT02 , FGT200FT0000000002, HA cluster index = 0
Slave :FGT03 , FGT200FT0000000003, HA cluster index = 1
number of vcluster: 1
"""


class FakeCli:
    def __init__(self, output):
        self.output = output

    def execute_command_no_page(self, cmd, timeout=None):
        return {'code': 0, 'msg': '', 'output': self.output}


def test_parse_two_members():
    cli = FakeCli(SAMPLE_HA_STATUS)
    ha = SystemHaStatus(cli)
    let = ha.get(own_hostname='FGT02')

    assert let['code'] == 0
    assert ha.exist_secondary is True
    # "Master:"/"Slave :"プレフィックスが正しく除去され、ホスト名が汚染されて
    # いないこと、かつown_hostname一致判定でFGT02がprimaryとして
    # 認識されることを検証する(2026-09-16の修正対象)。
    assert ha.primary_hostname == 'FGT02'
    assert ha.secondary_hostname == 'FGT03'
    assert ha.primary_cluster_index == '0'
    assert ha.secondary_cluster_index == '1'


def test_parse_two_members_own_hostname_is_secondary():
    # own_hostnameが2番目に出現するノードの場合、primary/secondaryが
    # 正しく入れ替わること(自分自身がSlave側のケース)。
    cli = FakeCli(SAMPLE_HA_STATUS)
    ha = SystemHaStatus(cli)
    let = ha.get(own_hostname='FGT03')

    assert let['code'] == 0
    assert ha.primary_hostname == 'FGT03'
    assert ha.primary_cluster_index == '1'
    assert ha.secondary_hostname == 'FGT02'
    assert ha.secondary_cluster_index == '0'


def test_parse_without_prefix():
    # プレフィックス("Master:"/"Slave :"等)が付かない出力でも
    # 従来通りパースできること(プレフィックスは省略可能)。
    sample = """
HA Health Status: OK
FGT02 , FGT200FT0000000002, HA cluster index = 0
FGT03 , FGT200FT0000000003, HA cluster index = 1
"""
    cli = FakeCli(sample)
    ha = SystemHaStatus(cli)
    let = ha.get(own_hostname='FGT02')

    assert let['code'] == 0
    assert ha.primary_hostname == 'FGT02'
    assert ha.secondary_hostname == 'FGT03'


def test_no_match_returns_error():
    cli = FakeCli('no ha info here')
    ha = SystemHaStatus(cli)
    let = ha.get()
    assert let['code'] == 1
    assert ha.exist_secondary is False


def test_propagates_command_error():
    class ErrCli:
        def execute_command_no_page(self, cmd, timeout=None):
            return {'code': 1, 'msg': '[Error] boom', 'output': ''}

    ha = SystemHaStatus(ErrCli())
    let = ha.get()
    assert let['code'] == 1
