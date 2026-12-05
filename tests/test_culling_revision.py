import copy
import sqlite3

import pytest

from src.core.focus import ALGORITHM_VERSION, FocusEvidence, FocusPolicy
from src.core.focus_modes import report_modes
from src.storage.catalogue import AssetCatalogue
from src.storage.culling import CullingStore


@pytest.fixture
def saved(tmp_path):
    catalogue = AssetCatalogue(tmp_path / 'db.sqlite')
    catalogue.initialize()
    store = CullingStore(catalogue.db_path)
    store.initialize(backup_dir=tmp_path / 'backups')
    items, mapping = {}, {}
    with catalogue.transaction() as tx:
        source = tx.register_source(str(tmp_path / 'photos'))
        for i, key in enumerate('abcd'):
            sha = key * 64
            version = tx.register_asset(source, key + '.jpg', size_bytes=10, mtime_ns=1,
                                        fingerprint='sha256:' + sha)['version_id']
            mapping[key] = version
            evidence = FocusEvidence(key, sha, ALGORITHM_VERSION, FocusPolicy(), 'rankable', (),
                                     0, (0, 0, 100, 100), {}, float(i + 1))
            items[key] = {'sha256': sha, 'evidence': evidence.to_dict()}
    groups = []
    for gid, keys in [('g1', ['a', 'b']), ('g2', ['c', 'd'])]:
        group = dict(group_id=gid, version_ids=keys, reason='time_candidate',
                     ranking={'tie_fraction': 0.05, 'max_side_ratio': 2.0})
        group['ranking_modes'] = report_modes(group, items)
        group['ranking'] = group['ranking_modes']['safe']
        groups.append(group)
    sid = store.save_snapshot('original', {'report_id': 'original', 'items': items, 'groups': groups}, mapping)
    return store, sid, mapping


def test_split_merge_preserve_evidence_choices_and_history(saved):
    store, sid, mapping = saved
    original = copy.deepcopy(store.get_snapshot(sid))
    store.set_decision(mapping['a'], 'keep', note='人工')
    store.set_group_mode(sid, 'g1', 'assist')
    child = store.revise_groups(sid, 'split', 'split', ['g1'], ['a'])
    snapshot = store.get_snapshot(child)
    groups = snapshot['report']['groups']
    assert [g['version_ids'] for g in groups] == [['a'], ['b'], ['c', 'd']]
    assert all(store.get_mode(child, g['group_id'])['override'] == 'assist' for g in groups[:2])
    assert store.get_snapshot(sid) == original
    assert snapshot['report']['items'] == original['report']['items']
    assert snapshot['version_map'] == mapping
    merged = store.revise_groups(child, 'merge', 'merge', [g['group_id'] for g in groups[:2]], [])
    assert store.get_snapshot(merged)['report']['groups'][0]['ranking_modes']['safe']['recommended'] == ['b', 'a']
    assert store.get_decision(mapping['a'])['note'] == '人工'
    reopened = CullingStore(store.db_path)
    history = reopened.revision_history(merged)
    assert [r['id'] for r in history] == [sid, child, merged]
    assert history[-1]['parent_snapshot_id'] == child


def test_conflicting_modes_follow_default_and_retry_does_not_overwrite(saved):
    store, sid, _ = saved
    store.set_group_mode(sid, 'g1', 'assist')
    store.set_group_mode(sid, 'g2', 'relaxed')
    child = store.revise_groups(sid, 'merge', 'merge', ['g1', 'g2'], [])
    gid = store.get_snapshot(child)['report']['groups'][0]['group_id']
    assert store.get_mode(child, gid)['override'] is None
    store.set_group_mode(child, gid, 'relaxed')
    assert store.revise_groups(sid, 'merge', 'merge', ['g2', 'g1'], []) == child
    assert store.get_mode(child, gid)['override'] == 'relaxed'
    with pytest.raises(ValueError, match='different'):
        store.revise_groups(sid, 'merge', 'split', ['g1'], ['a'])


@pytest.mark.parametrize('action,groups,keys', [
    ('split', ['g1'], []), ('split', ['g1'], ['a', 'b']),
    ('split', ['g1'], ['c']), ('split', ['g1'], ['a', 'a']),
    ('merge', ['g1'], []), ('merge', ['g1', 'g1'], []),
    ('merge', ['g1', 'absent'], []), ('merge', ['g1', 'g2'], ['a']),
])
def test_invalid_operations_write_nothing(saved, action, groups, keys):
    store, sid, _ = saved
    with pytest.raises(ValueError):
        store.revise_groups(sid, 'invalid', action, groups, keys)
    assert len(store.revision_history(sid)) == 1


def test_mode_failure_rolls_back_snapshot_and_members(saved):
    store, sid, _ = saved
    store.set_group_mode(sid, 'g1', 'assist')
    with sqlite3.connect(store.db_path) as conn:
        conn.execute("CREATE TRIGGER reject_modes BEFORE INSERT ON culling_group_modes "
                     "BEGIN SELECT RAISE(ABORT,'injected'); END")
    with pytest.raises(sqlite3.IntegrityError):
        store.revise_groups(sid, 'failure', 'split', ['g1'], ['a'])
    assert len(store.revision_history(sid)) == 1
    with sqlite3.connect(store.db_path) as conn:
        assert conn.execute('SELECT count(*) FROM culling_members').fetchone()[0] == 4


def test_old_snapshot_can_branch_without_overwriting(saved):
    store, sid, _ = saved
    first = store.revise_groups(sid, 'first', 'split', ['g1'], ['a'])
    second = store.revise_groups(sid, 'second', 'split', ['g2'], ['c'])
    assert first != second
    assert all(r['parent_snapshot_id'] == sid for r in store.revision_history(sid)[1:])


def test_revision_history_orders_ancestors_before_descendants_within_same_timestamp(saved):
    store, sid, _ = saved
    child = store.revise_groups(sid, 'same-tick-child', 'split', ['g1'], ['a'])
    grandchild = store.revise_groups(child, 'same-tick-grandchild', 'split', [store.get_snapshot(child)['report']['groups'][2]['group_id']], ['c'])

    forced_root = 'f' * 32
    forced_child = '0' * 32
    forced_grandchild = '1' * 32
    same_ts = '2026-12-05T12:00:00+00:00'

    def rewrite_report(old_sid, parent_id=None, action=None):
        snap = store.get_snapshot(old_sid)['report']
        if parent_id is not None:
            snap['revision'] = {
                'root_snapshot_id': forced_root,
                'parent_snapshot_id': parent_id,
                'action': action,
            }
        return snap

    import json
    with sqlite3.connect(store.db_path) as conn:
        mapping = {
            sid: (forced_root, json.dumps(rewrite_report(sid))),
            child: (forced_child, json.dumps(rewrite_report(child, forced_root, 'split'))),
            grandchild: (forced_grandchild, json.dumps(rewrite_report(grandchild, forced_child, 'split'))),
        }
        for old_id, (new_id, report_json) in mapping.items():
            conn.execute('UPDATE culling_members SET snapshot_id=? WHERE snapshot_id=?', (new_id, old_id))
            conn.execute('UPDATE culling_group_modes SET snapshot_id=? WHERE snapshot_id=?', (new_id, old_id))
            conn.execute(
                'UPDATE culling_snapshots SET id=?, created_at=?, report_json=? WHERE id=?',
                (new_id, same_ts, report_json, old_id),
            )
        conn.commit()

    history = store.revision_history(forced_grandchild)
    assert [entry['id'] for entry in history] == [forced_root, forced_child, forced_grandchild]
    assert history[0]['parent_snapshot_id'] is None
    assert history[1]['parent_snapshot_id'] == forced_root
    assert history[2]['parent_snapshot_id'] == forced_child
