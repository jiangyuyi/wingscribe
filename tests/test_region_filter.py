import hashlib
import json

import pytest

from src.metadata.avilist import DEFAULT_CATALOGUE, VERSION, load_catalogue
from src.recognition.region_filter import DEFAULT_CHINA, RegionSelector, RegionFilterError, validate_region_support


@pytest.fixture
def selector():
    rows, manifest = load_catalogue()
    return RegionSelector([row['scientific_name'] for row in rows], manifest['version'])


@pytest.mark.parametrize('mode,location,expected', [
    ('auto', '北京奥森', 'china'), ('auto', '', 'china'), ('auto', 'Unknown', 'china'),
    ('auto', '日本东京', 'global'), ('auto', '美国黄石', 'global'),
    ('china', '日本东京', 'china'), ('global', '北京', 'global'), (None, '', 'global'),
    ('null', '北京', 'global'),
])
def test_simple_rules_and_membership(selector, mode, location, expected):
    result = selector.select(mode, location)
    assert result.metadata['effective_region'] == expected
    assert result.metadata['candidate_count'] == len(result.labels)
    selected = set(result.labels)
    assert result.labels == tuple(name for name in selector.labels if name in selected)
    assert 'Passer montanus' in result.labels
    assert 'Schoeniclus aureolus' in result.labels
    assert 'Parus cinereus' in result.labels
    if expected == 'china':
        assert 'Cyanocitta cristata' not in result.labels
        assert 'Cissa jefferyi' not in result.labels
        assert 'Lophura swinhoii' in result.labels  # Taiwan scope is intentional.
        assert 1400 < len(result.labels) < 2000
        assert result.metadata['regional_list_sha256']
    else:
        assert len(result.labels) == 11172


@pytest.mark.parametrize('problem', ['missing', 'empty', 'checksum', 'version', 'unknown', 'duplicate'])
def test_bad_china_list_fails_closed(selector, tmp_path, problem):
    path = tmp_path / 'china.csv'
    manifest = json.loads(DEFAULT_CHINA.with_suffix('.json').read_text(encoding='utf-8'))
    data = DEFAULT_CHINA.read_bytes()
    if problem == 'empty':
        data = b'taxon_id,scientific_name\n'
        manifest['species_count'] = 0
    elif problem == 'version':
        manifest['taxonomy_version'] = 'AviList-v2025b'
    elif problem == 'unknown':
        data = b'taxon_id,scientific_name\navibase-00000000,Testus alpha\n'
        manifest['species_count'] = 1
    elif problem == 'duplicate':
        data += data.splitlines(keepends=True)[1]
        manifest['species_count'] += 1
    manifest['subset_sha256'] = hashlib.sha256(data).hexdigest()
    if problem == 'checksum':
        manifest['subset_sha256'] = '0' * 64
    if problem != 'missing':
        path.write_bytes(data)
        path.with_suffix('.json').write_text(json.dumps(manifest), encoding='utf-8')
    selector.china_path = path
    with pytest.raises(RegionFilterError, match='global'):
        selector.select('china')
    assert len(selector.select('global').labels) == 11172
    assert len(selector.select('auto', '日本').labels) == 11172


def test_missing_foreign_dictionary_is_not_silently_domestic(selector, tmp_path):
    selector.foreign_path = tmp_path / 'missing.txt'
    with pytest.raises(RegionFilterError, match='词典'):
        selector.select('auto', '日本')
    assert selector.select('china').metadata['effective_region'] == 'china'
    assert selector.select('global').metadata['effective_region'] == 'global'


def test_pinned_taxonomy_is_required_for_china():
    selector = RegionSelector(['Passer montanus'], 'AviList-v2026')
    with pytest.raises(RegionFilterError):
        selector.select('china')
    assert selector.select('global').labels == ('Passer montanus',)


def test_foreign_substring_rule_preserves_file_order_and_explicit_modes(tmp_path):
    words = tmp_path / 'foreign.txt'
    words.write_text('美国\n日本\n', encoding='utf-8')
    selector = RegionSelector(['bird'], 'test', foreign_path=words, china_path=tmp_path / 'absent.csv')
    result = selector.select('auto', '日本和美国')
    assert result.labels == ('bird',)
    assert result.metadata['matched_foreign_word'] == '美国'
    assert result.metadata['foreign_dictionary_sha256']
    for mode in (None, 'global', 'null'):
        assert selector.select(mode).metadata['effective_region'] == 'global'
    with pytest.raises(RegionFilterError):
        selector.select('auto', '北京')
    with pytest.raises(RegionFilterError):
        selector.select('typo')


def test_unfinished_capture_cannot_build(tmp_path):
    from scripts.build_china_catalogue import build
    snapshot = tmp_path / 'incomplete.json'
    snapshot.write_text(json.dumps({'regions': {'CN': {}}}), encoding='utf-8')
    with pytest.raises(ValueError, match='four regional'):
        build(snapshot, tmp_path / 'out.csv')
    assert not (tmp_path / 'out.csv').exists()


def test_validate_region_support_rejects_unverified_cloud_restrictions():
    with pytest.raises(RegionFilterError, match='候选限定'):
        validate_region_support('huggingface', 'china')
    with pytest.raises(RegionFilterError, match='候选限定'):
        validate_region_support('dongniao', 'auto')
    validate_region_support('huggingface', 'global')
    validate_region_support('local', 'auto')


def test_offline_rebuild_is_identical(tmp_path):
    from scripts.build_china_catalogue import build
    path = tmp_path / 'rebuilt.csv'
    build(output=path)
    assert path.read_bytes() == DEFAULT_CHINA.read_bytes()
    assert path.with_suffix('.json').read_bytes() == DEFAULT_CHINA.with_suffix('.json').read_bytes()


def test_real_database_uses_same_candidate_order_as_selector(tmp_path, selector):
    from src.metadata.ioc_manager import IOCManager
    from src.pipeline_runner import WingScribePipeline
    pipeline = WingScribePipeline.__new__(WingScribePipeline)
    pipeline.config = {'recognition': {'region_filter': 'auto'}}
    pipeline.db = IOCManager(str(tmp_path / 'actual.db'))
    try:
        pipeline.all_labels = pipeline._get_taxonomy_labels()
        assert pipeline.all_labels == list(selector.labels)
        assert pipeline._select_candidates('北京') == selector.select('auto', '北京')
        assert pipeline._select_candidates('日本') == selector.select('auto', '日本')
    finally:
        pipeline.db.close()


def test_pipeline_uses_region_selector_and_rejects_dongniao_restricted(selector):
    from src.pipeline_runner import WingScribePipeline
    pipeline = WingScribePipeline.__new__(WingScribePipeline)
    pipeline.config = {'recognition': {'region_filter': 'auto'}}
    pipeline.all_labels = list(selector.labels)
    pipeline.taxonomy_version = VERSION
    for location in ('北京', '日本东京', '', '台湾'):
        assert pipeline._select_candidates(location) == selector.select('auto', location)
    pipeline.config['recognition']['mode'] = 'dongniao'
    with pytest.raises(RegionFilterError, match='不支持'):
        pipeline._select_candidate_labels('北京')
