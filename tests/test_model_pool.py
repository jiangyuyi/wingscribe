from types import SimpleNamespace

from src.core.model_pool import ModelPool


def test_model_pool_reuses_and_isolates_by_key(tmp_path):
    pool = ModelPool()
    weight_a = tmp_path / "yolo_a.pt"
    weight_b = tmp_path / "yolo_b.pt"
    weight_a.write_bytes(b"a")
    weight_b.write_bytes(b"b")

    detector_calls = []

    def detector_factory(path, *, confidence, device):
        obj = SimpleNamespace(path=path, confidence=confidence, device=device)
        detector_calls.append(obj)
        return obj

    d1 = pool.get_detector(weight_a, confidence=0.5, device="auto", factory=detector_factory)
    d2 = pool.get_detector(str(weight_a), confidence=0.7, device="auto", factory=detector_factory)
    d3 = pool.get_detector(weight_b, confidence=0.5, device="auto", factory=detector_factory)
    assert d1 is d2
    assert d1 is not d3
    assert len(detector_calls) == 2

    recognizer_calls = []

    def recognizer_factory(*, model_name, device, hf_mirror):
        obj = SimpleNamespace(model_name=model_name, device=device, hf_mirror=hf_mirror, text_cache_dir=None)
        recognizer_calls.append(obj)
        return obj

    r1 = pool.get_recognizer("bioclip-2", device="cpu", hf_mirror="https://m1", text_cache_dir=tmp_path / "tc", factory=recognizer_factory)
    r2 = pool.get_recognizer("bioclip-2", device="cpu", hf_mirror="https://m1", text_cache_dir=tmp_path / "tc", factory=recognizer_factory)
    r3 = pool.get_recognizer("bioclip", device="cpu", hf_mirror="https://m1", text_cache_dir=tmp_path / "tc", factory=recognizer_factory)
    assert r1 is r2
    assert r1 is not r3
    assert r1.text_cache_dir == tmp_path / "tc"
    assert len(recognizer_calls) == 2
    assert pool.stats() == {"detectors": 2, "recognizers": 2}

    pool.clear()
    assert pool.stats() == {"detectors": 0, "recognizers": 0}


def test_culling_and_pipeline_share_detector_via_runtime_model_pool(tmp_path, monkeypatch):
    from src.pipeline_runner import WingScribePipeline
    from src.web.app import create_app

    weights = tmp_path / "yolo26n.pt"
    weights.write_bytes(b"weights")
    source_dir = tmp_path / "src"
    output_dir = tmp_path / "out"
    source_dir.mkdir()
    output_dir.mkdir()

    created = []

    class FakeDetector:
        def __init__(self, model_path, confidence=0.5, device="auto"):
            self.model_path = model_path
            self.confidence = confidence
            self.device = "cpu" if device == "auto" else device
            created.append(self)

        def detect_boxes(self, source, *, confidence=None, imgsz=None):
            return []

    monkeypatch.setattr("src.core.detector.BirdDetector", FakeDetector)
    monkeypatch.setattr("src.pipeline_runner.BirdDetector", FakeDetector)
    monkeypatch.setattr(WingScribePipeline, "_get_taxonomy_labels", lambda self: [])

    config = {
        "paths": {
            "sources": [{"path": str(source_dir), "enabled": True}],
            "output": {"root_dir": str(output_dir)},
            "db_path": str(tmp_path / "app.db"),
        },
        "processing": {"yolo_model": str(weights), "device": "cpu", "confidence_threshold": 0.65},
    }
    app = create_app(tmp_path, config_override=config)
    detect_fn, identity = app.state.culling._detector()
    assert callable(detect_fn)
    assert identity["device"] == "cpu"

    pipeline = WingScribePipeline(
        str(tmp_path / "settings.yaml"),
        config_override=config,
        model_pool=app.state.runtime.model_pool,
    )
    try:
        assert pipeline.detector is created[0]
        assert len(created) == 1
    finally:
        pipeline.db.close()
